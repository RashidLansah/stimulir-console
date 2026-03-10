from urllib.parse import parse_qs, urlparse

from app.core.config import settings
from app.services.truelayer import TrueLayerService


def _providers_from_url(url: str) -> str:
    return parse_qs(urlparse(url).query).get("providers", [""])[0]


def _configure_base(monkeypatch, *, env: str, providers: str) -> None:
    monkeypatch.setattr(settings, "TRUELAYER_ENV", env)
    monkeypatch.setattr(settings, "TRUELAYER_CLIENT_ID", "test-client")
    monkeypatch.setattr(settings, "TRUELAYER_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(
        settings,
        "TRUELAYER_REDIRECT_URI",
        "http://localhost:8000/api/v1/integrations/truelayer/callback",
    )
    monkeypatch.setattr(settings, "TRUELAYER_PROVIDERS", providers)


def test_authorize_url_defaults_to_mock_provider_in_sandbox_when_unset(monkeypatch):
    _configure_base(monkeypatch, env="sandbox", providers="")
    service = TrueLayerService()

    auth_url = service.authorize_url(state="state-1")

    assert _providers_from_url(auth_url) == "uk-cs-mock"


def test_authorize_url_remaps_legacy_sandbox_uk_ob_all_to_mock_provider(monkeypatch):
    _configure_base(monkeypatch, env="sandbox", providers="uk-ob-all")
    service = TrueLayerService()

    auth_url = service.authorize_url(state="state-2")

    assert _providers_from_url(auth_url) == "uk-cs-mock"


def test_authorize_url_normalizes_comma_separated_provider_list(monkeypatch):
    _configure_base(monkeypatch, env="sandbox", providers="uk-cs-mock,uk-ob-all")
    service = TrueLayerService()

    auth_url = service.authorize_url(state="state-3")

    assert _providers_from_url(auth_url) == "uk-cs-mock uk-ob-all"


def test_authorize_url_defaults_to_open_banking_bundle_in_live_when_unset(monkeypatch):
    _configure_base(monkeypatch, env="live", providers="")
    service = TrueLayerService()

    auth_url = service.authorize_url(state="state-4")

    assert _providers_from_url(auth_url) == "uk-ob-all"
