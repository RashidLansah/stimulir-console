from app.api.v1.capabilities import _build_capability_result


def test_build_capability_result_accepts_growth_lead_summary_card() -> None:
    result = _build_capability_result(
        {
            "success": True,
            "data": {"lead": {"id": "lead-1"}},
            "cards": [
                {
                    "cardId": "lead-summary-1",
                    "type": "growth_lead_summary",
                    "status": "active",
                    "title": "Arthur Goujon",
                    "description": "Lead details updated.",
                    "payload": {"leadId": "lead-1"},
                }
            ],
        },
        audit_id="audit-1",
    )

    assert result.success is True
    assert len(result.cards) == 1
    assert result.cards[0].type == "growth_lead_summary"
    assert result.cards[0].payload["leadId"] == "lead-1"
