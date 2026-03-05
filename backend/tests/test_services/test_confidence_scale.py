from app.services.confidence_scale import normalize_confidence_to_percent


def test_normalize_confidence_to_percent_handles_fraction() -> None:
    assert normalize_confidence_to_percent(0.73) == 73.0


def test_normalize_confidence_to_percent_handles_percentage() -> None:
    assert normalize_confidence_to_percent(73) == 73.0


def test_normalize_confidence_to_percent_handles_string_fraction() -> None:
    assert normalize_confidence_to_percent("0.6") == 60.0


def test_normalize_confidence_to_percent_handles_invalid() -> None:
    assert normalize_confidence_to_percent(None) == 0.0
    assert normalize_confidence_to_percent("not-a-number") == 0.0
    assert normalize_confidence_to_percent(-5) == 0.0
    assert normalize_confidence_to_percent(400) == 100.0

