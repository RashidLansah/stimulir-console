"""Skill loader — discovers, matches, and loads skills into prompt context.

Skills are directories under backend/skills/ with a SKILL.md and schema.json.
The loader matches user intent against skill trigger patterns and injects
the matching skill's SKILL.md content into the system prompt.

Matching strategy (priority order — each tier catches what the previous missed):
1. Keyword pattern matching (instant, deterministic, <1ms)
2. TF-IDF similarity (fast, in-memory, no API call, <5ms)
3. Semantic search via HybrIE embeddings (understands paraphrasing, ~50ms)
"""

import json
import logging
import math
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

SKILLS_DIR = Path(__file__).resolve().parent.parent.parent / "skills"

# Semantic search configuration
EMBEDDING_MODEL = os.getenv("SKILL_EMBEDDING_MODEL", "Qwen/Qwen3-Embedding-8B")
SEMANTIC_THRESHOLD = float(os.getenv("SKILL_SEMANTIC_THRESHOLD", "0.35"))
_embeddings_cache: dict[str, list[float]] = {}  # skill_id -> embedding vector

_DOMAIN_ALIASES: dict[str, str] = {
    "engineering_workspace": "engineering_ops",
}


def _normalize_skill_domain(domain: str | None) -> str:
    raw = str(domain or "").strip()
    return _DOMAIN_ALIASES.get(raw, raw)


class SkillDefinition:
    __slots__ = (
        "id", "name", "domain", "version", "trigger_patterns",
        "output_format", "requires_data", "context_vars", "widget_type", "inline",
        "primary_capability", "primary_capability_args", "auto_dispatch_on_empty_tool_intent",
        "auto_dispatch_requires_artifact",
        "skill_md_content", "schema",
    )

    def __init__(self, schema: dict[str, Any], skill_md: str):
        self.id: str = schema.get("id", "")
        self.name: str = schema.get("name", "")
        self.domain: str = _normalize_skill_domain(schema.get("domain", ""))
        self.version: str = schema.get("version", "1.0.0")
        self.trigger_patterns: list[str] = schema.get("trigger_patterns", [])
        self.output_format: str = schema.get("output_format", "prose")
        self.requires_data: list[str] = schema.get("requires_data", [])
        self.context_vars: dict[str, Any] = schema.get("context_vars", {})
        self.widget_type: str = schema.get("widget_type", "")
        self.inline: bool = schema.get("inline", False)
        self.primary_capability: str = str(schema.get("primary_capability") or "").strip()
        primary_args = schema.get("primary_capability_args")
        self.primary_capability_args: dict[str, Any] = primary_args if isinstance(primary_args, dict) else {}
        self.auto_dispatch_on_empty_tool_intent: bool = bool(schema.get("auto_dispatch_on_empty_tool_intent", False))
        self.auto_dispatch_requires_artifact: bool = bool(schema.get("auto_dispatch_requires_artifact", False))
        self.skill_md_content: str = skill_md
        self.schema: dict[str, Any] = schema

    def matches_intent(self, user_message: str, domain: str = "") -> float:
        """Return a 0-1 confidence score for how well this skill matches the user intent."""
        requested_domain = _normalize_skill_domain(domain)
        if self.domain and requested_domain and self.domain != requested_domain:
            return 0.0

        text = user_message.lower().strip()
        if not text:
            return 0.0

        text_words = set(re.findall(r'\w+', text))
        score = 0.0
        matched_patterns = 0
        for pattern in self.trigger_patterns:
            pattern_lower = pattern.lower()
            # Exact substring match (highest confidence)
            if _pattern_matches_text(pattern_lower, text):
                weight = len(pattern_lower) / max(len(text), 1)
                score += 0.3 + (weight * 0.7)
                matched_patterns += 1
                continue
            # Word-bag match: all words in the pattern appear in the message (order-agnostic)
            pattern_words = set(re.findall(r'\w+', pattern_lower))
            if pattern_words and pattern_words.issubset(text_words):
                weight = len(pattern_words) / max(len(text_words), 1)
                score += 0.2 + (weight * 0.5)
                matched_patterns += 1

        if matched_patterns == 0:
            return 0.0

        # Cap at 1.0, boost for multiple pattern matches
        return min(1.0, score / max(matched_patterns, 1) + (matched_patterns - 1) * 0.1)


