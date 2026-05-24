"""Tests for the P0.7 Stimulir Console capability handlers.

Drives each handler through ``capabilities_gateway.execute_capability``:

- First call (``confirmed=False``) — capability returns the framework
  ``pending_confirmation`` envelope.
- Second call (``confirmed=True``) — handler runs and emits the right card
  type with workspace data.

The BYOK add tests also assert that the plaintext secret is never echoed
back into the response payload.
"""

from __future__ import annotations

import importlib
import sys
import types
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest


# ---------------------------------------------------------------------------
# Pre-import stubs — match the pattern used in test_capabilities_gateway_*.
# Without these, importing the gateway pulls in posthog / supabase / openpyxl
# which are unavailable in the test environment.
# ---------------------------------------------------------------------------


class _FakePosthogClient:
    def __init__(self, *args, **kwargs) -> None:
        pass

    def shutdown(self) -> None:
        return None


class _FakePosthogContext:
    def __enter__(self):
        return None

    def __exit__(self, exc_type, exc, tb):
        return False


sys.modules.setdefault(
    "posthog",
    types.SimpleNamespace(
        Posthog=_FakePosthogClient,
        new_context=lambda: _FakePosthogContext(),
        identify_context=lambda *args, **kwargs: None,
    ),
)
sys.modules.setdefault(
    "supabase",
    types.SimpleNamespace(
        create_client=lambda *args, **kwargs: None,
        Client=object,
    ),
)
sys.modules.setdefault(
    "openpyxl",
    types.SimpleNamespace(
        Workbook=object,
        styles=types.SimpleNamespace(Alignment=object, Font=object),
    ),
)
sys.modules.setdefault(
    "openpyxl.styles",
    types.SimpleNamespace(Alignment=object, Font=object),
)


cg = importlib.import_module("app.services.capabilities_gateway")
workspace_api_keys_api = cg.workspace_api_keys_api
workspace_byok_api = cg.workspace_byok_api


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


TEST_USER_ID = "11111111-1111-1111-1111-111111111111"
TEST_BP_ID = "22222222-2222-2222-2222-222222222222"


def _make_invocation(*, capability_key: str) -> SimpleNamespace:
    """Lightweight stand-in for the SQLAlchemy ``CapabilityInvocation`` row.

    The gateway only ever mutates ``status``, ``ui_state``, ``result``,
    ``completed_at``, ``confirmed_at``, ``step_number`` — all attribute writes
    not lookups, so SimpleNamespace is enough.
    """
    return SimpleNamespace(
        id=uuid4(),
        capability_key=capability_key,
        scope={"businessProfileId": TEST_BP_ID},
        args={},
        ui_state={},
        result={},
        status="running",
        completed_at=None,
        confirmed_at=None,
        step_number=0,
        error=None,
    )


class _FakeDB:
    """Minimal AsyncSession stub used to drive the gateway."""

    def __init__(self) -> None:
        self.flush = AsyncMock()
        self.add = MagicMock()
        self.commit = AsyncMock()
        self.refresh = AsyncMock()
        self._execute_side_effects: list = []
        self.execute = AsyncMock(side_effect=self._dispatch_execute)

    async def _dispatch_execute(self, stmt):
        if not self._execute_side_effects:
            return MagicMock()
        value = self._execute_side_effects.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class _ScalarResult:
    def __init__(self, value=None) -> None:
        self._value = value

    def scalar_one_or_none(self):
        return self._value


def _scope_for_test(bp_id: str = TEST_BP_ID) -> SimpleNamespace:
    return SimpleNamespace(business_profile_id=UUID(bp_id), profile=None)


def _patch_invocation_creator(monkeypatch) -> list[SimpleNamespace]:
    """Skip the real ``_create_invocation`` DB write — return a SimpleNamespace."""
    created: list[SimpleNamespace] = []

    async def _fake_create_invocation(*, db, current_user, capability_key, scope, args, **kwargs):
        invocation = _make_invocation(capability_key=capability_key)
        invocation.scope = scope
        invocation.args = args
        created.append(invocation)
        return invocation

    monkeypatch.setattr(cg, "_create_invocation", _fake_create_invocation)
    return created


