"""Skill loader — discovers, matches, and loads skills into prompt context.

Skills are directories under backend/skills/ with a SKILL.md and schema.json.
The loader matches user intent against skill trigger patterns and injects
the matching skill's SKILL.md content into the system prompt.

Matching strategy (priority order):
1. Semantic search via pgvector embeddings (when available)
2. Keyword pattern matching (fast fallback)
"""

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

SKILLS_DIR = Path(__file__).resolve().parent.parent.parent / "skills"

# Semantic search configuration
EMBEDDING_MODEL = os.getenv("SKILL_EMBEDDING_MODEL", "Qwen/Qwen3-Embedding-8B")
SEMANTIC_THRESHOLD = float(os.getenv("SKILL_SEMANTIC_THRESHOLD", "0.35"))
_embeddings_cache: dict[str, list[float]] = {}  # skill_id -> embedding vector


class SkillDefinition:
    __slots__ = (
        "id", "name", "domain", "version", "trigger_patterns",
        "output_format", "requires_data", "widget_type", "inline",
        "skill_md_content", "schema",
    )

    def __init__(self, schema: dict[str, Any], skill_md: str):
        self.id: str = schema.get("id", "")
        self.name: str = schema.get("name", "")
        self.domain: str = schema.get("domain", "")
        self.version: str = schema.get("version", "1.0.0")
        self.trigger_patterns: list[str] = schema.get("trigger_patterns", [])
        self.output_format: str = schema.get("output_format", "prose")
        self.requires_data: list[str] = schema.get("requires_data", [])
        self.widget_type: str = schema.get("widget_type", "")
        self.inline: bool = schema.get("inline", False)
        self.skill_md_content: str = skill_md
        self.schema: dict[str, Any] = schema

    def matches_intent(self, user_message: str, domain: str = "") -> float:
        """Return a 0-1 confidence score for how well this skill matches the user intent."""
        if self.domain and domain and self.domain != domain:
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
            if pattern_lower in text:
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


_skill_cache: dict[str, SkillDefinition] = {}
_cache_loaded = False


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
            skill = SkillDefinition(schema=schema, skill_md=skill_md)
            _skill_cache[skill.id] = skill
            logger.info("Loaded skill: %s (%s)", skill.id, skill.name)
        except Exception as exc:
            logger.warning("Failed to load skill from %s: %s", skill_dir.name, exc)

    _cache_loaded = True
    return _skill_cache


async def _embed_text(text: str) -> Optional[list[float]]:
    """Generate an embedding vector via HybrIE (OpenAI-compatible /v1/embeddings).

    Priority: HybrIE local (v0.1.6+) → Nebius cloud fallback.
    """
    try:
        import httpx
        from app.core.config import settings

        api_key = str(getattr(settings, "HYBRIE_API_KEY", "") or "").strip()
        if not api_key:
            return None

        # HybrIE v0.1.6+ proxies /v1/embeddings to the upstream provider.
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

    # Build a text representation of the skill for embedding
    skill_text = f"{skill.name}. Triggers: {', '.join(skill.trigger_patterns[:8])}. {skill.domain}."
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

    best_skill: Optional[SkillDefinition] = None
    best_score = 0.0

    for skill in skills.values():
        if skill.domain and domain and skill.domain != domain:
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

    Strategy:
    1. Try semantic search via embeddings (if available and use_semantic=True)
    2. Fall back to keyword pattern matching

    Returns the skill with the highest confidence score above threshold,
    or None if no skill matches.
    """
    skills = _load_all_skills()
    if not skills:
        return None

    # Try semantic matching first
    if use_semantic:
        semantic_result = await _semantic_match(user_message, skills, domain)
        if semantic_result:
            skill, score = semantic_result
            logger.info(
                "Semantic matched skill: %s (score=%.3f) for: %s",
                skill.id, score, user_message[:80],
            )
            return skill

    # Fall back to keyword matching
    best_skill: Optional[SkillDefinition] = None
    best_score = 0.0

    for skill in skills.values():
        score = skill.matches_intent(user_message, domain)
        if score > best_score and score >= threshold:
            best_score = score
            best_skill = skill

    if best_skill:
        logger.info(
            "Keyword matched skill: %s (score=%.2f) for: %s",
            best_skill.id, best_score, user_message[:80],
        )

    return best_skill


def get_skill_context_block(skill: SkillDefinition) -> str:
    """Format a skill for injection into the system prompt as an XML block."""
    return (
        f'<active_skill id="{skill.id}" name="{skill.name}" format="{skill.output_format}">\n'
        f"{skill.skill_md_content.strip()}\n"
        f"</active_skill>"
    )


async def match_and_format_skill(
    user_message: str,
    domain: str = "",
    threshold: float = 0.25,
) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    """Match a skill and return (formatted_context_block, skill_metadata) or (None, None).

    The context block is ready to inject into the system prompt.
    The metadata dict can be sent as a skill_activated SSE event.
    """
    skill = await match_skill(user_message, domain, threshold)
    if not skill:
        return None, None

    context_block = get_skill_context_block(skill)
    metadata = {
        "skill_id": skill.id,
        "skill_name": skill.name,
        "output_format": skill.output_format,
        "inline": skill.inline,
        "widget_type": skill.widget_type,
    }
    return context_block, metadata


def reload_skills() -> int:
    """Force reload all skills from disk. Returns the number of skills loaded."""
    global _cache_loaded
    _skill_cache.clear()
    _cache_loaded = False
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