def _pattern_matches_text(pattern: str, text: str) -> bool:
    """Match trigger patterns while protecting short acronyms from word-internal hits.

    Patterns like `AR`, `GL`, or `MTD` should only match as standalone tokens,
    not inside unrelated words like `onboarding`.
    """
    candidate = str(pattern or "").strip().lower()
    haystack = str(text or "").strip().lower()
    if not candidate or not haystack:
        return False

    compact = re.sub(r"[^a-z0-9]+", "", candidate)
    if " " not in candidate and compact and len(compact) <= 3:
        token_pattern = re.compile(rf"(?<![a-z0-9]){re.escape(candidate)}(?![a-z0-9])")
        return bool(token_pattern.search(haystack))

    return candidate in haystack


_skill_cache: dict[str, SkillDefinition] = {}
_cache_loaded = False
# Utility scores from the feedback loop (skill_id -> 0.0-1.0)
# Updated periodically by the skill_evolution_worker
_skill_utility_scores: dict[str, float] = {}

_CALENDAR_INVITE_EMAIL_RE = re.compile(r"\b[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}\b", re.IGNORECASE)
_CALENDAR_INVITE_TIME_RE = re.compile(r"\b(?:at\s+)?\d{1,2}(?::\d{2})?\s?(?:am|pm)\b", re.IGNORECASE)
_CALENDAR_INVITE_HINT_RE = re.compile(
    r"\b(meeting|calendar|invite|event|book time|calendar invite)\b",
    re.IGNORECASE,
)
_INTEGRATION_SETUP_HINT_RE = re.compile(
    r"\b(connect|disconnect|reconnect|unlink|link|integration|integrations|connection|connections|provider|providers|"
    r"xero|quickbooks|attio|stripe|truelayer|gmail|outlook|free agent|free_agent|what('?s| is) connected)\b",
    re.IGNORECASE,
)
_TASK_ACTION_SUMMARY_HINT_RE = re.compile(
    r"\b(task status|status of my tasks|what('?s| is) pending|what needs attention|blocked|overdue|waiting on review|"
    r"approval queue|show me the queue|queue status|month end status|close status|in progress)\b",
    re.IGNORECASE,
)
_TASK_ACTION_DIRECTIVE_HINT_RE = re.compile(
    r"\b(approve(?: all)?|reject(?: all)?|delete task|batch approve|show details|details for|go ahead|do it|"
    r"review (?:this|that|the|task|tasks|invoice|expense|transaction|reconciliation|entry|item|details))\b",
    re.IGNORECASE,
)
_RECURRING_SCHEDULE_HINT_RE = re.compile(
    r"(\[schedule\]|\b(recurring|repeat|every\s+(day|week|month|quarter|year|monday|tuesday|wednesday|thursday|friday|saturday|sunday|weekday|weekdays)|"
    r"daily|weekly|monthly|quarterly|yearly|automate|automatically|cron|run automatically|run this again|"
    r"schedule this|set up recurring|keep running)\b)",
    re.IGNORECASE,
)
_PINNED_INTENT_RE = re.compile(r'"intent"\s*:\s*"(?P<intent>[a-z0-9_:-]+)"', re.IGNORECASE)
_FORCED_INTENT_SKILL_MAP: dict[str, str] = {
    "send_email": "send_via_email",
}


async def refresh_utility_scores() -> dict[str, float]:
    """Refresh skill utility scores from the database. Called by the evolution worker."""
    global _skill_utility_scores
    try:
        from app.core.database import get_async_session
        from app.services.skill_feedback import compute_skill_metrics
        async with get_async_session() as db:
            metrics = await compute_skill_metrics(db, since_days=30)
            for skill_id, m in metrics.items():
                _skill_utility_scores[skill_id] = m.get("success_rate", 0.5)
        logger.info("[skill-utility] Refreshed scores for %d skills", len(_skill_utility_scores))
    except Exception as exc:
        logger.debug("[skill-utility] Refresh failed: %s", exc)
    return _skill_utility_scores