def _patch_agent_action(monkeypatch) -> None:
    """The framework writes an ``AgentAction`` row on first call for confirmation
    flow. Stub the constructor + db.add so it doesn't try to hit a real DB."""

    def _fake_build_agent_action(**kwargs):
        return SimpleNamespace(
            id=uuid4(),
            status="pending",
            reviewed_by=None,
            reviewed_at=None,
            executed_at=None,
            execution_result=None,
        )

    monkeypatch.setattr(cg, "_build_agent_action", _fake_build_agent_action)


# ===========================================================================
# create_api_key
# ===========================================================================


@pytest.mark.asyncio
async def test_create_api_key_opens_form_card_without_confirmation():
    """The capability is non-mutating — it returns an `api_key_create_form`
    card pre-filled with the LLM's extracted args. The Mint button on the
    form is the explicit confirmation; the form POSTs to
    /api/v1/workspace/api-keys to actually create the key.

    Matches the pattern established by add_byok_credential: no pre-step
    confirmation chip, no opaque "requires confirmation" UI. The form is
    the confirmation surface."""
    db = _FakeDB()
    invocation, result = await cg.execute_capability(
        db=db,
        request=SimpleNamespace(),
        current_user={"id": TEST_USER_ID, "email": "test@example.com"},
        key="stimulir_console.create_api_key",
        scope={"businessProfileId": TEST_BP_ID},
        args={"name": "ci-key", "env": "prod", "ip_allowlist": []},
        authorized_scope=_scope_for_test(),
        confirmed=False,
    )

    # No confirmation pre-step — straight to completed + form card.
    assert invocation.status == "completed"
    assert result["success"] is True
    cards = result.get("cards") or []
    assert not any(c.get("type") == "pending_confirmation" for c in cards), cards
    assert not any(c.get("type") == "api_key_created" for c in cards), (
        "Capability call must NOT mint — only the form submit should."
    )
    form = next((c for c in cards if c.get("type") == "api_key_create_form"), None)
    assert form is not None
    payload = form.get("payload") or {}
    assert payload["name"] == "ci-key"
    assert payload["env"] == "prod"
    assert payload["endpoint"] == "/api/v1/workspace/api-keys"


@pytest.mark.asyncio
async def test_create_api_key_form_prefilled_with_credit_limit_and_expiry():
    """The LLM passes whatever it could extract; the form pre-fill carries
    every field through so the user sees and can adjust them."""
    db = _FakeDB()
    invocation, result = await cg.execute_capability(
        db=db,
        request=SimpleNamespace(),
        current_user={"id": TEST_USER_ID, "email": "test@example.com"},
        key="stimulir_console.create_api_key",
        scope={"businessProfileId": TEST_BP_ID},
        args={
            "name": "chatbot-team",
            "env": "prod",
            "credit_limit_pence": 5000,
            "credit_limit_reset_period": "monthly",
            "expires_in_days": 90,
        },
        authorized_scope=_scope_for_test(),
        confirmed=False,
    )

    assert invocation.status == "completed"
    form = next(c for c in result["cards"] if c.get("type") == "api_key_create_form")
    payload = form["payload"]
    assert payload["name"] == "chatbot-team"
    assert payload["credit_limit_pence"] == 5000
    assert payload["credit_limit_reset_period"] == "monthly"
    assert payload["expires_in_days"] == 90


@pytest.mark.asyncio
async def test_create_api_key_form_defaults_when_args_omitted():
    """User says 'Mint me an API key' without specifying anything; the
    form opens with sensible defaults (name='production-default', env='prod',
    no credit limit, no expiration)."""
    db = _FakeDB()
    invocation, result = await cg.execute_capability(
        db=db,
        request=SimpleNamespace(),
        current_user={"id": TEST_USER_ID, "email": "test@example.com"},
        key="stimulir_console.create_api_key",
        scope={"businessProfileId": TEST_BP_ID},
        args={},
        authorized_scope=_scope_for_test(),
        confirmed=False,
    )

    assert invocation.status == "completed"
    form = next(c for c in result["cards"] if c.get("type") == "api_key_create_form")
    payload = form["payload"]
    assert payload["name"] == "production-default"
    assert payload["env"] == "prod"
    assert payload["credit_limit_pence"] is None
    assert payload["credit_limit_reset_period"] is None
    assert payload["expires_in_days"] is None


