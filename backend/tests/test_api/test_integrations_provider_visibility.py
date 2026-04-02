from app.api.v1 import integrations


def test_provider_hidden_when_disabled_and_not_preview():
    assert integrations._provider_visible_in_business_profile(
        platform_enabled=False,
        is_preview=False,
        superadmin_only=False,
        is_superadmin=False,
    ) is False


def test_provider_visible_when_disabled_but_preview_enabled():
    assert integrations._provider_visible_in_business_profile(
        platform_enabled=False,
        is_preview=True,
        superadmin_only=False,
        is_superadmin=False,
    ) is True


def test_provider_hidden_for_non_superadmin_when_superadmin_only():
    assert integrations._provider_visible_in_business_profile(
        platform_enabled=True,
        is_preview=True,
        superadmin_only=True,
        is_superadmin=False,
    ) is False


def test_provider_visible_for_superadmin_when_preview_enabled():
    assert integrations._provider_visible_in_business_profile(
        platform_enabled=False,
        is_preview=True,
        superadmin_only=True,
        is_superadmin=True,
    ) is True
