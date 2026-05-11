"""
Skill Evolution Worker

Choreo-based durable worker that evolves skill trigger patterns based on
accumulated feedback from the reflection pipeline.

Flow:
1. skill_evolution.due event triggers the evolve-skill-triggers function
2. find-candidates step identifies skills with high correction/failure/no-intent rates
3. Per-skill evolve-{skill_id} steps extract new trigger patterns from successful
   messages and update each skill's schema.json on disk
4. reload-cache step refreshes the in-memory skill cache
"""
from __future__ import annotations

import json
import logging
import os
import re
import uuid
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.skill_execution import SkillExecution
from app.services.choreo_runtime import choreo
from app.services.skill_feedback import compute_skill_metrics, mark_evolved
from app.services.skill_loader import reload_skills, _load_all_skills, SKILLS_DIR

logger = logging.getLogger(__name__)

# Thresholds for identifying skills that need trigger evolution
CORRECTION_RATE_THRESHOLD = 0.3
NO_INTENT_RATE_THRESHOLD = 0.2
FAILURE_RATE_THRESHOLD = 0.3

# Maximum trigger patterns per skill to avoid bloat
MAX_TRIGGER_PATTERNS = 40

# Minimum executions before a skill is considered for evolution
MIN_EXECUTIONS_FOR_EVOLUTION = 5

# How far back to look for reflected executions
EVOLUTION_LOOKBACK_DAYS = 30


def _skill_md_rewrite_enabled() -> bool:
    raw = os.getenv("SKILL_EVOLUTION_ENABLE_MD_REWRITE", "")
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _extract_trigger_phrases(
    messages: list[str],
    existing_patterns: list[str],
) -> list[str]:
    """Extract 2-3 word phrases from messages that could serve as trigger patterns.

    Filters out phrases that are already present in the existing patterns list
    (case-insensitive comparison). Returns deduplicated phrases sorted by
    frequency of occurrence across messages.
    """
    existing_lower = {p.lower().strip() for p in existing_patterns}

    # Common stop words to exclude from phrase starts/ends
    stop_words = {
        "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would", "could",
        "should", "may", "might", "shall", "can", "to", "of", "in", "for",
        "on", "with", "at", "by", "from", "as", "into", "about", "it", "its",
        "this", "that", "these", "those", "i", "me", "my", "we", "our", "you",
        "your", "he", "she", "they", "them", "and", "or", "but", "if", "so",
        "not", "no", "just", "also", "very", "too", "quite", "please", "thanks",
        "hi", "hello", "hey",
    }

    phrase_counter: Counter[str] = Counter()

    for message in messages:
        if not message:
            continue
        # Normalize: lowercase, collapse whitespace
        text = re.sub(r"\s+", " ", message.lower().strip())
        words = re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text)

        # Extract 2-word and 3-word n-grams
        for n in (2, 3):
            for i in range(len(words) - n + 1):
                ngram_words = words[i : i + n]

                # Skip if first or last word is a stop word
                if ngram_words[0] in stop_words or ngram_words[-1] in stop_words:
                    continue

                # Skip very short tokens (single letters, digits only)
                if any(len(w) <= 1 for w in ngram_words):
                    continue

                phrase = " ".join(ngram_words)

                # Skip if already an existing pattern (exact match)
                if phrase in existing_lower:
                    continue

                # Skip if this phrase is a substring of an existing pattern
                if any(phrase in ep for ep in existing_lower):
                    continue

                phrase_counter[phrase] += 1

    # Only keep phrases that appear in at least 2 messages for reliability
    min_occurrences = 2 if len(messages) >= 5 else 1
    candidates = [
        phrase
        for phrase, count in phrase_counter.most_common()
        if count >= min_occurrences
    ]

    return candidates


def _bump_version(version: str) -> str:
    """Bump the patch segment of a semver string: 1.0.0 -> 1.0.1."""
    parts = version.split(".")
    if len(parts) != 3:
        return version
    try:
        parts[2] = str(int(parts[2]) + 1)
        return ".".join(parts)
    except ValueError:
        return version


# ── Choreo function ──────────────────────────────────────────────────────────