@pytest.mark.asyncio
async def test_create_api_key_form_drops_invalid_optional_fields():
    """Defence-in-depth: garbage in optional fields is silently dropped
    (form leaves them blank for the user to fill). Strict validation
    lives at the REST endpoint when the form actually POSTs."""
    db = _FakeDB()
    invocation, result = await cg.execute_capability(
        db=db,
        request=SimpleNamespace(),
        current_user={"id": TEST_USER_ID, "email": "test@example.com"},
        key="stimulir_console.create_api_key",
        scope={"businessProfileId": TEST_BP_ID},
        args={
            "name": "x",
            "env": "garbage",  # → defaults to prod
            "credit_limit_pence": "not-a-number",
            "credit_limit_reset_period": "yearly",  # not in enum
            "expires_in_days": 9999,  # out of range
        },
        authorized_scope=_scope_for_test(),
        confirmed=False,
    )
    form = next(c for c in result["cards"] if c.get("type") == "api_key_create_form")
    payload = form["payload"]
    assert payload["env"] == "prod"
    assert payload["credit_limit_pence"] is None
    assert payload["credit_limit_reset_period"] is None
    assert payload["expires_in_days"] is None


# ===========================================================================
# revoke_api_key
# ===========================================================================


@pytest.mark.asyncio
async def test_revoke_api_key_pending_confirmation_envelope(monkeypatch):
    _patch_invocation_creator(monkeypatch)
    _patch_agent_action(monkeypatch)

    db = _FakeDB()
    invocation, result = await cg.execute_capability(
        db=db,
        request=SimpleNamespace(),
        current_user={"id": TEST_USER_ID},
        key="stimulir_console.revoke_api_key",
        scope={"businessProfileId": TEST_BP_ID},
        args={"api_key_id": str(uuid4())},
        authorized_scope=_scope_for_test(),
        confirmed=False,
    )

    assert invocation.status == "pending_confirmation"
    assert result["success"] is False
    assert "requiresConfirmation" in result


@pytest.mark.asyncio
async def test_revoke_api_key_confirmed_emits_api_keys_table_refresh(monkeypatch):
    _patch_invocation_creator(monkeypatch)

    api_key_id = uuid4()
    revoked_at = datetime.now(timezone.utc)

    async def _fake_revoke(*, request, api_key_id, x_business_profile_id, db, current_user):
        return SimpleNamespace(
            model_dump=lambda mode="json": {
                "success": True,
                "id": str(api_key_id),
                "revoked_at": revoked_at.isoformat(),
            }
        )

    async def _fake_list(*, request, include_revoked, x_business_profile_id, db, current_user):
        return SimpleNamespace(
            model_dump=lambda mode="json": {
                "api_keys": [
                    {
                        "id": str(api_key_id),
                        "name": "ci-key",
                        "env": "prod",
                        "prefix": "hyb_abcdef",
                        "ip_allowlist": [],
                        "status": "revoked",
                        "created_at": revoked_at.isoformat(),
                        "last_used_at": None,
                        "revoked_at": revoked_at.isoformat(),
                    }
                ]
            }
        )

    monkeypatch.setattr(workspace_api_keys_api, "revoke_api_key", _fake_revoke)
    monkeypatch.setattr(workspace_api_keys_api, "list_api_keys", _fake_list)

    db = _FakeDB()
    invocation, result = await cg.execute_capability(
        db=db,
        request=SimpleNamespace(),
        current_user={"id": TEST_USER_ID},
        key="stimulir_console.revoke_api_key",
        scope={"businessProfileId": TEST_BP_ID},
        args={"api_key_id": str(api_key_id)},
        authorized_scope=_scope_for_test(),
        confirmed=True,
    )

    assert invocation.status == "completed"
    assert result["success"] is True
    assert result["data"]["id"] == str(api_key_id)
    cards = result.get("cards") or []
    refresh_card = next((c for c in cards if c.get("type") == "api_keys_table"), None)
    assert refresh_card is not None, f"Expected api_keys_table refresh card, got {cards}"
    rows = refresh_card.get("payload", {}).get("rows") or []
    assert len(rows) == 1
    assert rows[0]["status"] == "revoked"