def detect_forced_skill_id_from_messages(
    messages: list[Any] | None,
    intent_to_skill: dict[str, str] | None = None,
) -> str | None:
    mapping = intent_to_skill or _FORCED_INTENT_SKILL_MAP
    if not messages or not mapping:
        return None

    for raw_message in messages:
        if isinstance(raw_message, dict):
            raw_content = raw_message.get("content", "")
        else:
            raw_content = getattr(raw_message, "content", "")
        content = str(raw_content or "")
        if '"intent"' not in content:
            continue
        for match in _PINNED_INTENT_RE.finditer(content):
            intent = str(match.group("intent") or "").strip().lower()
            forced_skill_id = mapping.get(intent)
            if forced_skill_id:
                return forced_skill_id
    return None


def _load_all_skills() -> dict[str, SkillDefinition]:
    """Load all skills from the skills directory."""
    global _cache_loaded
    if _cache_loaded:
        return _skill_cache

    if not SKILLS_DIR.is_dir():
        logger.info("Skills directory not found at %s", SKILLS_DIR)
        _cache_loaded = True
        return _skill_cache

    for skill_dir in SKILLS_DIR.iterdir():
        if not skill_dir.is_dir():
            continue

        schema_path = skill_dir / "schema.json"
        skill_md_path = skill_dir / "SKILL.md"

        if not schema_path.exists() or not skill_md_path.exists():
            logger.debug("Skipping incomplete skill directory: %s", skill_dir.name)
            continue

        try:
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            skill_md = skill_md_path.read_text(encoding="utf-8")
            reference_blocks: list[str] = []
            reference_paths: list[Path] = []
            if schema.get("include_references") is True:
                reference_paths = sorted((skill_dir / "references").glob("*.md"))
            elif isinstance(schema.get("references"), list):
                reference_paths = [
                    skill_dir / str(item)
                    for item in schema.get("references", [])
                    if str(item or "").strip()
                ]
            for reference_path in reference_paths:
                try:
                    if not reference_path.exists() or not reference_path.is_file():
                        continue
                    relative_name = reference_path.relative_to(skill_dir)
                    reference_blocks.append(
                        f"\n\n---\n\n# Reference: {relative_name}\n\n"
                        f"{reference_path.read_text(encoding='utf-8').strip()}"
                    )
                except Exception as ref_exc:
                    logger.debug("Skipping skill reference %s: %s", reference_path, ref_exc)
            if reference_blocks:
                skill_md = f"{skill_md.rstrip()}{''.join(reference_blocks)}\n"
            skill = SkillDefinition(schema=schema, skill_md=skill_md)
            _skill_cache[skill.id] = skill
            logger.info("Loaded skill: %s (%s)", skill.id, skill.name)
        except Exception as exc:
            logger.warning("Failed to load skill from %s: %s", skill_dir.name, exc)

    _cache_loaded = True
    return _skill_cache


def _looks_like_calendar_invite_request(user_message: str) -> bool:
    text = str(user_message or "").strip()
    if not text:
        return False

    normalized = text.lower()
    if "[schedule]" in normalized:
        return False
    if _RECURRING_SCHEDULE_HINT_RE.search(text):
        return False
    if not _CALENDAR_INVITE_HINT_RE.search(text):
        return False

    has_attendee = bool(_CALENDAR_INVITE_EMAIL_RE.search(text) or re.search(r"\bwith\s+\S+", text, re.IGNORECASE))
    has_time = bool(_CALENDAR_INVITE_TIME_RE.search(text) or re.search(r"\b(today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", text, re.IGNORECASE))
    return has_attendee or has_time


def _skill_blocked_for_message(skill: SkillDefinition, user_message: str) -> bool:
    text = str(user_message or "")
    if skill.id == "calendar_invite" and not _CALENDAR_INVITE_HINT_RE.search(str(user_message or "")):
        return True
    if skill.id == "integration_setup" and not _INTEGRATION_SETUP_HINT_RE.search(str(user_message or "")):
        return True
    if (
        skill.id == "task_action_cards"
        and _TASK_ACTION_SUMMARY_HINT_RE.search(text)
        and not _TASK_ACTION_DIRECTIVE_HINT_RE.search(text)
    ):
        return True
    if skill.id == "schedule" and _looks_like_calendar_invite_request(user_message):
        return True
    return False


# ---------------------------------------------------------------------------
# Tier 2: TF-IDF matching — catches partial token overlap without API calls
# ---------------------------------------------------------------------------

_tfidf_idf: dict[str, float] = {}  # token → IDF weight
_tfidf_skill_vectors: dict[str, dict[str, float]] = {}  # skill_id → {token: tfidf_weight}
_tfidf_built = False


