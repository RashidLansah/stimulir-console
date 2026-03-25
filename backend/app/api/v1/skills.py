"""Skills management API — list, get, update, reload skills."""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api import deps
from app.services.skill_loader import (
    SKILLS_DIR,
    list_skills,
    match_skill,
    reload_skills,
    _load_all_skills,
)

logger = logging.getLogger(__name__)
router = APIRouter()


class SkillSummary(BaseModel):
    id: str
    name: str
    domain: str
    output_format: str
    trigger_patterns: list[str]
    inline: bool


class SkillDetail(BaseModel):
    id: str
    name: str
    domain: str
    version: str
    output_format: str
    trigger_patterns: list[str]
    requires_data: list[str]
    widget_type: str
    inline: bool
    skill_md: str
    schema_raw: dict[str, Any]


class SkillUpdateRequest(BaseModel):
    skill_md: Optional[str] = None
    schema_updates: Optional[dict[str, Any]] = None


class SkillTestRequest(BaseModel):
    message: str
    domain: str = "finance_ops"


class SkillTestResponse(BaseModel):
    matched: bool
    skill_id: Optional[str] = None
    skill_name: Optional[str] = None
    match_method: str = "keyword"
    score: float = 0.0


@router.get("/skills", response_model=list[SkillSummary])
async def list_all_skills(
    _current_user: dict = Depends(deps.get_current_user),
):
    """List all registered skills."""
    return list_skills()


@router.get("/skills/{skill_id}", response_model=SkillDetail)
async def get_skill(
    skill_id: str,
    _current_user: dict = Depends(deps.get_current_user),
):
    """Get full skill detail including SKILL.md content."""
    skills = _load_all_skills()
    skill = skills.get(skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_id}' not found")
    return SkillDetail(
        id=skill.id,
        name=skill.name,
        domain=skill.domain,
        version=skill.version,
        output_format=skill.output_format,
        trigger_patterns=skill.trigger_patterns,
        requires_data=skill.requires_data,
        widget_type=skill.widget_type,
        inline=skill.inline,
        skill_md=skill.skill_md_content,
        schema_raw=skill.schema,
    )


@router.put("/skills/{skill_id}")
async def update_skill(
    skill_id: str,
    body: SkillUpdateRequest,
    _current_user: dict = Depends(deps.get_current_user),
):
    """Update a skill's SKILL.md and/or schema.json on disk."""
    skill_dir = SKILLS_DIR / skill_id
    if not skill_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Skill directory '{skill_id}' not found")

    updated = []

    if body.skill_md is not None:
        skill_md_path = skill_dir / "SKILL.md"
        skill_md_path.write_text(body.skill_md, encoding="utf-8")
        updated.append("SKILL.md")

    if body.schema_updates is not None:
        schema_path = skill_dir / "schema.json"
        existing = {}
        if schema_path.exists():
            existing = json.loads(schema_path.read_text(encoding="utf-8"))
        merged = {**existing, **body.schema_updates}
        schema_path.write_text(json.dumps(merged, indent=2), encoding="utf-8")
        updated.append("schema.json")

    # Reload skills cache
    count = reload_skills()
    return {"success": True, "updated": updated, "total_skills": count}


@router.post("/skills/reload")
async def reload_all_skills(
    _current_user: dict = Depends(deps.get_current_user),
):
    """Force reload all skills from disk."""
    count = reload_skills()
    return {"success": True, "total_skills": count, "skills": list_skills()}


@router.post("/skills/test", response_model=SkillTestResponse)
async def test_skill_match(
    body: SkillTestRequest,
    _current_user: dict = Depends(deps.get_current_user),
):
    """Test which skill would match a given message."""
    skill = await match_skill(
        user_message=body.message,
        domain=body.domain,
        use_semantic=True,
    )
    if not skill:
        return SkillTestResponse(matched=False)
    return SkillTestResponse(
        matched=True,
        skill_id=skill.id,
        skill_name=skill.name,
        match_method="semantic+keyword",
        score=skill.matches_intent(body.message, body.domain),
    )