@choreo.function(
    "evolve-skill-triggers",
    trigger="skill_evolution.due",
    retries=0,
    timeout=180,
    concurrency=1,
)
async def evolve_skill_triggers(ctx, step):
    """Identify skills with poor metrics and evolve their trigger patterns."""

    # ── Step 1: find-candidates ──────────────────────────────────────────

    async def _find_candidates():
        async with get_async_session() as db:
            metrics = await compute_skill_metrics(
                db,
                since_days=EVOLUTION_LOOKBACK_DAYS,
            )

            candidates = []
            for skill_id, m in metrics.items():
                if m["total"] < MIN_EXECUTIONS_FOR_EVOLUTION:
                    continue

                needs_evolution = (
                    m["correction_rate"] > CORRECTION_RATE_THRESHOLD
                    or m["no_intent_rate"] > NO_INTENT_RATE_THRESHOLD
                    or m["failure_rate"] > FAILURE_RATE_THRESHOLD
                )
                if not needs_evolution:
                    continue

                # Fetch sample user_messages from reflected executions
                cutoff = datetime.utcnow() - timedelta(days=EVOLUTION_LOOKBACK_DAYS)
                result = await db.execute(
                    select(SkillExecution.user_message)
                    .where(
                        SkillExecution.skill_id == skill_id,
                        SkillExecution.reflection_status == "reflected",
                        SkillExecution.user_message.isnot(None),
                        SkillExecution.created_at >= cutoff,
                    )
                    .order_by(SkillExecution.created_at.desc())
                    .limit(100)
                )
                sample_messages = [
                    row[0] for row in result.all() if row[0] and row[0].strip()
                ]

                candidates.append({
                    "skill_id": skill_id,
                    "metrics": {
                        "total": m["total"],
                        "correction_rate": round(m["correction_rate"], 3),
                        "no_intent_rate": round(m["no_intent_rate"], 3),
                        "failure_rate": round(m["failure_rate"], 3),
                        "success_rate": round(m["success_rate"], 3),
                    },
                    "sample_messages": sample_messages[:50],
                })

            logger.info(
                "Skill evolution: found %d candidate(s) out of %d skill(s) with metrics",
                len(candidates),
                len(metrics),
            )
            return candidates

    candidates = await step.run("find-candidates", _find_candidates)

    if not candidates:
        return {"outcome": "completed", "evolved": 0, "reason": "no_candidates"}

    # ── Step 2: Per-skill evolution ──────────────────────────────────────

    evolved_skills: list[dict[str, Any]] = []

    for candidate in candidates:
        skill_id = candidate["skill_id"]

        async def _evolve_skill(
            _skill_id: str = skill_id,
            _candidate: dict = candidate,
        ):
            async with get_async_session() as db:
                cutoff = datetime.utcnow() - timedelta(days=EVOLUTION_LOOKBACK_DAYS)

                # (a) Load successful user_messages that matched this skill
                success_result = await db.execute(
                    select(SkillExecution.user_message)
                    .where(
                        SkillExecution.skill_id == _skill_id,
                        SkillExecution.outcome == "completed",
                        SkillExecution.user_message.isnot(None),
                        SkillExecution.created_at >= cutoff,
                    )
                    .order_by(SkillExecution.created_at.desc())
                    .limit(200)
                )
                successful_messages = [
                    row[0] for row in success_result.all()
                    if row[0] and row[0].strip()
                ]

                # (d) Read the current schema.json from disk
                schema_path = SKILLS_DIR / _skill_id / "schema.json"
                if not schema_path.exists():
                    logger.warning(
                        "Skill evolution: schema.json not found for %s at %s",
                        _skill_id,
                        schema_path,
                    )
                    return {
                        "skill_id": _skill_id,
                        "evolved": False,
                        "reason": "schema_not_found",
                    }

                try:
                    schema = json.loads(schema_path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError) as exc:
                    logger.error(
                        "Skill evolution: failed to read schema for %s: %s",
                        _skill_id,
                        exc,
                    )
                    return {
                        "skill_id": _skill_id,
                        "evolved": False,
                        "reason": "schema_read_error",
                    }

                existing_patterns: list[str] = schema.get("trigger_patterns", [])

                # (c) Extract new trigger patterns from successful messages
                # that aren't already in schema.json
                new_patterns = _extract_trigger_phrases(
                    successful_messages,
                    existing_patterns,
                )

                if not new_patterns:
                    logger.info(
                        "Skill evolution: no new patterns found for %s",
                        _skill_id,
                    )
                    return {
                        "skill_id": _skill_id,
                        "evolved": False,
                        "reason": "no_new_patterns",
                    }

                # (e) Add new trigger_patterns (deduplicated, max 40 per skill)
                slots_available = MAX_TRIGGER_PATTERNS - len(existing_patterns)
                if slots_available <= 0:
                    logger.info(
                        "Skill evolution: %s already at max patterns (%d)",
                        _skill_id,
                        len(existing_patterns),
                    )
                    return {
                        "skill_id": _skill_id,
                        "evolved": False,
                        "reason": "max_patterns_reached",
                    }

                patterns_to_add = new_patterns[:slots_available]
                updated_patterns = existing_patterns + patterns_to_add

                # Deduplicate (case-insensitive) while preserving order
                seen: set[str] = set()
                deduped: list[str] = []
                for p in updated_patterns:
                    key = p.lower().strip()
                    if key not in seen:
                        seen.add(key)
                        deduped.append(p)
                schema["trigger_patterns"] = deduped[:MAX_TRIGGER_PATTERNS]

                # (f) Bump the version string
                old_version = schema.get("version", "1.0.0")
                schema["version"] = _bump_version(old_version)

                # (g) Write the updated schema.json back to disk
                try:
                    schema_path.write_text(
                        json.dumps(schema, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8",
                    )
                except OSError as exc:
                    logger.error(
                        "Skill evolution: failed to write schema for %s: %s",
                        _skill_id,
                        exc,
                    )
                    return {
                        "skill_id": _skill_id,
                        "evolved": False,
                        "reason": "schema_write_error",
                    }

                # (h) Mark reflected executions as evolved
                evolved_count = await mark_evolved(db, skill_id=_skill_id)
                await db.commit()

                logger.info(
                    "Skill evolution: %s v%s -> v%s, added %d patterns "
                    "(total %d), marked %d executions evolved",
                    _skill_id,
                    old_version,
                    schema["version"],
                    len(patterns_to_add),
                    len(schema["trigger_patterns"]),
                    evolved_count,
                )

                return {
                    "skill_id": _skill_id,
                    "evolved": True,
                    "old_version": old_version,
                    "new_version": schema["version"],
                    "patterns_added": len(patterns_to_add),
                    "total_patterns": len(schema["trigger_patterns"]),
                    "executions_evolved": evolved_count,
                    "metrics": _candidate["metrics"],
                }

        result = await step.run(f"evolve-{skill_id}", _evolve_skill)
        evolved_skills.append(result)

    # ── Step 3: Self-rewrite SKILL.md for skills with instruction gaps ──

    rewritten_skills: list[dict[str, Any]] = []

    for candidate in candidates:
        if not _skill_md_rewrite_enabled():
            logger.info(
                "Skill evolution: SKILL.md self-rewrite disabled "
                "(set SKILL_EVOLUTION_ENABLE_MD_REWRITE=1 to enable)"
            )
            break

        skill_id = candidate["skill_id"]
        metrics = candidate["metrics"]

        # Only rewrite if the skill has a high no_intent_rate (LLM ignores instructions)
        if metrics.get("no_intent_rate", 0) <= NO_INTENT_RATE_THRESHOLD:
            continue

        async def _rewrite_skill_md(
            _skill_id: str = skill_id,
            _candidate: dict = candidate,
        ):
            skill_md_path = SKILLS_DIR / _skill_id / "SKILL.md"
            if not skill_md_path.exists():
                return {"skill_id": _skill_id, "rewritten": False, "reason": "skill_md_not_found"}

            try:
                original_md = skill_md_path.read_text(encoding="utf-8")
            except OSError:
                return {"skill_id": _skill_id, "rewritten": False, "reason": "read_error"}

            # Collect failure traces for context
            async with get_async_session() as db:
                cutoff = datetime.utcnow() - timedelta(days=EVOLUTION_LOOKBACK_DAYS)
                fail_result = await db.execute(
                    select(
                        SkillExecution.user_message,
                        SkillExecution.outcome,
                        SkillExecution.reflection_result,
                    )
                    .where(
                        SkillExecution.skill_id == _skill_id,
                        SkillExecution.outcome.in_(["no_tool_intent", "failed"]),
                        SkillExecution.created_at >= cutoff,
                    )
                    .order_by(SkillExecution.created_at.desc())
                    .limit(10)
                )
                failure_traces = [
                    {
                        "user_message": row[0],
                        "outcome": row[1],
                        "reflection": row[2],
                    }
                    for row in fail_result.all()
                ]

            if not failure_traces:
                return {"skill_id": _skill_id, "rewritten": False, "reason": "no_failure_traces"}

            # Ask the LLM to rewrite the SKILL.md
            try:
                from app.services.growth_llm import GrowthLLMClient

                rewrite_prompt = (
                    "You are a skill engineer for Stimulir, an AI-powered finance platform.\n\n"
                    "A skill's SKILL.md file contains instructions that guide the LLM on when and how "
                    "to produce tool_intents JSON blocks. The following skill has a high failure rate — "
                    "the LLM often reads the instructions but fails to produce the required JSON output.\n\n"
                    f"## Current SKILL.md\n\n```markdown\n{original_md}\n```\n\n"
                    f"## Failure traces (last {len(failure_traces)} failures)\n\n"
                )
                for i, trace in enumerate(failure_traces):
                    rewrite_prompt += (
                        f"### Failure {i+1}\n"
                        f"- User message: {trace['user_message']}\n"
                        f"- Outcome: {trace['outcome']}\n"
                        f"- Reflection: {json.dumps(trace.get('reflection') or {})}\n\n"
                    )
                rewrite_prompt += (
                    "## Task\n\n"
                    "Rewrite the SKILL.md to fix the instruction gaps that cause the LLM to not produce "
                    "the tool_intents JSON block. Common fixes:\n"
                    "- Make the output format section more prominent and forceful\n"
                    "- Add a CRITICAL instruction block emphasizing JSON output is mandatory\n"
                    "- Simplify the JSON example so the LLM can copy it more easily\n"
                    "- Reduce the number of optional fields that confuse the LLM\n"
                    "- Add explicit 'DO NOT just describe — emit the JSON' instructions\n\n"
                    "Output ONLY the complete rewritten SKILL.md content. No explanation, no code fences, "
                    "just the markdown content that should replace the file.\n"
                )

                llm = GrowthLLMClient()
                response = await llm.generate(
                    prompt=rewrite_prompt,
                    system_prompt="You are a technical writer that produces clean, precise SKILL.md files for an AI agent system. Output only the file content.",
                )

                if not response.get("success") or not response.get("content"):
                    return {"skill_id": _skill_id, "rewritten": False, "reason": "llm_failed"}

                new_md = response["content"].strip()

                # Sanity checks: must contain key sections
                if "tool_intents" not in new_md or "## " not in new_md:
                    return {"skill_id": _skill_id, "rewritten": False, "reason": "sanity_check_failed"}

                # Write the new SKILL.md
                skill_md_path.write_text(new_md + "\n", encoding="utf-8")

                logger.info(
                    "Skill self-rewrite: %s SKILL.md rewritten (%d -> %d chars, %d failure traces analyzed)",
                    _skill_id, len(original_md), len(new_md), len(failure_traces),
                )

                return {
                    "skill_id": _skill_id,
                    "rewritten": True,
                    "original_size": len(original_md),
                    "new_size": len(new_md),
                    "failures_analyzed": len(failure_traces),
                }

            except Exception as exc:
                logger.error("Skill self-rewrite failed for %s: %s", _skill_id, exc)
                return {"skill_id": _skill_id, "rewritten": False, "reason": str(exc)[:200]}

        result = await step.run(f"rewrite-{skill_id}", _rewrite_skill_md)
        rewritten_skills.append(result)

    # ── Step 4: Create new skills from unmatched capability patterns ──

    async def _detect_new_skill_opportunities():
        """Find capability invocations that happen repeatedly with no skill match.

        When users manually invoke capabilities (via direct chat, not via skill)
        more than N times with similar messages, that's a signal for a new skill.
        """
        async with get_async_session() as db:
            from app.models.capability_invocation import CapabilityInvocation
            cutoff = datetime.utcnow() - timedelta(days=EVOLUTION_LOOKBACK_DAYS)

            # Find capability keys that were invoked but have no corresponding SkillExecution
            # (meaning no skill was activated — the orchestrator matched tool_intents directly)
            result = await db.execute(
                select(
                    CapabilityInvocation.capability_key,
                    func.count().label("invocation_count"),
                )
                .where(
                    CapabilityInvocation.created_at >= cutoff,
                    CapabilityInvocation.status == "completed",
                )
                .group_by(CapabilityInvocation.capability_key)
                .having(func.count() >= 5)
            )
            frequent_caps = {row[0]: row[1] for row in result.all()}

            # Filter out capabilities that already have a skill
            skills = _load_all_skills()
            skill_capability_map: set[str] = set()
            for skill in skills.values():
                # Skills reference capabilities in their SKILL.md
                for pattern in skill.trigger_patterns:
                    skill_capability_map.add(pattern.lower())

            opportunities = []
            for cap_key, count in frequent_caps.items():
                # Check if any skill already covers this capability
                has_skill = any(
                    cap_key.lower() in s.skill_md_content.lower()
                    for s in skills.values()
                )
                if not has_skill and count >= 5:
                    opportunities.append({
                        "capability_key": cap_key,
                        "invocation_count": count,
                    })

            return opportunities

    new_skill_opps = await step.run("detect-new-skill-opportunities", _detect_new_skill_opportunities)

    created_skills: list[dict[str, Any]] = []

    for opp in (new_skill_opps or [])[:3]:  # Max 3 new skills per evolution cycle
        cap_key = opp["capability_key"]

        async def _create_skill_from_capability(_cap_key: str = cap_key, _opp: dict = opp):
            try:
                from app.services.growth_llm import GrowthLLMClient

                # Load an existing skill as a reference template
                skills = _load_all_skills()
                reference_skill = next(iter(skills.values())) if skills else None
                reference_md = reference_skill.skill_md_content[:2000] if reference_skill else ""
                reference_schema = json.dumps(reference_skill.schema, indent=2)[:1000] if reference_skill else "{}"

                create_prompt = (
                    "You are a skill engineer for Stimulir, an AI-powered finance/ops platform.\n\n"
                    "Users frequently invoke the capability `{cap_key}` without any skill guiding the LLM. "
                    "Create a new skill that helps the LLM invoke this capability correctly.\n\n"
                    f"## Capability key: `{_cap_key}`\n"
                    f"## Times invoked (last 30 days): {_opp['invocation_count']}\n\n"
                    "## Reference skill format\n\n"
                    f"### Example SKILL.md:\n```markdown\n{reference_md}\n```\n\n"
                    f"### Example schema.json:\n```json\n{reference_schema}\n```\n\n"
                    "## Task\n\n"
                    "Create TWO files for the new skill:\n\n"
                    "1. First output a JSON block for schema.json:\n"
                    '```json\n{"id": "...", "name": "...", ...}\n```\n\n'
                    "2. Then output the SKILL.md content after a `---SKILL.md---` separator.\n\n"
                    "The skill should:\n"
                    f"- Have trigger patterns that match natural language requests for `{_cap_key}`\n"
                    "- Include clear instructions for the LLM to produce a tool_intents JSON block\n"
                    "- Set domain to empty string (domain-agnostic)\n"
                    "- Follow the exact format of the reference examples\n"
                )

                llm = GrowthLLMClient()
                response = await llm.generate(
                    prompt=create_prompt,
                    system_prompt="You are a technical writer creating skill definition files. Output the schema.json and SKILL.md content as specified.",
                )

                if not response.get("success") or not response.get("content"):
                    return {"capability_key": _cap_key, "created": False, "reason": "llm_failed"}

                content = response["content"]

                # Parse schema.json from the response
                schema_match = re.search(r'```json\s*(\{.*?\})\s*```', content, re.DOTALL)
                if not schema_match:
                    return {"capability_key": _cap_key, "created": False, "reason": "no_schema_json"}

                try:
                    new_schema = json.loads(schema_match.group(1))
                except json.JSONDecodeError:
                    return {"capability_key": _cap_key, "created": False, "reason": "invalid_schema_json"}

                # Parse SKILL.md from the response
                md_separator = "---SKILL.md---"
                if md_separator in content:
                    new_md = content.split(md_separator, 1)[1].strip()
                else:
                    # Fallback: everything after the JSON block
                    after_json = content[schema_match.end():].strip()
                    # Remove any remaining code fences
                    new_md = re.sub(r'^```\w*\s*', '', after_json).strip()
                    new_md = re.sub(r'\s*```$', '', new_md).strip()

                if not new_md or len(new_md) < 100:
                    return {"capability_key": _cap_key, "created": False, "reason": "skill_md_too_short"}

                # Ensure skill_id is safe for filesystem
                skill_id = new_schema.get("id", _cap_key).replace("-", "_").replace(" ", "_").lower()
                skill_id = re.sub(r'[^a-z0-9_]', '', skill_id)
                if not skill_id:
                    return {"capability_key": _cap_key, "created": False, "reason": "invalid_skill_id"}

                # Don't overwrite existing skills
                skill_dir = SKILLS_DIR / skill_id
                if skill_dir.exists():
                    return {"capability_key": _cap_key, "created": False, "reason": "skill_already_exists"}

                # Write to disk
                skill_dir.mkdir(parents=True, exist_ok=True)
                (skill_dir / "schema.json").write_text(
                    json.dumps(new_schema, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                (skill_dir / "SKILL.md").write_text(new_md + "\n", encoding="utf-8")

                logger.info(
                    "Skill self-creation: created new skill '%s' for capability '%s' (%d invocations)",
                    skill_id, _cap_key, _opp["invocation_count"],
                )

                return {
                    "capability_key": _cap_key,
                    "created": True,
                    "skill_id": skill_id,
                    "schema_keys": list(new_schema.keys()),
                    "skill_md_size": len(new_md),
                }

            except Exception as exc:
                logger.error("Skill self-creation failed for %s: %s", _cap_key, exc)
                return {"capability_key": _cap_key, "created": False, "reason": str(exc)[:200]}

        result = await step.run(f"create-skill-{cap_key}", _create_skill_from_capability)
        created_skills.append(result)

    # ── Step 5: reload-cache ─────────────────────────────────────────────

    async def _reload_cache():
        count = reload_skills()
        # Also refresh utility scores
        try:
            from app.services.skill_loader import refresh_utility_scores
            await refresh_utility_scores()
        except Exception:
            pass
        logger.info("Skill evolution: reloaded cache with %d skills", count)
        return {"skills_loaded": count}

    cache_result = await step.run("reload-cache", _reload_cache)

    actually_evolved = [s for s in evolved_skills if s.get("evolved")]
    actually_rewritten = [s for s in rewritten_skills if s.get("rewritten")]
    actually_created = [s for s in created_skills if s.get("created")]

    return {
        "outcome": "completed",
        "candidates": len(candidates),
        "triggers_evolved": len(actually_evolved),
        "skills_rewritten": len(actually_rewritten),
        "skills_created": len(actually_created),
        "evolved_details": evolved_skills,
        "rewritten_details": rewritten_skills,
        "created_details": created_skills,
        "cache": cache_result,
    }


# ── Event emitter ────────────────────────────────────────────────────────────


async def emit_skill_evolution_event() -> None:
    """Emit a skill_evolution.due event via Choreo to trigger the evolution worker."""
    if not getattr(settings, "CHOREO_ENABLED", False):
        return
    await choreo.send(
        "skill_evolution.due",
        {"triggered_at": datetime.utcnow().isoformat()},
        idempotency_key=f"skill-evolution:{uuid.uuid4().hex[:8]}",
    )