def _tokenize(text: str) -> list[str]:
    """Simple whitespace + punctuation tokenizer with lowercasing."""
    return re.findall(r"[a-z0-9]+", text.lower())


def _build_skill_corpus_text(skill: SkillDefinition) -> str:
    """Build a rich text representation of a skill for TF-IDF and embeddings."""
    parts = [skill.name]
    parts.extend(skill.trigger_patterns)
    # Extract "When to activate" and "Trigger phrases" from SKILL.md
    md = skill.skill_md_content or ""
    for section in ["When to activate", "Trigger phrases"]:
        match = re.search(rf"## {section}\s*\n(.*?)(?=\n## |\Z)", md, re.DOTALL)
        if match:
            lines = match.group(1).strip().split("\n")
            for line in lines:
                cleaned = re.sub(r"^[-*]\s*", "", line).strip().strip('"').strip("'")
                if cleaned:
                    parts.append(cleaned)
    parts.append(skill.domain.replace("_", " "))
    return " ".join(parts)


def _build_tfidf_index() -> None:
    """Build TF-IDF vectors for all loaded skills. Called once, cached."""
    global _tfidf_idf, _tfidf_skill_vectors, _tfidf_built
    if _tfidf_built:
        return

    skills = _load_all_skills()
    if not skills:
        _tfidf_built = True
        return

    # Build document frequency
    doc_freq: Counter[str] = Counter()
    skill_tokens: dict[str, list[str]] = {}
    for skill in skills.values():
        corpus_text = _build_skill_corpus_text(skill)
        tokens = _tokenize(corpus_text)
        skill_tokens[skill.id] = tokens
        unique_tokens = set(tokens)
        for token in unique_tokens:
            doc_freq[token] += 1

    n_docs = len(skills)
    # IDF: log(N / df) with smoothing
    _tfidf_idf = {
        token: math.log((n_docs + 1) / (df + 1)) + 1
        for token, df in doc_freq.items()
    }

    # TF-IDF vectors per skill
    for skill_id, tokens in skill_tokens.items():
        tf = Counter(tokens)
        max_tf = max(tf.values()) if tf else 1
        vector: dict[str, float] = {}
        for token, count in tf.items():
            # Augmented TF to prevent bias toward longer documents
            normalized_tf = 0.5 + 0.5 * (count / max_tf)
            vector[token] = normalized_tf * _tfidf_idf.get(token, 1.0)
        _tfidf_skill_vectors[skill_id] = vector

    _tfidf_built = True
    logger.info("TF-IDF index built for %d skills, %d unique tokens", n_docs, len(_tfidf_idf))


def _tfidf_score(query_tokens: list[str], skill_vector: dict[str, float]) -> float:
    """Compute TF-IDF cosine similarity between query and skill vector."""
    if not query_tokens or not skill_vector:
        return 0.0

    # Build query vector
    qtf = Counter(query_tokens)
    max_qtf = max(qtf.values()) if qtf else 1
    query_vector: dict[str, float] = {}
    for token, count in qtf.items():
        if token in _tfidf_idf:
            normalized_tf = 0.5 + 0.5 * (count / max_qtf)
            query_vector[token] = normalized_tf * _tfidf_idf[token]

    if not query_vector:
        return 0.0

    # Cosine similarity
    dot = sum(query_vector.get(t, 0) * skill_vector.get(t, 0) for t in set(query_vector) | set(skill_vector))
    mag_q = math.sqrt(sum(v * v for v in query_vector.values()))
    mag_s = math.sqrt(sum(v * v for v in skill_vector.values()))
    if mag_q == 0 or mag_s == 0:
        return 0.0
    return dot / (mag_q * mag_s)


def _tfidf_match(
    user_message: str,
    skills: dict[str, SkillDefinition],
    domain: str = "",
    threshold: float = 0.15,
) -> Optional[tuple[SkillDefinition, float]]:
    """Match skills using TF-IDF similarity. Returns (skill, score) or None."""
    _build_tfidf_index()
    query_tokens = _tokenize(user_message)
    if not query_tokens:
        return None
    requested_domain = _normalize_skill_domain(domain)

    best_skill: Optional[SkillDefinition] = None
    best_score = 0.0

    for skill in skills.values():
        if skill.domain and requested_domain and skill.domain != requested_domain:
            continue
        if _skill_blocked_for_message(skill, user_message):
            continue
        vector = _tfidf_skill_vectors.get(skill.id)
        if not vector:
            continue
        score = _tfidf_score(query_tokens, vector)
        if score > best_score and score >= threshold:
            best_score = score
            best_skill = skill

    if best_skill:
        return best_skill, best_score
    return None


