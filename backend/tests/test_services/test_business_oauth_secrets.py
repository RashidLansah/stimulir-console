import json
from datetime import datetime, UTC
from decimal import Decimal
from uuid import uuid4

from app.services import business_oauth_secrets


class _AwsError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class _FakeSecretsClient:
    def __init__(self, *, create_error: Exception | None = None):
        self.create_error = create_error
        self.create_calls: list[dict] = []
        self.update_calls: list[dict] = []
        self.get_calls: list[dict] = []
        self.tag_calls: list[dict] = []
        self.delete_calls: list[dict] = []

    def create_secret(self, **kwargs):
        self.create_calls.append(kwargs)
        if self.create_error is not None:
            raise self.create_error
        return {
            "Name": kwargs["Name"],
            "ARN": f"arn:aws:secretsmanager:eu-west-2:123456789012:secret:{kwargs['Name']}",
            "VersionId": "create-version",
        }

    def update_secret(self, **kwargs):
        self.update_calls.append(kwargs)
        return {
            "Name": kwargs["SecretId"],
            "ARN": f"arn:aws:secretsmanager:eu-west-2:123456789012:secret:{kwargs['SecretId']}",
            "VersionId": "update-version",
        }

    def tag_resource(self, **kwargs):
        self.tag_calls.append(kwargs)

    def get_secret_value(self, **kwargs):
        self.get_calls.append(kwargs)
        return {"SecretString": json.dumps({"access_token": "secret-token"})}

    def delete_secret(self, **kwargs):
        self.delete_calls.append(kwargs)


def test_build_business_integration_secret_name_uses_prefix_and_sanitizes(monkeypatch):
    monkeypatch.setattr(
        business_oauth_secrets.settings,
        "BUSINESS_INTEGRATION_SECRET_PREFIX",
        "stimulir-dev/business integrations",
        raising=False,
    )

    secret_name = business_oauth_secrets.build_business_integration_secret_name(
        provider="stripe",
        business_profile_id=uuid4(),
        connection_hint="acct test/01",
    )

    assert secret_name.startswith("stimulir-dev/business-integrations/stripe/")
    assert secret_name.endswith("/acct-test-01")


def test_put_secret_creates_secret_with_serialized_payload(monkeypatch):
    fake_client = _FakeSecretsClient()
    monkeypatch.setattr(business_oauth_secrets, "_get_secretsmanager_client", lambda: fake_client)
    monkeypatch.setattr(
        business_oauth_secrets.settings,
        "BUSINESS_INTEGRATION_SECRET_PREFIX",
        "stimulir-dev/business-integrations",
        raising=False,
    )
    business_profile_id = uuid4()

    secret = business_oauth_secrets.put_secret(
        provider="attio",
        business_profile_id=business_profile_id,
        connection_hint="workspace_01",
        payload={
            "access_token": "token",
            "expires_at": datetime(2026, 3, 9, 12, 0, tzinfo=UTC),
            "balance": Decimal("12.50"),
        },
        extra_tags={"environment": "dev"},
    )

    assert secret.name == f"stimulir-dev/business-integrations/attio/{business_profile_id}/workspace_01"
    assert secret.version_id == "create-version"
    assert len(fake_client.create_calls) == 1
    create_call = fake_client.create_calls[0]
    payload = json.loads(create_call["SecretString"])
    assert payload == {
        "access_token": "token",
        "balance": "12.50",
        "expires_at": "2026-03-09T12:00:00+00:00",
    }
    assert any(tag["Key"] == "provider" and tag["Value"] == "attio" for tag in create_call["Tags"])
    assert any(
        tag["Key"] == "business_profile_id" and tag["Value"] == str(business_profile_id)
        for tag in create_call["Tags"]
    )


def test_put_secret_updates_existing_secret_when_secret_already_exists(monkeypatch):
    fake_client = _FakeSecretsClient(create_error=_AwsError("ResourceExistsException"))
    monkeypatch.setattr(business_oauth_secrets, "_get_secretsmanager_client", lambda: fake_client)
    monkeypatch.setattr(
        business_oauth_secrets.settings,
        "BUSINESS_INTEGRATION_SECRET_PREFIX",
        "stimulir-dev/business-integrations",
        raising=False,
    )

    secret = business_oauth_secrets.put_secret(
        provider="stripe",
        business_profile_id=uuid4(),
        payload={"refresh_token": "refresh"},
    )

    assert secret.version_id == "update-version"
    assert len(fake_client.create_calls) == 1
    assert len(fake_client.update_calls) == 1
    assert len(fake_client.tag_calls) == 1
    assert fake_client.tag_calls[0]["SecretId"] == fake_client.update_calls[0]["SecretId"]


def test_delete_secret_supports_force_delete(monkeypatch):
    fake_client = _FakeSecretsClient()
    monkeypatch.setattr(business_oauth_secrets, "_get_secretsmanager_client", lambda: fake_client)

    business_oauth_secrets.delete_secret(
        secret_name="stimulir-dev/business-integrations/stripe/business-123",
        force_delete_without_recovery=True,
    )

    assert fake_client.delete_calls == [
        {
            "SecretId": "stimulir-dev/business-integrations/stripe/business-123",
            "ForceDeleteWithoutRecovery": True,
        }
    ]


def test_get_secret_payload_reads_json_payload(monkeypatch):
    fake_client = _FakeSecretsClient()
    monkeypatch.setattr(business_oauth_secrets, "_get_secretsmanager_client", lambda: fake_client)

    payload = business_oauth_secrets.get_secret_payload(
        secret_name="stimulir-dev/business-integrations/attio/business-123"
    )

    assert payload == {"access_token": "secret-token"}
    assert fake_client.get_calls == [{"SecretId": "stimulir-dev/business-integrations/attio/business-123"}]