# ===========================================================================
# add_byok_credential
# ===========================================================================


@pytest.mark.asyncio
async def test_add_byok_credential_opens_form_card_without_confirmation_step():
    """The capability is non-mutating — calling it just renders a
    masked form card. There's no pending_confirmation pre-step because
    the form's Submit button IS the explicit confirmation gesture and
    no state changes until the form POSTs to /workspace/byok.

    Compare to e.g. ``revoke_api_key`` which DOES require confirmation
    because the capability itself mutates DB state on execution."""
    db = _FakeDB()
    invocation, result = await cg.execute_capability(
        db=db,
        request=SimpleNamespace(),
        current_user={"id": TEST_USER_ID},
        key="stimulir_console.add_byok_credential",
        scope={"businessProfileId": TEST_BP_ID},
        args={
            "provider": "openai",
            "label": "team",
        },
        authorized_scope=_scope_for_test(),
        confirmed=False,
    )

    # Bypasses the confirmation step → goes straight to completion + form card.
    assert invocation.status == "completed"
    cards = result.get("cards") or []
    # No pending_confirmation card.
    assert not any(c.get("type") == "pending_confirmation" for c in cards), cards
    # The form card is there.
    form = next((c for c in cards if c.get("type") == "byok_add_form"), None)
    assert form is not None
    assert form["payload"]["provider"] == "openai"
    assert form["payload"]["default_label"] == "team"


@pytest.mark.asyncio
async def test_add_byok_credential_confirmed_emits_byok_add_form_card():
    """Confirmed call returns a `byok_add_form` card — NOT a stored
    credential. The card is rendered client-side and collects the
    secret via a masked input that POSTs directly to /workspace/byok.
    The capability does NOT touch the DB.
    """

    db = _FakeDB()
    invocation, result = await cg.execute_capability(
        db=db,
        request=SimpleNamespace(),
        current_user={"id": TEST_USER_ID},
        key="stimulir_console.add_byok_credential",
        scope={"businessProfileId": TEST_BP_ID},
        args={
            "provider": "openai",
            "label": "team",
        },
        authorized_scope=_scope_for_test(),
        confirmed=True,
    )

    assert invocation.status == "completed"
    assert result["success"] is True
    assert result["data"]["form_opened"] is True
    assert result["data"]["provider"] == "openai"
    assert result["data"]["default_label"] == "team"

    cards = result.get("cards") or []
    form_card = next((c for c in cards if c.get("type") == "byok_add_form"), None)
    assert form_card is not None
    payload = form_card.get("payload") or {}
    assert payload["provider"] == "openai"
    assert payload["default_label"] == "team"
    assert payload["endpoint"] == "/api/v1/workspace/byok"
    # No credential is created — no byok_grid in this card list.
    assert not any(c.get("type") == "byok_grid" for c in cards)


@pytest.mark.asyncio
async def test_add_byok_credential_rejects_secret_in_args():
    """Defence-in-depth: the handler must REFUSE any attempt to pass a
    secret through the capability gateway. The schema excludes the
    field, but a buggy or malicious caller could still try to include
    it. The gateway wraps `CapabilityExecutionError` in `HTTPException(400)`;
    the test catches that and asserts on the detail. No card is
    rendered and no DB write happens (the handler raises before any of
    those side effects)."""
    from fastapi import HTTPException

    db = _FakeDB()
    for leaked_field in ("secret", "api_key", "token", "credential", "key"):
        with pytest.raises(HTTPException) as exc_info:
            await cg.execute_capability(
                db=db,
                request=SimpleNamespace(),
                current_user={"id": TEST_USER_ID},
                key="stimulir_console.add_byok_credential",
                scope={"businessProfileId": TEST_BP_ID},
                args={"provider": "openai", "label": "team", leaked_field: "sk-leaked-value"},
                authorized_scope=_scope_for_test(),
                confirmed=True,
            )
        assert exc_info.value.status_code == 400
        # The message must reference the form card so the LLM learns the
        # right pattern from the error itself.
        assert "form card" in str(exc_info.value.detail).lower()
        # The exception's detail must not echo the leaked value.
        assert "sk-leaked-value" not in str(exc_info.value.detail)