async def _embed_text(text: str) -> Optional[list[float]]:
    """Generate an embedding vector via HybrIE (OpenAI-compatible /v1/embeddings).

    Uses the configured HybrIE endpoint (v0.1.10+) for local inference routing.
    """
    try:
        import httpx
        from app.core.config import settings

        api_key = str(getattr(settings, "HYBRIE_API_KEY", "") or "").strip()
        if not api_key:
            return None

        # HybrIE v0.1.10+ exposes the embeddings endpoint used by skill matching.
        hybrie_url = str(getattr(settings, "HYBRIE_API_URL", "") or "").strip().rstrip("/")
        if not hybrie_url:
            return None

        async with httpx.AsyncClient(timeout=15.0) as client:
            for base_url in [hybrie_url]:
                if not base_url:
                    continue
                try:
                    resp = await client.post(
                        f"{base_url}/embeddings",
                        headers={"Authorization": f"Bearer {api_key}"},
                        json={"model": EMBEDDING_MODEL, "input": text},
                    )
                    if resp.status_code == 404:
                        continue  # This endpoint doesn't support embeddings
                    resp.raise_for_status()
                    data = resp.json()
                    return data["data"][0]["embedding"]
                except httpx.HTTPStatusError:
                    continue

        return None
    except Exception as exc:
        logger.debug("Embedding generation failed: %s", exc)
        return None


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    mag_a = sum(x * x for x in a) ** 0.5
    mag_b = sum(x * x for x in b) ** 0.5
    if mag_a == 0 or mag_b == 0:
        return 0.0
    return dot / (mag_a * mag_b)


async def _get_skill_embedding(skill: SkillDefinition) -> Optional[list[float]]:
    """Get or compute the embedding for a skill's description."""
    if skill.id in _embeddings_cache:
        return _embeddings_cache[skill.id]

    # Build a rich text representation for embedding (same corpus as TF-IDF)
    skill_text = _build_skill_corpus_text(skill)
    embedding = await _embed_text(skill_text)
    if embedding:
        _embeddings_cache[skill.id] = embedding
    return embedding


async def _semantic_match(
    user_message: str,
    skills: dict[str, SkillDefinition],
    domain: str = "",
) -> Optional[tuple[SkillDefinition, float]]:
    """Match skills using semantic similarity. Returns (skill, score) or None."""
    query_embedding = await _embed_text(user_message)
    if not query_embedding:
        return None
    requested_domain = _normalize_skill_domain(domain)

    best_skill: Optional[SkillDefinition] = None
    best_score = 0.0

    for skill in skills.values():
        if skill.domain and requested_domain and skill.domain != requested_domain:
            continue
        if _skill_blocked_for_message(skill, user_message):
            continue
        skill_embedding = await _get_skill_embedding(skill)
        if not skill_embedding:
            continue
        score = _cosine_similarity(query_embedding, skill_embedding)
        if score > best_score and score >= SEMANTIC_THRESHOLD:
            best_score = score
            best_skill = skill

    if best_skill:
        return best_skill, best_score
    return None


