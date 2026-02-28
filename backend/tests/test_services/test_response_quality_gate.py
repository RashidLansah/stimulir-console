from app.services.response_quality_gate import (
    QualityFailureCode,
    evaluate_quality,
)


def test_quality_gate_passes_with_required_signals():
    result = evaluate_quality(
        chat_text=(
            "At-risk close today: cash exposure is £102k and runway impact is material. "
            "Confidence is 82% because 17 of 19 ledger lines match source records. "
            "Next action: escalate the two unmatched lines to AP before 4pm."
        ),
        artifact=None,
        artifact_required=False,
        artifact_allowed=False,
        enforce_required_signals=True,
    )
    assert result.passed is True
    assert result.failures == []


def test_quality_gate_flags_missing_required_signals():
    result = evaluate_quality(
        chat_text="Here is a summary of the tasks.",
        artifact=None,
        artifact_required=False,
        artifact_allowed=False,
        enforce_required_signals=True,
    )
    assert result.passed is False
    assert QualityFailureCode.STANCE_MISSING in result.failures
    assert QualityFailureCode.BUSINESS_STAKE_MISSING in result.failures
    assert QualityFailureCode.CONFIDENCE_REASON_MISSING in result.failures
    assert QualityFailureCode.NEXT_ACTION_MISSING in result.failures


def test_quality_gate_flags_artifact_contract_violation_when_required_missing():
    result = evaluate_quality(
        chat_text="At risk due to unresolved blockers. Confidence is low because data is incomplete. Next action: gather missing records.",
        artifact=None,
        artifact_required=True,
        artifact_allowed=True,
        enforce_required_signals=False,
    )
    assert result.passed is False
    assert QualityFailureCode.ARTIFACT_CONTRACT_VIOLATION in result.failures


def test_quality_gate_requires_chat_when_artifact_required():
    result = evaluate_quality(
        chat_text="",
        artifact={
            "type": "text/markdown",
            "content": (
                "Clear to close with £0 unresolved exposure. "
                "Confidence is 90% because all records match. "
                "Next action: approve remaining items."
            ),
        },
        artifact_required=True,
        artifact_allowed=True,
        enforce_required_signals=False,
    )
    assert result.passed is False
    assert QualityFailureCode.CHAT_REQUIRED_MISSING in result.failures


def test_quality_gate_flags_chat_artifact_duplication():
    body = "Revenue is flat across every segment with no conversion gain and no lead acceleration this week."
    result = evaluate_quality(
        chat_text=body + " " + body,
        artifact={"type": "text/markdown", "content": body + " " + body},
        artifact_required=True,
        artifact_allowed=True,
        enforce_required_signals=False,
    )
    assert result.passed is False
    assert QualityFailureCode.CHAT_ARTIFACT_DUPLICATION in result.failures


def test_quality_gate_allows_required_signals_from_artifact_when_artifact_required():
    result = evaluate_quality(
        chat_text="Close package attached.",
        artifact={
            "type": "text/markdown",
            "content": (
                "Close is completed and clear to close. "
                "Cash exposure is £0 and revenue risk is nil. "
                "Confidence is 90% because 21 of 21 records match and no anomalies were found. "
                "Next action: archive this batch and proceed to accrual review."
            ),
        },
        artifact_required=True,
        artifact_allowed=True,
        enforce_required_signals=True,
    )
    assert result.passed is True
    assert result.failures == []


def test_quality_gate_accepts_confidence_reason_label_style():
    result = evaluate_quality(
        chat_text=(
            "Clear to close with £0 unresolved exposure. "
            "Confidence reason: line-level matches across all 21 records, no anomalies. "
            "Next action: archive this batch today."
        ),
        artifact=None,
        artifact_required=False,
        artifact_allowed=False,
        enforce_required_signals=True,
    )
    assert result.passed is True
    assert result.failures == []


def test_quality_gate_accepts_sourced_completeness_confidence_reason():
    result = evaluate_quality(
        chat_text=(
            "## Close Status\n"
            "- **Stance:** All reviews are completed and clear to close with £0 unresolved exposure.\n"
            "- **Confidence reason:** Data is complete and sourced directly from the task list with no gaps or missing fields.\n"
            "- **Next action:** Approve and archive the remaining pending reconciliations."
        ),
        artifact=None,
        artifact_required=False,
        artifact_allowed=False,
        enforce_required_signals=True,
    )
    assert result.passed is True
    assert result.failures == []


