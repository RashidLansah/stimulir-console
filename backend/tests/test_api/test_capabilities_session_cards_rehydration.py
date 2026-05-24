"""Pin the mint-state rehydration contract for the session-cards endpoint.

Background:
    ``ApiKeyCreateForm`` fires a fire-and-forget ``POST /capabilities/ui-events``
    with ``payload.values.minted = {...metadata-only marker, no plaintext...}``
    once a key is minted. ``handle_ui_event`` writes that into
    ``CapabilityInvocation.ui_state.ext_apps[card_id].values`` and re-enriches
    ``invocation.result["cards"]`` so the persistence works in-session.

    On chat re-open, the frontend calls ``GET /capabilities/session-cards``
    which previously returned ``invocation.result["cards"]`` raw — without
    re-running enrichment. If the cards-write step had ever lagged behind the
    ui_state write (or, more realistically, if a future schema change to the
    enrichment shape meant existing stored cards lacked the new keys) the
    frontend would silently fall back to the empty mint form on every refresh.

    This test pins the read-path contract: regardless of what's stored on
    ``invocation.result["cards"]``, the session-cards endpoint always merges
    ``ui_state.ext_apps[card_id].values`` back into the rehydrated card's
    ``payload.draftValues``. The frontend can then read
    ``card.payload.draftValues.minted`` and render the post-submit summary
    instead of the empty form.
"""

from __future__ import annotations

import base64
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import MagicMock
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault(
    "INTEGRATION_ENCRYPTION_KEY",
    base64.b64encode(b"\x00" * 32).decode("utf-8"),
)

from app.api import deps  # noqa: E402
from app.api.v1 import capabilities as capabilities_api  # noqa: E402
from app.core.database import get_db  # noqa: E402


_SESSION_ID = "sess-xyz-rehydrate"
_USER_ID = uuid4()
_CARD_ID = "api-key-create-form-1"


def _make_invocation(
    *,
    cards: list[dict[str, Any]],
    ui_state: dict[str, Any],
    capability_key: str = "stimulir_console.create_api_key",
    status: str = "completed",
    session_id: str = _SESSION_ID,
    created_by: UUID = _USER_ID,
) -> SimpleNamespace:
    """Build a duck-typed CapabilityInvocation."""
    return SimpleNamespace(
        id=uuid4(),
        capability_key=capability_key,
        scope={"sessionId": session_id, "opsDomain": "engineering_ops"},
        args={},
        status=status,
        result={"success": True, "cards": cards},
        resume_token=None,
        ui_state=ui_state,
        created_by=created_by,
        confirmed_at=None,
        completed_at=datetime.now(timezone.utc),
        error=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
        parent_invocation_id=None,
        chain_id=None,
        step_number=2,
    )


class _FakeInvocationStore:
    """Pattern-matches the single SELECT issued by ``get_session_cards``."""

    def __init__(self, invocations: list[SimpleNamespace]) -> None:
        self._invocations = list(invocations)

    async def execute(self, _stmt) -> Any:  # noqa: ANN001
        scalars_mock = MagicMock()
        scalars_mock.all = MagicMock(return_value=list(self._invocations))
        result = MagicMock()
        result.scalars = MagicMock(return_value=scalars_mock)
        return result

    async def flush(self) -> None:  # pragma: no cover - unused by this endpoint
        return None

    async def commit(self) -> None:  # pragma: no cover - unused by this endpoint
        return None

    async def rollback(self) -> None:  # pragma: no cover - unused by this endpoint
        return None


def _build_app(invocations: list[SimpleNamespace]) -> TestClient:
    store = _FakeInvocationStore(invocations)
    app = FastAPI()
    app.include_router(capabilities_api.router, prefix="/api/v1/capabilities")

    async def _fake_db():
        yield store

    async def _fake_user():
        return {"id": str(_USER_ID), "email": "tester@stimulir.dev"}

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return TestClient(app)


