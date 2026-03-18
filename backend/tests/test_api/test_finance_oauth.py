from datetime import datetime, UTC
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.business_scope import BusinessScope
from app.api.v1 import finance_oauth
from app.core.database import get_db
from app.models.finance_oauth import FinanceOAuthConnection, FinanceOAuthState
from app.models.task import BusinessProfile
from app.services.integration_crypto import EncryptedSecret


def _build_app(fake_db: AsyncMock, current_user: dict) -> FastAPI:
    app = FastAPI()
    app.include_router(finance_oauth.router, prefix="/api/v1/finance-oauth")

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return current_user

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


class _Scalars:
    def __init__(self, items):
        self._items = list(items)

    def all(self):
        return list(self._items)


class _ExecuteResult:
    def __init__(self, items):
        self._items = list(items)

    def scalars(self):
        return _Scalars(self._items)


def test_finance_oauth_rejects_conflicting_tenant_scope():
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()
    app = _build_app(
        fake_db,
        {
            "id": str(uuid4()),
            "email": "owner@example.com",
            "is_superadmin": False,
        },
    )
    path_business_id = uuid4()
    header_business_id = uuid4()

    with TestClient(app) as client:
        response = client.get(
            f"/api/v1/finance-oauth/{path_business_id}/connections",
            headers={"X-Business-Profile-Id": str(header_business_id)},
        )

    assert response.status_code == 409
    assert "Conflicting tenant scope" in response.json()["detail"]