def test_quality_gate_accepts_currency_code_and_pending_stance():
    result = evaluate_quality(
        chat_text=(
            "## Pending Review\n"
            "- **Stance:** All pending reconciliations are low-risk for close this hour.\n"
            "- **Business stake:** Total pending amount is GBP 248.55 across four tasks.\n"
            "- **Confidence reason:** Confidence score range is 75%-90% across all records with no anomalies.\n"
            "- **Next action:** Clear the duplicate and approve the remaining three."
        ),
        artifact=None,
        artifact_required=False,
        artifact_allowed=False,
        enforce_required_signals=True,
    )
    assert result.passed is True
    assert result.failures == []


def test_quality_gate_accepts_confidence_reason_with_matched_wording():
    result = evaluate_quality(
        chat_text=(
            "### Close Recommendation\n"
            "1. **Stance:** Close is clear with low residual risk.\n"
            "2. **Business stake:** Total pending amount is GBP 248.55 across four reconciliations.\n"
            "3. **Confidence reason:** All items are auto-matched with consistent 90% confidence.\n"
            "4. **Next action:** Dedupe Anthropic then approve the remaining three tasks."
        ),
        artifact=None,
        artifact_required=False,
        artifact_allowed=False,
        enforce_required_signals=True,
    )
    assert result.passed is True
    assert result.failures == []


def test_quality_gate_prefers_structured_signals_over_regex_inference():
    result = evaluate_quality(
        chat_text="Here is the task landscape based on your data.",
        artifact=None,
        artifact_required=False,
        artifact_allowed=False,
        enforce_required_signals=True,
        structured_signals={
            "stance": "Close is clear with a manageable pending queue.",
            "business_stake": "GBP 248.55 pending across four reconciliations.",
            "confidence_reason": "Based on attached task records with explicit status and amount fields.",
            "next_action": "Approve pending reconciliations before close.",
        },
    )
    assert result.passed is True
    assert result.failures == []


def test_quality_gate_accepts_long_plain_text_when_sectioned_without_markdown():
    result = evaluate_quality(
        chat_text=(
            "Situation\n\n"
            "Four auto-matched reconciliation tasks are in queue, with one approved and three pending.\n\n"
            "Stance: close posture is ready once the pending queue is cleared.\n\n"
            "Business stake: pending exposure is GBP 229.99 and blocks clean month-close execution.\n\n"
            "Confidence reason: confidence is 90% because every task has an invoice match and no anomaly flags.\n\n"
            "Next action: verify the duplicate Anthropic line, then approve the remaining pending reconciliations."
        ),
        artifact=None,
        artifact_required=False,
        artifact_allowed=False,
        enforce_required_signals=True,
    )
    assert result.passed is True
    assert result.failures == []


def test_quality_gate_flags_long_unstructured_plain_text_as_generic():
    result = evaluate_quality(
        chat_text=(
            "This response is intentionally long plain prose without headings or scan-friendly structure. "
            "It keeps adding narrative sentences so the block exceeds the length threshold and reads like "
            "a generic wall of text in the chat lane without actionable formatting or segmentation. "
            "It remains descriptive but unstructured for users trying to quickly parse operations context."
        ),
        artifact=None,
        artifact_required=False,
        artifact_allowed=False,
        enforce_required_signals=True,
    )
    assert result.passed is False
    assert QualityFailureCode.GENERIC_TEMPLATE_LANGUAGE in result.failures


def test_quality_gate_does_not_block_unstructured_text_when_signal_enforcement_disabled():
    result = evaluate_quality(
        chat_text=(
            "This response is intentionally long plain prose without headings or scan-friendly structure. "
            "It keeps adding narrative sentences so the block exceeds the length threshold and reads like "
            "a generic wall of text in the chat lane without actionable formatting or segmentation. "
            "It remains descriptive but unstructured for users trying to quickly parse operations context."
        ),
        artifact=None,
        artifact_required=False,
        artifact_allowed=False,
        enforce_required_signals=False,
    )
    assert result.passed is True
    assert result.failures == []
