import pytest

from app.api.v1.capabilities import _build_capability_result


@pytest.mark.parametrize(
    "card_type",
    [
        "growth_lead_summary",
        "growth_empty_search",
        "growth_content_chain",
        "growth_research",
        "growth_signal_result",
        "engineering_pull_request_summary",
        "custom_future_card",
    ],
)
def test_build_capability_result_accepts_forward_compatible_card_types(card_type: str) -> None:
    result = _build_capability_result(
        {
            "success": True,
            "data": {"cardType": card_type},
            "cards": [
                {
                    "cardId": "card-1",
                    "type": card_type,
                    "status": "active",
                    "title": "Example card",
                    "description": "Card response should not fail validation.",
                    "payload": {"cardType": card_type},
                }
            ],
        },
        audit_id="audit-1",
    )

    assert result.success is True
    assert len(result.cards) == 1
    assert result.cards[0].type == card_type
    assert result.cards[0].payload["cardType"] == card_type