@pytest.mark.asyncio
async def test_add_byok_credential_default_label_when_omitted():
    """When the LLM emits only `provider`, the form card uses a sensible
    default label so the user can submit immediately if they're happy
    with "default"."""
    db = _FakeDB()
    invocation, result = await cg.execute_capability(
        db=db,
        request=SimpleNamespace(),
        current_user={"id": TEST_USER_ID},
        key="stimulir_console.add_byok_credential",
        scope={"businessProfileId": TEST_BP_ID},
        args={"provider": "anthropic"},
        authorized_scope=_scope_for_test(),
        confirmed=True,
    )

    assert invocation.status == "completed"
    assert result["data"]["default_label"] == "default"
    form_card = next(c for c in result["cards"] if c.get("type") == "byok_add_form")
    assert form_card["payload"]["default_label"] == "default"
    assert form_card["payload"]["provider"] == "anthropic"


# ===========================================================================
# list_byok_credentials
# ===========================================================================


@pytest.mark.asyncio
async def test_list_byok_credentials_emits_byok_grid_without_confirmation(monkeypatch):
    _patch_invocation_creator(monkeypatch)

    credential_id = uuid4()
    created_at = datetime.now(timezone.utc)

    async def _fake_list(*, request, x_business_profile_id, db, current_user):
        return SimpleNamespace(
            model_dump=lambda mode="json": {
                "credentials": [
                    {
                        "id": str(credential_id),
                        "provider": "google_gemini",
                        "label": "gemini-prod",
                        "status": "active",
                        "last_verified_at": None,
                        "last_error": None,
                        "created_at": created_at.isoformat(),
                    }
                ],
                "by_provider": [
                    {
                        "provider": "google_gemini",
                        "credential": {
                            "id": str(credential_id),
                            "provider": "google_gemini",
                            "label": "gemini-prod",
                            "status": "active",
                            "last_verified_at": None,
                            "last_error": None,
                            "created_at": created_at.isoformat(),
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr(workspace_byok_api, "list_byok_credentials", _fake_list)

    db = _FakeDB()
    invocation, result = await cg.execute_capability(
        db=db,
        request=SimpleNamespace(),
        current_user={"id": TEST_USER_ID},
        key="stimulir_console.list_byok_credentials",
        scope={"businessProfileId": TEST_BP_ID},
        args={},
        authorized_scope=_scope_for_test(),
        confirmed=False,
    )

    # Read-only — no confirmation, runs straight through.
    assert invocation.status == "completed"
    assert result["success"] is True
    cards = result.get("cards") or []
    byok_card = next((c for c in cards if c.get("type") == "byok_grid"), None)
    assert byok_card is not None
    providers = (byok_card.get("payload") or {}).get("providers") or []
    # Renderer alias: google_gemini → gemini
    assert providers and providers[0]["provider"] == "gemini"


# ===========================================================================
# disable_byok_credential
# ===========================================================================


@pytest.mark.asyncio
async def test_disable_byok_credential_pending_confirmation_envelope(monkeypatch):
    _patch_invocation_creator(monkeypatch)
    _patch_agent_action(monkeypatch)

    db = _FakeDB()
    invocation, result = await cg.execute_capability(
        db=db,
        request=SimpleNamespace(),
        current_user={"id": TEST_USER_ID},
        key="stimulir_console.disable_byok_credential",
        scope={"businessProfileId": TEST_BP_ID},
        args={"credential_id": str(uuid4())},
        authorized_scope=_scope_for_test(),
        confirmed=False,
    )

    assert invocation.status == "pending_confirmation"
    assert result["success"] is False


@pytest.mark.asyncio
async def test_disable_byok_credential_confirmed_sets_status_and_refreshes_card(monkeypatch):
    _patch_invocation_creator(monkeypatch)

    credential_id = uuid4()
    disabled_row = SimpleNamespace(
        id=credential_id,
        provider="mistral",
        label="mistral-prod",
        status="active",
        disabled_at=None,
        updated_at=datetime.now(timezone.utc),
        last_verified_at=None,
        last_error=None,
    )

    async def _fake_list(*, request, x_business_profile_id, db, current_user):
        return SimpleNamespace(
            model_dump=lambda mode="json": {
                "credentials": [
                    {
                        "id": str(credential_id),
                        "provider": "mistral",
                        "label": "mistral-prod",
                        "status": "disabled",
                        "last_verified_at": None,
                        "last_error": None,
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    }
                ],
                "by_provider": [
                    {
                        "provider": "mistral",
                        "credential": {
                            "id": str(credential_id),
                            "provider": "mistral",
                            "label": "mistral-prod",
                            "status": "disabled",
                            "last_verified_at": None,
                            "last_error": None,
                            "created_at": datetime.now(timezone.utc).isoformat(),
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr(workspace_byok_api, "list_byok_credentials", _fake_list)

    db = _FakeDB()
    # First execute: select the row by (id, business_profile_id).
    db._execute_side_effects = [_ScalarResult(disabled_row)]

    invocation, result = await cg.execute_capability(
        db=db,
        request=SimpleNamespace(),
        current_user={"id": TEST_USER_ID},
        key="stimulir_console.disable_byok_credential",
        scope={"businessProfileId": TEST_BP_ID},
        args={"credential_id": str(credential_id)},
        authorized_scope=_scope_for_test(),
        confirmed=True,
    )

    assert invocation.status == "completed"
    assert result["success"] is True
    assert result["data"]["id"] == str(credential_id)
    assert result["data"]["status"] == "disabled"
    assert result["data"]["disabled_at"] is not None
    # Row mutation actually applied.
    assert disabled_row.status == "disabled"
    assert disabled_row.disabled_at is not None
    cards = result.get("cards") or []
    byok_card = next((c for c in cards if c.get("type") == "byok_grid"), None)
    assert byok_card is not None
    providers = (byok_card.get("payload") or {}).get("providers") or []
    assert providers and providers[0]["status"] == "disabled"


# ===========================================================================
# Registry / dispatch contract
# ===========================================================================


def test_all_five_capabilities_are_registered():
    keys = (
        "stimulir_console.create_api_key",
        "stimulir_console.revoke_api_key",
        "stimulir_console.add_byok_credential",
        "stimulir_console.list_byok_credentials",
        "stimulir_console.disable_byok_credential",
    )
    for key in keys:
        assert key in cg.CAPABILITY_REGISTRY, f"{key} missing from CAPABILITY_REGISTRY"
        assert key in cg.CAPABILITY_HANDLERS, f"{key} missing from CAPABILITY_HANDLERS"


def test_mutating_capabilities_require_confirmation():
    """Capabilities that mutate DB state on execution require an
    explicit confirmation chip. ``add_byok_credential`` and
    ``create_api_key`` are both excluded because their capability calls
    are non-mutating — they only open form cards; the actual write
    happens at the REST endpoint when the form submits, and the form's
    Submit button is the user's explicit confirmation gesture."""
    mutating = (
        "stimulir_console.revoke_api_key",
        "stimulir_console.disable_byok_credential",
    )
    for key in mutating:
        definition = cg.CAPABILITY_REGISTRY[key]
        assert definition.requires_confirmation is True, f"{key} should require confirmation"
        assert definition.mutates is True, f"{key} should be marked mutates=True"

    # Form-opening capabilities — non-mutating + no-confirmation. The form
    # card is the confirmation surface; the REST endpoint the form posts
    # to does its own audit chain.
    for form_open_key in ("stimulir_console.create_api_key", "stimulir_console.add_byok_credential"):
        form_def = cg.CAPABILITY_REGISTRY[form_open_key]
        assert form_def.requires_confirmation is False, f"{form_open_key} should not require confirmation"
        assert form_def.mutates is False, f"{form_open_key} should be marked mutates=False"
        assert form_def.audit_level == "high", f"{form_open_key} form-open should still be high-audit"

    list_def = cg.CAPABILITY_REGISTRY["stimulir_console.list_byok_credentials"]
    assert list_def.requires_confirmation is False
    assert list_def.mutates is False