def test_finance_oauth_lists_business_connections():
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()
    app = _build_app(
        fake_db,
        {
            "id": str(uuid4()),
            "email": "owner@example.com",
            "is_superadmin": False,
        },
    )
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    now = datetime(2026, 3, 9, 21, 0, tzinfo=UTC)
    connection = FinanceOAuthConnection(
        id=uuid4(),
        business_profile_id=business_profile_id,
        provider="stripe",
        status="active",
        enabled=True,
        scopes=["read_write"],
        owner_user_id=owner_user_id,
        external_account_id="acct_123",
        external_account_name="Acme Corporation",
        is_livemode=False,
        token_data_encrypted="encrypted-blob",
        secret_name=None,
        secret_arn=None,
        access_token_expires_at=now,
        refresh_token_expires_at=None,
        last_validated_at=now,
        last_error=None,
        metadata_json={"publishable_key": "pk_test_123"},
        connected_at=now,
        disconnected_at=None,
        created_at=now,
        updated_at=now,
    )
    fake_db.execute.return_value = _ExecuteResult([connection])

    with (
        patch.object(
            finance_oauth,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        TestClient(app) as client,
    ):
        response = client.get(f"/api/v1/finance-oauth/{business_profile_id}/connections")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["provider"] == "stripe"
    assert body[0]["external_account_id"] == "acct_123"
    assert body[0]["owner_user_id"] == str(owner_user_id)
    assert body[0]["metadata"] == {"publishable_key": "pk_test_123"}


def test_finance_oauth_start_attio_returns_authorize_url():
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.commit = AsyncMock()
    app = _build_app(
        fake_db,
        {
            "id": str(uuid4()),
            "email": "owner@example.com",
            "is_superadmin": False,
        },
    )
    business_profile_id = uuid4()

    with (
        patch.object(
            finance_oauth,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(finance_oauth, "check_business_owner_access", new=AsyncMock()),
        patch.object(finance_oauth.settings, "ATTIO_OAUTH_CLIENT_ID", "attio-client", create=True),
        patch.object(finance_oauth.settings, "ATTIO_OAUTH_CLIENT_SECRET", "attio-secret", create=True),
        patch.object(finance_oauth.settings, "BACKEND_PUBLIC_ORIGIN", "http://localhost:8000", create=True),
        TestClient(app) as client,
    ):
        response = client.post(
            f"/api/v1/finance-oauth/{business_profile_id}/attio/start",
            json={"redirect_uri": "stimulir://integrations/callback"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["state"]
    assert "https://app.attio.com/authorize?" in body["auth_url"]
    assert "client_id=attio-client" in body["auth_url"]
    assert "response_type=code" in body["auth_url"]
    fake_db.add.assert_called_once()
    added_state = fake_db.add.call_args.args[0]
    assert isinstance(added_state, FinanceOAuthState)
    assert added_state.provider == "attio"
    assert added_state.business_profile_id == business_profile_id
    assert added_state.redirect_uri == "stimulir://integrations/callback"


def test_finance_oauth_start_stripe_returns_authorize_url():
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.commit = AsyncMock()
    app = _build_app(
        fake_db,
        {
            "id": str(uuid4()),
            "email": "owner@example.com",
            "is_superadmin": False,
        },
    )
    business_profile_id = uuid4()

    with (
        patch.object(
            finance_oauth,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(finance_oauth, "check_business_owner_access", new=AsyncMock()),
        patch.object(finance_oauth.settings, "STRIPE_CONNECT_CLIENT_ID", "ca_test_123", create=True),
        patch.object(finance_oauth.settings, "STRIPE_CONNECT_CLIENT_SECRET", "sk_test_123", create=True),
        patch.object(finance_oauth.settings, "STRIPE_CONNECT_SCOPES", "read_write", create=True),
        patch.object(finance_oauth.settings, "BACKEND_PUBLIC_ORIGIN", "http://localhost:8000", create=True),
        TestClient(app) as client,
    ):
        response = client.post(f"/api/v1/finance-oauth/{business_profile_id}/stripe/start")

    assert response.status_code == 200
    body = response.json()
    assert body["state"]
    assert "https://connect.stripe.com/oauth/authorize?" in body["auth_url"]
    assert "client_id=ca_test_123" in body["auth_url"]
    assert "response_type=code" in body["auth_url"]
    assert "scope=read_write" in body["auth_url"]
    fake_db.add.assert_called_once()
    added_state = fake_db.add.call_args.args[0]
    assert isinstance(added_state, FinanceOAuthState)
    assert added_state.provider == "stripe"
    assert added_state.business_profile_id == business_profile_id


def test_finance_oauth_callback_attio_persists_connection_and_redirects():
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.commit = AsyncMock()
    app = _build_app(
        fake_db,
        {
            "id": str(uuid4()),
            "email": "owner@example.com",
            "is_superadmin": False,
        },
    )
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    oauth_state = FinanceOAuthState(
        state="test-state",
        provider="attio",
        business_profile_id=business_profile_id,
        created_by=owner_user_id,
        redirect_uri="stimulir://integrations/callback?source=finance_oauth",
    )

    with (
        patch.object(finance_oauth, "_consume_state", new=AsyncMock(return_value=oauth_state)),
        patch.object(
            finance_oauth,
            "exchange_code_for_tokens",
            new=AsyncMock(return_value={"access_token": "attio-token", "token_type": "Bearer"}),
        ),
        patch.object(
            finance_oauth,
            "introspect_access_token",
            new=AsyncMock(
                return_value={
                    "scope": "record_permission:read record_permission:write",
                    "exp": 1773072000,
                    "workspace": {"id": "ws_123", "slug": "acme-workspace"},
                    "resource_owner": {"id": "usr_123"},
                    "authorized_by_workspace_member": {"email_address": "owner@acme.com"},
                }
            ),
        ),
        patch.object(finance_oauth, "_get_reusable_connection", new=AsyncMock(return_value=None)),
        patch.object(
            finance_oauth,
            "encrypt_secret",
            return_value=EncryptedSecret(value="encrypted-attio-blob"),
        ) as encrypt_mock,
        patch.object(finance_oauth.settings, "BACKEND_PUBLIC_ORIGIN", "http://localhost:8000", create=True),
        patch.object(finance_oauth.settings, "CONSOLE_PUBLIC_ORIGIN", "http://localhost:5174", create=True),
        TestClient(app) as client,
    ):
        response = client.get("/api/v1/finance-oauth/callback/attio?code=oauth-code&state=test-state", follow_redirects=False)

    assert response.status_code in {302, 307}
    location = response.headers["location"]
    assert location.startswith("stimulir://integrations/callback?")
    assert "provider=attio" in location
    assert "source=finance_oauth" in location
    assert "status=success" in location
    assert f"business_profile_id={business_profile_id}" in location
    encrypt_mock.assert_called_once()
    fake_db.add.assert_called_once()
    added_connection = fake_db.add.call_args.args[0]
    assert isinstance(added_connection, FinanceOAuthConnection)
    assert added_connection.provider == "attio"
    assert added_connection.external_workspace_id == "ws_123"
    assert added_connection.external_workspace_name == "acme-workspace"
    assert added_connection.external_account_name == "owner@acme.com"
    assert added_connection.owner_user_id == owner_user_id
    assert added_connection.token_data_encrypted == "encrypted-attio-blob"
    assert added_connection.secret_name is None
    assert added_connection.secret_arn is None


def test_finance_oauth_callback_stripe_persists_connection_and_redirects():
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.commit = AsyncMock()
    app = _build_app(
        fake_db,
        {
            "id": str(uuid4()),
            "email": "owner@example.com",
            "is_superadmin": False,
        },
    )
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    oauth_state = FinanceOAuthState(
        state="test-state",
        provider="stripe",
        business_profile_id=business_profile_id,
        created_by=owner_user_id,
        redirect_uri="stimulir://integrations/callback",
    )

    with (
        patch.object(finance_oauth, "_consume_state", new=AsyncMock(return_value=oauth_state)),
        patch.object(
            finance_oauth,
            "exchange_stripe_code_for_tokens",
            new=AsyncMock(
                return_value={
                    "access_token": "stripe-access-token",
                    "refresh_token": "stripe-refresh-token",
                    "token_type": "bearer",
                    "scope": "read_write",
                    "livemode": False,
                    "stripe_user_id": "acct_123",
                    "stripe_publishable_key": "pk_test_123",
                }
            ),
        ),
        patch.object(
            finance_oauth,
            "retrieve_connected_account",
            new=AsyncMock(
                return_value={
                    "id": "acct_123",
                    "email": "billing@acme.com",
                    "business_profile": {"name": "Acme Corp"},
                    "settings": {"dashboard": {"display_name": "Acme Dashboard"}},
                }
            ),
        ),
        patch.object(finance_oauth, "_get_reusable_connection", new=AsyncMock(return_value=None)),
        patch.object(
            finance_oauth,
            "encrypt_secret",
            return_value=EncryptedSecret(value="encrypted-stripe-blob"),
        ) as encrypt_mock,
        patch.object(finance_oauth.settings, "CONSOLE_PUBLIC_ORIGIN", "http://localhost:5174", create=True),
        TestClient(app) as client,
    ):
        response = client.get("/api/v1/finance-oauth/callback/stripe?code=oauth-code&state=test-state", follow_redirects=False)

    assert response.status_code in {302, 307}
    location = response.headers["location"]
    assert location.startswith("stimulir://integrations/callback?")
    assert "provider=stripe" in location
    assert "source=finance_oauth" in location
    assert "status=success" in location
    assert f"business_profile_id={business_profile_id}" in location
    encrypt_mock.assert_called_once()
    fake_db.add.assert_called_once()
    added_connection = fake_db.add.call_args.args[0]
    assert isinstance(added_connection, FinanceOAuthConnection)
    assert added_connection.provider == "stripe"
    assert added_connection.external_account_id == "acct_123"
    assert added_connection.external_account_name == "Acme Corp"
    assert added_connection.owner_user_id == owner_user_id
    assert added_connection.is_livemode is False
    assert added_connection.metadata_json["stripe_publishable_key"] == "pk_test_123"
    assert added_connection.token_data_encrypted == "encrypted-stripe-blob"
    assert added_connection.secret_name is None
    assert added_connection.secret_arn is None


def test_finance_oauth_callback_attio_reuses_disconnected_connection():
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.commit = AsyncMock()
    app = _build_app(
        fake_db,
        {
            "id": str(uuid4()),
            "email": "owner@example.com",
            "is_superadmin": False,
        },
    )
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    existing_connection = FinanceOAuthConnection(
        id=uuid4(),
        business_profile_id=business_profile_id,
        provider="attio",
        status="disconnected",
        enabled=False,
        scopes=["record_permission:read"],
        owner_user_id=owner_user_id,
        external_workspace_id="ws_old",
        external_workspace_name="old-workspace",
        token_data_encrypted=None,
        secret_name=None,
        secret_arn=None,
        metadata_json={},
        connected_at=datetime(2026, 3, 8, 21, 0, tzinfo=UTC),
        disconnected_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
        created_at=datetime(2026, 3, 8, 21, 0, tzinfo=UTC),
        updated_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
    )
    oauth_state = FinanceOAuthState(
        state="test-state",
        provider="attio",
        business_profile_id=business_profile_id,
        created_by=owner_user_id,
        redirect_uri="stimulir://integrations/callback",
    )

    with (
        patch.object(finance_oauth, "_consume_state", new=AsyncMock(return_value=oauth_state)),
        patch.object(
            finance_oauth,
            "exchange_code_for_tokens",
            new=AsyncMock(return_value={"access_token": "attio-token", "token_type": "Bearer"}),
        ),
        patch.object(
            finance_oauth,
            "introspect_access_token",
            new=AsyncMock(
                return_value={
                    "scope": "record_permission:read record_permission:write",
                    "exp": 1773072000,
                    "workspace": {"id": "ws_123", "slug": "acme-workspace"},
                    "resource_owner": {"id": "usr_123"},
                    "authorized_by_workspace_member": {"email_address": "owner@acme.com"},
                }
            ),
        ),
        patch.object(
            finance_oauth,
            "_get_reusable_connection",
            new=AsyncMock(return_value=existing_connection),
        ),
        patch.object(
            finance_oauth,
            "encrypt_secret",
            return_value=EncryptedSecret(value="encrypted-attio-blob-v2"),
        ) as encrypt_mock,
        TestClient(app) as client,
    ):
        response = client.get("/api/v1/finance-oauth/callback/attio?code=oauth-code&state=test-state", follow_redirects=False)

    assert response.status_code in {302, 307}
    encrypt_mock.assert_called_once()
    fake_db.add.assert_not_called()
    assert existing_connection.status == "active"
    assert existing_connection.enabled is True
    assert existing_connection.external_workspace_id == "ws_123"
    assert existing_connection.external_workspace_name == "acme-workspace"
    assert existing_connection.owner_user_id == owner_user_id
    assert existing_connection.disconnected_at is None
    assert existing_connection.token_data_encrypted == "encrypted-attio-blob-v2"
    assert existing_connection.secret_name is None
    assert existing_connection.secret_arn is None


def test_finance_oauth_callback_stripe_reuses_disconnected_connection():
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.commit = AsyncMock()
    app = _build_app(
        fake_db,
        {
            "id": str(uuid4()),
            "email": "owner@example.com",
            "is_superadmin": False,
        },
    )
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    existing_connection = FinanceOAuthConnection(
        id=uuid4(),
        business_profile_id=business_profile_id,
        provider="stripe",
        status="disconnected",
        enabled=False,
        scopes=["read_write"],
        owner_user_id=owner_user_id,
        external_account_id="acct_old",
        external_account_name="Old Account",
        token_data_encrypted=None,
        secret_name=None,
        secret_arn=None,
        metadata_json={},
        connected_at=datetime(2026, 3, 8, 21, 0, tzinfo=UTC),
        disconnected_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
        created_at=datetime(2026, 3, 8, 21, 0, tzinfo=UTC),
        updated_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
    )
    oauth_state = FinanceOAuthState(
        state="test-state",
        provider="stripe",
        business_profile_id=business_profile_id,
        created_by=owner_user_id,
        redirect_uri="stimulir://integrations/callback",
    )

    with (
        patch.object(finance_oauth, "_consume_state", new=AsyncMock(return_value=oauth_state)),
        patch.object(
            finance_oauth,
            "exchange_stripe_code_for_tokens",
            new=AsyncMock(
                return_value={
                    "access_token": "stripe-access-token",
                    "refresh_token": "stripe-refresh-token",
                    "token_type": "bearer",
                    "scope": "read_write",
                    "livemode": False,
                    "stripe_user_id": "acct_123",
                    "stripe_publishable_key": "pk_test_123",
                }
            ),
        ),
        patch.object(
            finance_oauth,
            "retrieve_connected_account",
            new=AsyncMock(
                return_value={
                    "id": "acct_123",
                    "email": "billing@acme.com",
                    "business_profile": {"name": "Acme Corp"},
                }
            ),
        ),
        patch.object(
            finance_oauth,
            "_get_reusable_connection",
            new=AsyncMock(return_value=existing_connection),
        ),
        patch.object(
            finance_oauth,
            "encrypt_secret",
            return_value=EncryptedSecret(value="encrypted-stripe-blob-v2"),
        ) as encrypt_mock,
        TestClient(app) as client,
    ):
        response = client.get("/api/v1/finance-oauth/callback/stripe?code=oauth-code&state=test-state", follow_redirects=False)

    assert response.status_code in {302, 307}
    encrypt_mock.assert_called_once()
    fake_db.add.assert_not_called()
    assert existing_connection.status == "active"
    assert existing_connection.enabled is True
    assert existing_connection.external_account_id == "acct_123"
    assert existing_connection.external_account_name == "Acme Corp"
    assert existing_connection.owner_user_id == owner_user_id
    assert existing_connection.disconnected_at is None
    assert existing_connection.token_data_encrypted == "encrypted-stripe-blob-v2"
    assert existing_connection.secret_name is None
    assert existing_connection.secret_arn is None


def test_finance_oauth_disconnect_attio_marks_row_disconnected():
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()
    app = _build_app(
        fake_db,
        {
            "id": str(uuid4()),
            "email": "owner@example.com",
            "is_superadmin": False,
        },
    )
    business_profile_id = uuid4()
    connection = FinanceOAuthConnection(
        id=uuid4(),
        business_profile_id=business_profile_id,
        provider="attio",
        status="active",
        enabled=True,
        scopes=["record_permission:read"],
        owner_user_id=uuid4(),
        external_workspace_id="ws_123",
        external_workspace_name="acme-workspace",
        token_data_encrypted="encrypted-attio-blob",
        secret_name=None,
        secret_arn=None,
        metadata_json={},
        connected_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
        created_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
        updated_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
    )

    with (
        patch.object(
            finance_oauth,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(finance_oauth, "check_business_owner_access", new=AsyncMock()),
        patch.object(finance_oauth, "_get_active_connection", new=AsyncMock(return_value=connection)),
        patch.object(
            finance_oauth,
            "get_connection_token_payload",
            return_value={"access_token": "attio-token"},
        ),
        patch.object(finance_oauth, "revoke_access_token", new=AsyncMock()),
        TestClient(app) as client,
    ):
        response = client.delete(f"/api/v1/finance-oauth/{business_profile_id}/connections/attio")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "disconnected"
    assert body["enabled"] is False
    assert connection.token_data_encrypted is None


def test_finance_oauth_disconnect_attio_with_legacy_secret():
    """Disconnect for a connection that still uses AWS Secrets Manager (backward compat)."""
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()
    app = _build_app(
        fake_db,
        {
            "id": str(uuid4()),
            "email": "owner@example.com",
            "is_superadmin": False,
        },
    )
    business_profile_id = uuid4()
    connection = FinanceOAuthConnection(
        id=uuid4(),
        business_profile_id=business_profile_id,
        provider="attio",
        status="active",
        enabled=True,
        scopes=["record_permission:read"],
        owner_user_id=uuid4(),
        external_workspace_id="ws_123",
        external_workspace_name="acme-workspace",
        token_data_encrypted=None,
        secret_name="stimulir-dev/business-integrations/attio/acme",
        secret_arn="arn:aws:secretsmanager:eu-west-2:123456789012:secret:attio",
        metadata_json={},
        connected_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
        created_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
        updated_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
    )

    with (
        patch.object(
            finance_oauth,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(finance_oauth, "check_business_owner_access", new=AsyncMock()),
        patch.object(finance_oauth, "_get_active_connection", new=AsyncMock(return_value=connection)),
        patch.object(
            finance_oauth,
            "get_connection_token_payload",
            return_value={"access_token": "attio-token"},
        ),
        patch.object(finance_oauth, "revoke_access_token", new=AsyncMock()),
        patch.object(finance_oauth, "delete_secret") as delete_secret_mock,
        TestClient(app) as client,
    ):
        response = client.delete(f"/api/v1/finance-oauth/{business_profile_id}/connections/attio")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "disconnected"
    assert body["enabled"] is False
    delete_secret_mock.assert_called_once_with(
        secret_name="stimulir-dev/business-integrations/attio/acme",
        force_delete_without_recovery=True,
    )
    assert connection.token_data_encrypted is None


def test_finance_oauth_disconnect_stripe_marks_row_disconnected():
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()
    app = _build_app(
        fake_db,
        {
            "id": str(uuid4()),
            "email": "owner@example.com",
            "is_superadmin": False,
        },
    )
    business_profile_id = uuid4()
    connection = FinanceOAuthConnection(
        id=uuid4(),
        business_profile_id=business_profile_id,
        provider="stripe",
        status="active",
        enabled=True,
        scopes=["read_write"],
        owner_user_id=uuid4(),
        external_account_id="acct_123",
        token_data_encrypted="encrypted-stripe-blob",
        secret_name=None,
        secret_arn=None,
        metadata_json={},
        connected_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
        created_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
        updated_at=datetime(2026, 3, 9, 21, 0, tzinfo=UTC),
    )

    with (
        patch.object(
            finance_oauth,
            "resolve_authorized_business_scope",
            new=AsyncMock(
                return_value=BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=BusinessProfile(id=business_profile_id, name="Acme Corporation"),
                )
            ),
        ),
        patch.object(finance_oauth, "check_business_owner_access", new=AsyncMock()),
        patch.object(finance_oauth, "_get_active_connection", new=AsyncMock(return_value=connection)),
        patch.object(
            finance_oauth,
            "get_connection_token_payload",
            return_value={"access_token": "stripe-token", "stripe_user_id": "acct_123"},
        ),
        patch.object(finance_oauth, "deauthorize_connected_account", new=AsyncMock()) as deauthorize_mock,
        TestClient(app) as client,
    ):
        response = client.delete(f"/api/v1/finance-oauth/{business_profile_id}/connections/stripe")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "disconnected"
    assert body["enabled"] is False
    deauthorize_mock.assert_awaited_once_with(connected_account_id="acct_123")
    assert connection.token_data_encrypted is None