async def match_skill(
    user_message: str,
    domain: str = "",
    threshold: float = 0.25,
    use_semantic: bool = True,
) -> Optional[SkillDefinition]:
    """Find the best matching skill for the user's message.

    Three-tier strategy (each catches what the previous missed):
    1. Keyword pattern matching — instant, deterministic (<1ms)
    2. TF-IDF similarity — in-memory, no API call (<5ms)
    3. HybrIE semantic embeddings — understands paraphrasing (~50ms)

    Returns the skill with the highest confidence score above threshold,
    or None if no skill matches.
    """
    skills = _load_all_skills()
    if not skills:
        return None

    # ── Tier 1: Keyword pattern matching (instant, deterministic) ──────
    best_skill: Optional[SkillDefinition] = None
    best_score = 0.0

    for skill in skills.values():
        if _skill_blocked_for_message(skill, user_message):
            continue
        score = skill.matches_intent(user_message, domain)
        if score >= threshold:
            # Tiebreaker: utility_score from feedback loop (if available)
            utility = _skill_utility_scores.get(skill.id, 0.5)
            effective_score = score + (utility * 0.05)  # Small boost, max 0.05
            if effective_score > best_score:
                best_score = effective_score
                best_skill = skill

    if best_skill:
        logger.info(
            "[tier1-keyword] Matched skill: %s (score=%.2f, utility=%.2f) for: %s",
            best_skill.id, best_score, _skill_utility_scores.get(best_skill.id, 0.5), user_message[:80],
        )
        return best_skill

    # ── Tier 2: TF-IDF similarity (fast, no API call) ─────────────────
    tfidf_result = _tfidf_match(user_message, skills, domain, threshold=0.15)
    if tfidf_result:
        skill, score = tfidf_result
        logger.info(
            "[tier2-tfidf] Matched skill: %s (score=%.3f) for: %s",
            skill.id, score, user_message[:80],
        )
        return skill

    # ── Tier 3: HybrIE semantic embeddings (understands paraphrasing) ──
    if use_semantic:
        semantic_result = await _semantic_match(user_message, skills, domain)
        if semantic_result:
            skill, score = semantic_result
            logger.info(
                "[tier3-semantic] Matched skill: %s (score=%.3f) for: %s",
                skill.id, score, user_message[:80],
            )
            return skill

    logger.debug("[skill-match] No skill matched for: %s", user_message[:80])
    return best_skill


def get_skill_context_block(
    skill: SkillDefinition,
    runtime_context: dict[str, Any] | None = None,
    response_surface: str | None = None,
) -> str:
    """Format a skill for injection into the system prompt as an XML block.

    If the skill schema defines ``context_vars``, resolved values from
    ``runtime_context`` are interpolated into the SKILL.md content using
    ``{var_name}`` placeholders.  Unresolved vars are left as-is.
    """
    content = skill.skill_md_content.strip()

    if skill.context_vars and runtime_context:
        replacements: dict[str, str] = {}
        for var_name, var_def in skill.context_vars.items():
            source_key = var_def.get("source", var_name) if isinstance(var_def, dict) else str(var_def)
            default = var_def.get("default", "") if isinstance(var_def, dict) else ""
            value = runtime_context.get(source_key) or runtime_context.get(var_name) or default
            if value:
                replacements[var_name] = str(value) if not isinstance(value, str) else value
        for var_name, value in replacements.items():
            content = content.replace(f"{{{var_name}}}", value)

    surface = str(response_surface or "").strip().lower()

    # Inline widget skills are useful on desktop/web, but channels like Slack,
    # WhatsApp, and Telegram need concise channel-native text instead.
    if surface in {"slack", "whatsapp", "telegram"} and skill.output_format == "inline_widget":
        label = {
            "slack": "Slack",
            "whatsapp": "WhatsApp",
            "telegram": "Telegram",
        }.get(surface, surface.title() or "Chat")
        return (
            f'<active_skill id="{skill.id}" name="{skill.name}" format="{surface}_text">\n'
            f'Apply the analytical intent of the "{skill.name}" skill, but render it for {label}.\n'
            "Important output rules:\n"
            "- Do NOT output HTML, SVG, XML, JSON artifacts, antArtifact tags, code fences, or widget markup.\n"
            "- Summarize the same insight in natural language with a short opening sentence and 3-6 flat bullets.\n"
            "- Include the key numbers, risks, and one clear recommended next action.\n"
            "- If the desktop skill would show interactive controls or batch actions, describe the recommended action in plain text instead.\n"
            "</active_skill>"
        )

    block = (
        f'<active_skill id="{skill.id}" name="{skill.name}" format="{skill.output_format}">\n'
        f"{content}\n"
        f"</active_skill>"
    )

    # For inline_widget skills, add explicit enforcement so the LLM doesn't
    # fall back to plain text or artifact output.
    if skill.output_format == "inline_widget" and skill.inline:
        block += (
            "\n\n<widget_output_enforcement>\n"
            "CRITICAL: The matched skill requires inline HTML widget output.\n"
            "You MUST embed at least one raw HTML <div> widget in your response.\n"
            "Write the widget HTML on a single line between blank lines.\n"
            "Do NOT use antArtifact tags. Do NOT output only plain text.\n"
            "Pattern: prose paragraph, then blank line, then <div>widget</div>, then blank line, then prose.\n"
            "</widget_output_enforcement>"
        )

    return block