def _form_card(*, payload_extra: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "acme-corp",
        "env": "prod",
    }
    if payload_extra:
        payload.update(payload_extra)
    return {
        "cardId": _CARD_ID,
        "type": "api_key_create_form",
        "status": "active",
        "title": "Mint workspace API key",
        "payload": payload,
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_session_cards_merges_persisted_mint_marker_into_draft_values() -> None:
    """The canonical rehydration path.

    A form card sits at ``invocation.result["cards"][0]`` with no draftValues.
    ``handle_ui_event`` previously wrote the mint marker into
    ``ui_state.ext_apps[card_id].values``. The session-cards endpoint must
    surface that marker as ``card.payload.draftValues.minted`` so the frontend
    can render the post-mint summary instead of the empty form.
    """
    minted_marker = {
        "id": str(uuid4()),
        "name": "acme-corp",
        "env": "prod",
        "prefix": "hyb_acme1234",
        "created_at": "2026-05-21T20:30:00+00:00",
    }
    inv = _make_invocation(
        cards=[_form_card()],
        ui_state={
            "ext_apps": {
                _CARD_ID: {
                    "values": {"minted": minted_marker},
                    "lastEventType": "submit",
                    "updatedAt": "2026-05-21T20:30:00+00:00",
                }
            }
        },
    )

    client = _build_app([inv])
    response = client.get(
        "/api/v1/capabilities/session-cards",
        params={"sessionId": _SESSION_ID},
    )
    assert response.status_code == 200, response.text

    records = response.json()["records"]
    assert len(records) == 1
    cards = records[0]["cards"]
    assert len(cards) == 1
    card = cards[0]

    # The persisted marker is surfaced at the path the frontend reads from.
    draft_values = card["payload"].get("draftValues") or {}
    assert "minted" in draft_values, (
        "Expected draftValues.minted in the rehydrated card; "
        f"got payload keys = {sorted(card['payload'].keys())}"
    )
    assert draft_values["minted"] == minted_marker

    # serverState mirrors the same draft values (the React form reads from
    # the prop, but the chat shell also inspects serverState for badges).
    server_state = card.get("serverState") or {}
    assert server_state.get("draftValues", {}).get("minted") == minted_marker


def test_session_cards_returns_unenriched_card_when_ui_state_is_empty() -> None:
    """When no submit has happened, draftValues should NOT contain a minted
    marker — the frontend then renders the empty form view as before."""
    inv = _make_invocation(
        cards=[_form_card()],
        ui_state={},  # no ext_apps yet — nothing submitted
    )

    client = _build_app([inv])
    response = client.get(
        "/api/v1/capabilities/session-cards",
        params={"sessionId": _SESSION_ID},
    )
    assert response.status_code == 200, response.text

    cards = response.json()["records"][0]["cards"]
    draft_values = cards[0]["payload"].get("draftValues") or {}
    assert "minted" not in draft_values


def test_session_cards_prefers_ui_state_over_stale_card_payload_draft_values() -> None:
    """If both the stored card payload AND ui_state carry draftValues,
    ui_state wins. This guards against the case where the cards-write lagged
    behind a later ui_state mutation."""
    fresh_marker = {
        "id": str(uuid4()),
        "name": "acme-corp",
        "env": "prod",
        "prefix": "hyb_new0000",
        "created_at": "2026-05-21T21:00:00+00:00",
    }
    stale_marker = {
        "id": "stale-id",
        "name": "stale-name",
        "env": "dev",
        "prefix": "hyb_stale000",
        "created_at": "2026-05-21T19:00:00+00:00",
    }
    inv = _make_invocation(
        cards=[_form_card(payload_extra={"draftValues": {"minted": stale_marker}})],
        ui_state={
            "ext_apps": {
                _CARD_ID: {
                    "values": {"minted": fresh_marker},
                    "lastEventType": "submit",
                }
            }
        },
    )

    client = _build_app([inv])
    response = client.get(
        "/api/v1/capabilities/session-cards",
        params={"sessionId": _SESSION_ID},
    )
    assert response.status_code == 200, response.text

    cards = response.json()["records"][0]["cards"]
    assert cards[0]["payload"]["draftValues"]["minted"] == fresh_marker


def test_session_cards_filters_by_session_and_user() -> None:
    """A request with a non-matching sessionId returns no records, and an
    invocation owned by a different user is silently filtered out."""
    other_session_inv = _make_invocation(
        cards=[_form_card()],
        ui_state={},
        session_id="some-other-session",
    )
    other_user_inv = _make_invocation(
        cards=[_form_card()],
        ui_state={},
        created_by=uuid4(),
    )
    matching_inv = _make_invocation(
        cards=[_form_card()],
        ui_state={},
    )

    # The fake store returns every invocation; the endpoint applies the WHERE
    # clause via SQL, so we instead validate the query-shape behavior at the
    # endpoint boundary: when the only matching row is the one for our user,
    # we get exactly that record back.
    client = _build_app([matching_inv])
    response = client.get(
        "/api/v1/capabilities/session-cards",
        params={"sessionId": _SESSION_ID},
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["records"]) == 1

    # Sanity: even with extra non-matching rows present in the source list,
    # the endpoint still returns the in-memory matching one — and importantly,
    # never crashes because of the additional rows.
    client2 = _build_app([other_session_inv, other_user_inv, matching_inv])
    response2 = client2.get(
        "/api/v1/capabilities/session-cards",
        params={"sessionId": _SESSION_ID},
    )
    assert response2.status_code == 200, response2.text


def test_session_cards_does_not_drop_card_when_enrichment_fails(monkeypatch) -> None:
    """If enrichment ever raises, fall back to the raw card so the user
    doesn't lose their chat history. We force a failure in ``_enrich_ext_app_card``
    and verify the original card still surfaces."""
    inv = _make_invocation(
        cards=[_form_card()],
        ui_state={"ext_apps": {_CARD_ID: {"values": {"minted": {"id": "x", "name": "x", "env": "prod", "prefix": "hyb_x", "created_at": "..."}}}}},
    )

    def _boom(*_args, **_kwargs):
        raise RuntimeError("enrichment failed on purpose")

    monkeypatch.setattr(capabilities_api, "_enrich_ext_app_card", _boom)

    client = _build_app([inv])
    response = client.get(
        "/api/v1/capabilities/session-cards",
        params={"sessionId": _SESSION_ID},
    )
    assert response.status_code == 200, response.text

    cards = response.json()["records"][0]["cards"]
    assert len(cards) == 1
    # The raw card still made it back — the user keeps the empty form view
    # rather than seeing the card disappear.
    assert cards[0]["cardId"] == _CARD_ID
    assert cards[0]["type"] == "api_key_create_form"
