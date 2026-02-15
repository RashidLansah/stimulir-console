from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.growth import GrowthArtifact, GrowthNotionConfig, GrowthPlaybook
from app.services.notion_mcp import NotionMCPClient

logger = logging.getLogger(__name__)


def _rt(value: Optional[str]) -> list[dict]:
    text = (value or "").strip()
    if not text:
        return []
    return [{"text": {"content": text[:2000]}}]


def _paragraphs_from_jsonish(value: Any) -> list[dict]:
    if value is None:
        return []
    try:
        import json

        text = json.dumps(value, indent=2, sort_keys=True)
    except Exception:
        text = str(value)
    parts = [p.strip() for p in text.split("\n") if p.strip()]
    out: list[dict] = []
    for p in parts[:50]:
        out.append({"object": "block", "type": "paragraph", "paragraph": {"rich_text": _rt(p)}})
    return out


async def _get_or_create_config(db: AsyncSession) -> GrowthNotionConfig:
    result = await db.execute(select(GrowthNotionConfig))
    cfg = result.scalar_one_or_none()
    if cfg:
        return cfg
    cfg = GrowthNotionConfig(is_connected=False)
    db.add(cfg)
    await db.flush()
    return cfg


async def setup_growth_notion_workspace(
    db: AsyncSession,
    *,
    parent_page_id: str,
    integration_token: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Create minimal Growth Ops Notion databases (Playbooks + Artifacts) under the given parent page.
    """
    client = NotionMCPClient(integration_token=integration_token)
    cfg = await _get_or_create_config(db)

    playbooks = await client.create_database(
        parent_id=parent_page_id,
        title="Playbooks",
        icon="book",
        properties={
            "Name": {"type": "title"},
            "Status": {"type": "select", "options": ["active", "archived", "draft"]},
            "Updated": {"type": "date"},
        },
    )
    artifacts = await client.create_database(
        parent_id=parent_page_id,
        title="Artifacts",
        icon="package",
        properties={
            "Name": {"type": "title"},
            "Type": {"type": "select", "options": ["email_sequence", "landing_page", "demo_script", "linkedin_sequence", "objection_handler", "case_study", "one_pager"]},
            "Status": {"type": "select", "options": ["draft", "approved", "published", "archived"]},
            "Updated": {"type": "date"},
        },
    )

    cfg.root_page_id = parent_page_id
    cfg.playbooks_db_id = playbooks.get("id")
    cfg.artifacts_db_id = artifacts.get("id")
    cfg.is_connected = True
    cfg.last_sync_at = None
    cfg.last_sync_status = None
    cfg.last_sync_error = None
    cfg.updated_at = datetime.utcnow()
    await db.commit()

    return {
        "root_page_id": cfg.root_page_id,
        "playbooks_db_id": cfg.playbooks_db_id,
        "artifacts_db_id": cfg.artifacts_db_id,
        "pipeline_db_id": None,
        "experiments_db_id": None,
        "metrics_page_id": None,
    }


async def publish_growth_playbook(db: AsyncSession, *, playbook_id: str, integration_token: Optional[str] = None) -> str:
    client = NotionMCPClient(integration_token=integration_token)
    cfg = await _get_or_create_config(db)
    if not cfg.playbooks_db_id:
        raise ValueError("Playbooks database not configured in Notion")

    result = await db.execute(select(GrowthPlaybook).where(GrowthPlaybook.id == playbook_id))
    pb = result.scalar_one_or_none()
    if not pb:
        raise ValueError("Playbook not found")

    props = {
        "Name": {"title": [{"text": {"content": pb.name[:2000]}}]},
        "Status": {"select": {"name": str(pb.status or "active")}},
        "Updated": {"date": {"start": (pb.updated_at or datetime.utcnow()).isoformat()}},
    }

    children: list[dict] = []
    if pb.description:
        children.extend(_paragraphs_from_jsonish(pb.description))
    for label, val in [
        ("Tagline", pb.tagline),
        ("Positioning", pb.positioning_statement),
        ("Value Props", pb.value_props),
        ("Objection Handlers", pb.objection_handlers),
        ("Proof Points", pb.proof_points),
        ("Discovery Questions", pb.discovery_questions),
        ("Competitive Matrix", pb.competitive_matrix),
    ]:
        if val:
            children.append({"object": "block", "type": "heading_3", "heading_3": {"rich_text": _rt(label)}})
            children.extend(_paragraphs_from_jsonish(val))

    if pb.notion_page_id:
        await client.update_page(page_id=pb.notion_page_id, properties=props, children=children)
        page_id = pb.notion_page_id
    else:
        created = await client.add_database_item(database_id=cfg.playbooks_db_id, properties=props)
        page_id = created.get("id")
        pb.notion_page_id = page_id

    pb.notion_synced_at = datetime.utcnow()
    await db.commit()
    return str(page_id)


async def publish_growth_artifact(db: AsyncSession, *, artifact_id: str, integration_token: Optional[str] = None) -> str:
    client = NotionMCPClient(integration_token=integration_token)
    cfg = await _get_or_create_config(db)
    if not cfg.artifacts_db_id:
        raise ValueError("Artifacts database not configured in Notion")

    result = await db.execute(select(GrowthArtifact).where(GrowthArtifact.id == artifact_id))
    artifact = result.scalar_one_or_none()
    if not artifact:
        raise ValueError("Artifact not found")

    props = {
        "Name": {"title": [{"text": {"content": artifact.name[:2000]}}]},
        "Type": {"select": {"name": str(artifact.artifact_type or "email_sequence")}},
        "Status": {"select": {"name": str(artifact.status or "draft")}},
        "Updated": {"date": {"start": (artifact.updated_at or datetime.utcnow()).isoformat()}},
    }

    children: list[dict] = []
    if artifact.description:
        children.extend(_paragraphs_from_jsonish(artifact.description))
    if artifact.content:
        children.append({"object": "block", "type": "heading_3", "heading_3": {"rich_text": _rt("Content")}})
        children.extend(_paragraphs_from_jsonish(artifact.content))

    if artifact.notion_page_id:
        await client.update_page(page_id=artifact.notion_page_id, properties=props, children=children)
        page_id = artifact.notion_page_id
    else:
        created = await client.add_database_item(database_id=cfg.artifacts_db_id, properties=props)
        page_id = created.get("id")
        artifact.notion_page_id = page_id

    artifact.notion_synced_at = datetime.utcnow()
    await db.commit()
    return str(page_id)


async def sync_growth_to_notion(
    db: AsyncSession,
    *,
    sync_artifacts: bool = True,
    sync_playbooks: bool = True,
    integration_token: Optional[str] = None,
) -> Dict[str, Any]:
    cfg = await _get_or_create_config(db)
    if not cfg.is_connected:
        raise ValueError("Notion is not configured")

    results: Dict[str, Any] = {"artifacts_synced": 0, "playbooks_synced": 0, "errors": []}

    if sync_playbooks:
        rows = (await db.execute(select(GrowthPlaybook))).scalars().all()
        for pb in rows:
            try:
                await publish_growth_playbook(db, playbook_id=str(pb.id), integration_token=integration_token)
                results["playbooks_synced"] += 1
            except Exception as exc:
                results["errors"].append(f"Playbook {pb.id}: {exc}")

    if sync_artifacts:
        rows = (await db.execute(select(GrowthArtifact))).scalars().all()
        for a in rows:
            try:
                await publish_growth_artifact(db, artifact_id=str(a.id), integration_token=integration_token)
                results["artifacts_synced"] += 1
            except Exception as exc:
                results["errors"].append(f"Artifact {a.id}: {exc}")

    cfg.last_sync_at = datetime.utcnow()
    cfg.last_sync_status = "success" if not results["errors"] else "partial"
    cfg.last_sync_error = "\n".join(results["errors"])[:2000] if results["errors"] else None
    await db.commit()

    return results