async def match_and_format_skill(
    user_message: str,
    domain: str = "",
    threshold: float = 0.25,
    runtime_context: dict[str, Any] | None = None,
    response_surface: str | None = None,
) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    """Match a skill and return (formatted_context_block, skill_metadata) or (None, None).

    The context block is ready to inject into the system prompt.
    If the skill defines ``context_vars``, values from ``runtime_context``
    are interpolated into the SKILL.md content.
    The metadata dict can be sent as a skill_activated SSE event.
    """
    skill = await match_skill(user_message, domain, threshold)
    if not skill:
        return None, None

    context_block = get_skill_context_block(
        skill,
        runtime_context=runtime_context,
        response_surface=response_surface,
    )
    metadata = {
        "skill_id": skill.id,
        "skill_name": skill.name,
        "skill_version": skill.version,
        "output_format": skill.output_format,
        "inline": skill.inline,
        "widget_type": skill.widget_type,
        "primary_capability": skill.primary_capability,
        "primary_capability_args": skill.primary_capability_args,
        "auto_dispatch_on_empty_tool_intent": skill.auto_dispatch_on_empty_tool_intent,
        "auto_dispatch_requires_artifact": skill.auto_dispatch_requires_artifact,
    }
    return context_block, metadata


def restore_skill_from_context(
    context: dict[str, Any] | None,
    *,
    domain: str = "",
    runtime_context: dict[str, Any] | None = None,
    response_surface: str | None = None,
) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    """Rehydrate a previously-active skill from request context.

    This is used for continuation turns where the current user prompt may be a
    short follow-up like "continue" and skill matching would be too weak to
    re-select the correct skill. The caller is still responsible for deciding
    when it is appropriate to trust the carried-forward skill.
    """
    ctx = context if isinstance(context, dict) else {}
    raw_meta = ctx.get("_active_skill") if isinstance(ctx.get("_active_skill"), dict) else {}
    skill_id = str(
        raw_meta.get("skill_id")
        or raw_meta.get("id")
        or ctx.get("skill_id")
        or ctx.get("active_skill_id")
        or ""
    ).strip()
    if not skill_id:
        return None, None

    skill = get_skill_definition(skill_id)
    if not skill:
        return None, None
    requested_domain = _normalize_skill_domain(domain)
    if skill.domain and requested_domain and skill.domain != requested_domain:
        return None, None

    context_block = get_skill_context_block(
        skill,
        runtime_context=runtime_context,
        response_surface=response_surface,
    )
    metadata = {
        "skill_id": skill.id,
        "skill_name": skill.name,
        "skill_version": skill.version,
        "output_format": skill.output_format,
        "inline": skill.inline,
        "widget_type": skill.widget_type,
        "primary_capability": skill.primary_capability,
        "primary_capability_args": skill.primary_capability_args,
        "auto_dispatch_on_empty_tool_intent": skill.auto_dispatch_on_empty_tool_intent,
        "auto_dispatch_requires_artifact": skill.auto_dispatch_requires_artifact,
    }
    return context_block, metadata


def reload_skills() -> int:
    """Force reload all skills from disk. Returns the number of skills loaded."""
    global _cache_loaded, _tfidf_built
    _skill_cache.clear()
    _cache_loaded = False
    _tfidf_built = False
    _tfidf_idf.clear()
    _tfidf_skill_vectors.clear()
    _embeddings_cache.clear()
    skills = _load_all_skills()
    return len(skills)


def list_skills() -> list[dict[str, Any]]:
    """Return a summary of all loaded skills."""
    skills = _load_all_skills()
    return [
        {
            "id": s.id,
            "name": s.name,
            "domain": s.domain,
            "output_format": s.output_format,
            "trigger_patterns": s.trigger_patterns,
            "inline": s.inline,
        }
        for s in skills.values()
    ]


def get_skill_definition(skill_id: str) -> Optional[SkillDefinition]:
    """Return a loaded skill definition by id, if present."""
    if not skill_id:
        return None
    return _load_all_skills().get(str(skill_id).strip())
