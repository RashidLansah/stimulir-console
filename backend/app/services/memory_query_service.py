from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from app.core.config import settings
from app.services.memory_link import link_registry

logger = logging.getLogger(__name__)


class MemoryQueryService:
    def __init__(self) -> None:
        self.base_url = str(getattr(settings, "HYBRIE_MEMORY_URL", "") or "").strip().rstrip("/")
        self.timeout = 10.0

    async def _query(self, *, business_profile_id: str, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """Route query through linked desktop tunnel or fall back to direct HTTP."""
        # Try linked desktop first
        if link_registry.is_linked("memory", business_profile_id):
            result = await link_registry.proxy_request(
                endpoint_type="memory",
                business_profile_id=business_profile_id,
                method=method,
                path=path,
                body=body,
                timeout=self.timeout,
            )
            if result is not None:
                return result
            logger.debug("Link proxy returned None for %s, falling back to direct HTTP", path)

        # Fall back to direct HTTP
        if not self.base_url:
            return {}
        url = f"{self.base_url}{path}"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            if method.upper() == "GET":
                res = await client.get(url, params=body)
            else:
                res = await client.post(url, json=body)
            return res.json() if res.is_success else {}

    async def get_finance_prompt_context(self, *, business_profile_id: str) -> dict[str, Any]:
        business_profile_id = str(business_profile_id or "").strip()
        if not business_profile_id:
            return {}
        if not self.base_url and not link_registry.is_linked("memory", business_profile_id):
            return {}

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                daily_context_res, next_actions_res, profile_patterns_res = await _gather_finance_context(
                    client,
                    self.base_url,
                    business_profile_id,
                )
            except Exception as exc:
                logger.debug("Finance memory query failed: %s", exc)
                return {}

        context: dict[str, Any] = {}
        if daily_context_res.get("daily_brief"):
            brief = daily_context_res["daily_brief"]
            context["finance_daily_brief"] = str(brief.get("summary") or "").strip()
        blockers = daily_context_res.get("blockers") or []
        if blockers:
            lines = []
            for blocker in blockers[:3]:
                detail = str(blocker.get("detail") or blocker.get("summary") or "").strip()
                if detail:
                    lines.append(f"- {detail}")
            if lines:
                context["finance_memory_blockers"] = "\n".join(lines)
        next_actions = next_actions_res.get("next_actions") or []
        if next_actions:
            lines = []
            for action in next_actions[:3]:
                summary = str(action.get("summary") or "").strip()
                if summary:
                    lines.append(f"- {summary}")
            if lines:
                context["finance_memory_next_actions"] = "\n".join(lines)
        patterns = profile_patterns_res.get("patterns") or []
        if patterns:
            lines = []
            for pattern in patterns[:3]:
                summary = str(pattern.get("summary") or "").strip()
                confidence = pattern.get("confidence")
                if summary:
                    suffix = f" (confidence={confidence})" if confidence is not None else ""
                    lines.append(f"- {summary}{suffix}")
            if lines:
                context["finance_memory_patterns"] = "\n".join(lines)
        return context


    async def get_evidence_path(
        self,
        *,
        business_profile_id: str,
        pattern_id: str | None = None,
        source_id: str | None = None,
    ) -> dict[str, Any]:
        if not business_profile_id:
            return {}
        body: dict[str, Any] = {"business_profile_id": business_profile_id}
        if pattern_id:
            body["pattern_id"] = pattern_id
        if source_id:
            body["source_id"] = source_id
        try:
            return await self._query(
                business_profile_id=business_profile_id,
                method="POST",
                path="/v1/query/evidence-path",
                body=body,
            )
        except Exception as exc:
            logger.debug("Evidence path query failed: %s", exc)
            return {}

    async def get_similar_transactions(
        self,
        *,
        business_profile_id: str,
        entity_id: str,
        limit: int = 10,
    ) -> dict[str, Any]:
        if not business_profile_id or not entity_id:
            return {}
        try:
            return await self._query(
                business_profile_id=business_profile_id,
                method="POST",
                path="/v1/query/similar-transactions",
                body={
                    "business_profile_id": business_profile_id,
                    "entity_id": entity_id,
                    "limit": limit,
                },
            )
        except Exception as exc:
            logger.debug("Similar transactions query failed: %s", exc)
            return {}

    async def get_knowledge_summary(
        self,
        *,
        business_profile_id: str,
    ) -> dict[str, Any]:
        if not business_profile_id:
            return {}
        try:
            return await self._query(
                business_profile_id=business_profile_id,
                method="POST",
                path="/v1/query/knowledge-summary",
                body={"business_profile_id": business_profile_id},
            )
        except Exception as exc:
            logger.debug("Knowledge summary query failed: %s", exc)
            return {}


async def _gather_finance_context(client: httpx.AsyncClient, base_url: str, business_profile_id: str):
    daily_context_req = client.post(
        f"{base_url}/v1/query/daily-context",
        json={"business_profile_id": business_profile_id, "limit": 5},
    )
    next_actions_req = client.post(
        f"{base_url}/v1/query/next-actions",
        json={"business_profile_id": business_profile_id, "limit": 5},
    )
    profile_patterns_req = client.post(
        f"{base_url}/v1/query/profile-patterns",
        json={"business_profile_id": business_profile_id, "limit": 5},
    )
    daily_context_res, next_actions_res, profile_patterns_res = await asyncio.gather(
        daily_context_req,
        next_actions_req,
        profile_patterns_req,
    )
    return (
        daily_context_res.json() if daily_context_res.is_success else {},
        next_actions_res.json() if next_actions_res.is_success else {},
        profile_patterns_res.json() if profile_patterns_res.is_success else {},
    )
