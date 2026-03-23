from datetime import datetime

from app.services.memory_projection_dispatcher import _projection_url, _retry_at


def test_projection_url_supports_finance_memory_entities():
    daily_note = _projection_url("daily_note")
    heartbeat_check = _projection_url("heartbeat_check")
    autonomy_intent = _projection_url("autonomy_intent")
    business_pattern = _projection_url("business_pattern")
    pattern_observation = _projection_url("pattern_observation")
    journal_entry = _projection_url("journal_entry")

    assert daily_note is not None and daily_note.endswith("/v1/upsert/daily-note")
    assert heartbeat_check is not None and heartbeat_check.endswith("/v1/upsert/heartbeat-check")
    assert autonomy_intent is not None and autonomy_intent.endswith("/v1/upsert/autonomy-intent")
    assert business_pattern is not None and business_pattern.endswith("/v1/upsert/pattern")
    assert pattern_observation is not None and pattern_observation.endswith("/v1/upsert/pattern-observation")
    assert journal_entry is not None and journal_entry.endswith("/v1/upsert/journal-entry")


def test_retry_at_moves_forward_in_time():
    now = datetime.utcnow()
    retry_at = _retry_at(2)
    assert retry_at > now
