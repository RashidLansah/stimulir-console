from app.services import notification_dispatcher


def test_build_ses_source_with_name(monkeypatch):
    monkeypatch.setattr(notification_dispatcher.settings, "AWS_SES_FROM_EMAIL", "hello@stimulir.com")
    monkeypatch.setattr(notification_dispatcher.settings, "AWS_SES_FROM_NAME", "Stimulir Team")

    source = notification_dispatcher._build_ses_source()

    assert source == "Stimulir Team <hello@stimulir.com>"


def test_build_ses_source_without_name(monkeypatch):
    monkeypatch.setattr(notification_dispatcher.settings, "AWS_SES_FROM_EMAIL", "hello@stimulir.com")
    monkeypatch.setattr(notification_dispatcher.settings, "AWS_SES_FROM_NAME", "")

    source = notification_dispatcher._build_ses_source()

    assert source == "hello@stimulir.com"
