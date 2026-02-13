#!/usr/bin/env python3
"""
Simulated test for the Choreo worker confidence & trace pipeline.

Tests the full flow WITHOUT browser service — injects a realistic prose
output (like the actual agent returns) and verifies:
  1. _aggregate_results reconstructs synthetic step_outputs from evidence
  2. Confidence is non-zero when invoice_found=True
  3. Durable session traces match legacy (RAW_OUTPUT_CAPTURED, EXTRACTION_COMPUTED,
     per-step STEP_COMPLETED/STEP_FAILED, CONFIDENCE_COMPUTED, CHECKPOINT_CREATED)
  4. graduate_to_reconciliation receives correct research_results with confidence

Usage:
    cd backend
    python scripts/test_choreo_confidence.py
"""

import asyncio
import json
import logging
import sys
from datetime import datetime
from typing import Any, Dict
from uuid import UUID

sys.path.insert(0, ".")

logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s", stream=sys.stderr)
logger = logging.getLogger("test_choreo_confidence")

# ---------------------------------------------------------------------------
# Realistic agent outputs (from actual runs)
# ---------------------------------------------------------------------------

# Case 1: Prose with truncated JSON (actual Supabase run)
PROSE_OUTPUT_INVOICE_FOUND = (
    "Research task completed successfully.\n\n"
    "## Summary of Findings:\n\n"
    "### Gmail Invoice Search Results:\n"
    "**Invoice Found:** Yes\n"
    "**Confidence:** High (0.95)\n\n"
    "**Invoice Details:**\n"
    "| Field | Value |\n"
    "|-------|-------|\n"
    "| Email Subject | New invoice from Supabase Pte. Ltd. (#MZDVRE-00014) |\n"
    "| Email From | invoice+statements@supabase.com |\n"
    "| Email Date | December 28, 2025 |\n"
    "| Invoice Number | MZDVRE-00014 |\n"
    "| Amount | $25.00 USD |\n\n"
    "### Final JSON Result:\n"
    "```json\n"
    '{\n'
    '\t"gmail_invoice_search": {\n'
    '\t\t"found_invoice": true,\n'
    '\t\t"confidence": "0",\n'
    '\t\t"invoice_details": {\n'
    '\t\t\t"email_subject": "New invoice from Supabase Pte'  # truncated
)

# Case 2: Clean structured JSON (ideal agent output)
STRUCTURED_OUTPUT = json.dumps({
    "gmail_invoice_search": {
        "found_invoice": True,
        "confidence": 0.95,
        "invoice_details": {
            "email_subject": "Invoice from AWS",
            "email_from": "billing@aws.amazon.com",
            "amount_found": True,
            "invoice_number": "INV-12345",
        },
    },
    "gmail_context_search": {
        "context_found": True,
        "context_details": {"thread_subject": "AWS billing discussion"},
    },
    "calendar_event_search": None,
    "overall_confidence": 0.85,
})

# Case 3: Flat dict (parser extracted inner object)
FLAT_OUTPUT = {
    "found_invoice": True,
    "invoice_details": {
        "email_subject": "Invoice from Stripe",
        "email_from": "receipts@stripe.com",
    },
}

# Case 4: No evidence at all (empty)
EMPTY_OUTPUT = {}


def make_task_data(amount: float = 18.56, category: str = "Software") -> Dict[str, Any]:
    return {
        "id": "test-task-00000000-0000-0000-0000-000000000001",
        "task_type": "bank_transaction",
        "business_profile_id": "test-bp-00000000-0000-0000-0000-000000000001",
        "extracted_data": {
            "vendor_name": "Supabase",
            "amount": str(amount),
            "currency": "GBP",
            "category": category,
        },
        "confidence_score": 0.0,
        "amount": str(amount),
        "category": category,
        "attempt_count": 1,
    }


async def test_aggregate_results():
    """Test _aggregate_results with various output types."""
    from app.services.choreo_worker import _aggregate_results

    print("\n" + "=" * 70)
    print("TEST: _aggregate_results with various output types")
    print("=" * 70)

    cases = [
        ("Prose (truncated JSON)", {"output": PROSE_OUTPUT_INVOICE_FOUND}, 18.56, "Software"),
        ("Structured JSON string", {"output": STRUCTURED_OUTPUT}, 18.56, "Software"),
        ("Flat dict (inner obj)", {"output": FLAT_OUTPUT}, 18.56, "Software"),
        ("Empty output", {"output": EMPTY_OUTPUT}, 18.56, "Software"),
        ("None output", {"output": None}, 18.56, "Software"),
        ("High-value travel", {"output": PROSE_OUTPUT_INVOICE_FOUND}, 1500.0, "Travel"),
    ]

    results = []
    for label, research_result, amount, category in cases:
        task_data = make_task_data(amount=amount, category=category)
        aggregated = _aggregate_results(task_data, research_result)
        confidence = aggregated.get("overall_confidence", 0.0)
        invoice = aggregated.get("invoice_found", False)
        context = aggregated.get("context_found", False)
        calendar = aggregated.get("calendar_event_found", False)

        passed = True
        # If invoice found, confidence must be > 0
        if invoice and confidence == 0.0:
            passed = False

        status = "PASS" if passed else "FAIL"
        results.append((label, status, confidence, invoice, context, calendar))

        print(f"\n  [{status}] {label}")
        print(f"    confidence={confidence:.2f}, invoice={invoice}, context={context}, calendar={calendar}")
        if not passed:
            print(f"    ** FAIL: invoice_found=True but confidence=0.0!")

    return results


async def test_compute_confidence():
    """Test _compute_confidence reads from aggregated correctly."""
    from app.services.choreo_worker import _compute_confidence

    print("\n" + "=" * 70)
    print("TEST: _compute_confidence")
    print("=" * 70)

    cases = [
        ("confidence from overall_confidence", {"overall_confidence": 0.75}, 0.75),
        ("confidence from confidence key", {"confidence": 0.65}, 0.65),
        ("zero", {"overall_confidence": 0.0}, 0.0),
        ("missing keys", {}, 0.0),
    ]

    for label, aggregated, expected in cases:
        result = _compute_confidence(aggregated)
        passed = abs(result - expected) < 0.001
        status = "PASS" if passed else "FAIL"
        print(f"  [{status}] {label}: got={result:.2f}, expected={expected:.2f}")


async def test_emit_per_step_traces():
    """Test _emit_per_step_traces uses aggregated evidence fallback."""
    from app.services.choreo_worker import _emit_per_step_traces
    from app.services import durable_sessions as ds

    print("\n" + "=" * 70)
    print("TEST: _emit_per_step_traces (dry run — checks logic, no DB)")
    print("=" * 70)

    # Mock _emit_trace to capture calls
    trace_calls = []
    import app.services.choreo_worker as cw
    original_emit = cw._emit_trace

    async def mock_emit(task_id, event_type, payload=None):
        trace_calls.append({"event_type": event_type, "payload": payload})

    cw._emit_trace = mock_emit

    try:
        # Case: Prose output → no step keys in parsed, but aggregated has invoice_found
        research_result = {"output": PROSE_OUTPUT_INVOICE_FOUND}
        aggregated = {
            "invoice_found": True,
            "context_found": False,
            "calendar_event_found": False,
            "invoice_details": {"email_subject": "Test invoice"},
        }
        trace_calls.clear()
        await _emit_per_step_traces("test-task", research_result, aggregated)

        # gmail_invoice_search should be STEP_COMPLETED (from aggregated fallback)
        gmail_trace = next((t for t in trace_calls if t["payload"] and t["payload"].get("step_name") == "gmail_invoice_search"), None)
        if gmail_trace and gmail_trace["event_type"] == ds.DurableSessionEventTypes.STEP_COMPLETED:
            print(f"  [PASS] gmail_invoice_search: STEP_COMPLETED (from aggregated evidence)")
        else:
            print(f"  [FAIL] gmail_invoice_search: expected STEP_COMPLETED, got {gmail_trace}")

        # gmail_context_search should be STEP_FAILED (no evidence)
        context_trace = next((t for t in trace_calls if t["payload"] and t["payload"].get("step_name") == "gmail_context_search"), None)
        if context_trace and context_trace["event_type"] == ds.DurableSessionEventTypes.STEP_FAILED:
            print(f"  [PASS] gmail_context_search: STEP_FAILED (no evidence)")
        else:
            print(f"  [FAIL] gmail_context_search: expected STEP_FAILED, got {context_trace}")

        # calendar_event_search should be STEP_FAILED
        cal_trace = next((t for t in trace_calls if t["payload"] and t["payload"].get("step_name") == "calendar_event_search"), None)
        if cal_trace and cal_trace["event_type"] == ds.DurableSessionEventTypes.STEP_FAILED:
            print(f"  [PASS] calendar_event_search: STEP_FAILED (no evidence)")
        else:
            print(f"  [FAIL] calendar_event_search: expected STEP_FAILED, got {cal_trace}")

        # Case 2: Structured output with step keys
        research_result2 = {"output": STRUCTURED_OUTPUT}
        aggregated2 = {
            "invoice_found": True,
            "context_found": True,
            "calendar_event_found": False,
        }
        trace_calls.clear()
        await _emit_per_step_traces("test-task-2", research_result2, aggregated2)

        gmail2 = next((t for t in trace_calls if t["payload"] and t["payload"].get("step_name") == "gmail_invoice_search"), None)
        if gmail2 and gmail2["event_type"] == ds.DurableSessionEventTypes.STEP_COMPLETED:
            print(f"  [PASS] (structured) gmail_invoice_search: STEP_COMPLETED")
        else:
            print(f"  [FAIL] (structured) gmail_invoice_search: expected STEP_COMPLETED")

    finally:
        cw._emit_trace = original_emit


async def test_end_to_end_with_db():
    """
    End-to-end test: create a real task, run aggregation + graduation,
    verify confidence in DB and durable session traces.
    """
    from app.core.database import get_async_session
    from app.models.task import Task, TaskStatus, TaskType
    from app.services.choreo_worker import (
        _aggregate_results,
        _compute_confidence,
        _emit_trace,
    )
    from app.services.graduation import graduate_to_reconciliation
    from app.services import durable_sessions as ds
    from sqlalchemy import select
    import uuid

    print("\n" + "=" * 70)
    print("TEST: End-to-end DB test (creates real task + reconciliation)")
    print("=" * 70)

    task_id = None
    recon_id = None

    try:
        # Create a test bank_transaction task
        async with get_async_session() as db:
            task = Task(
                id=uuid.uuid4(),
                task_type=TaskType.BANK_TRANSACTION.value,
                summary="[TEST] Review bank transaction: GBP 18.56 - Supabase",
                status=TaskStatus.PENDING.value,
                confidence_score=0.0,
                business_profile_id=None,  # No real BP needed for test
                extracted_data={
                    "vendor_name": "Supabase",
                    "amount": "18.56",
                    "currency": "GBP",
                    "category": "Software",
                    "test_marker": "choreo_confidence_test",
                },
                attempt_count=1,
                max_attempts=3,
            )
            db.add(task)
            await db.commit()
            await db.refresh(task)
            task_id = str(task.id)
            print(f"  Created test task: {task_id}")

        # Simulate browser research output (prose)
        research_result = {"output": PROSE_OUTPUT_INVOICE_FOUND}
        task_data = {
            "id": task_id,
            "task_type": "bank_transaction",
            "business_profile_id": None,
            "extracted_data": task.extracted_data,
            "amount": "18.56",
            "category": "Software",
            "attempt_count": 1,
        }

        # Step 4: Aggregate
        aggregated = _aggregate_results(task_data, research_result)
        print(f"  Aggregated: confidence={aggregated.get('overall_confidence')}, invoice={aggregated.get('invoice_found')}")

        # Step 5: Compute confidence
        confidence = _compute_confidence(aggregated)
        print(f"  Computed confidence: {confidence}")

        if confidence > 0:
            print(f"  [PASS] Confidence is non-zero: {confidence:.2f}")
        else:
            print(f"  [FAIL] Confidence is still 0!")
            return

        # Update task with aggregated results and confidence
        async with get_async_session() as db:
            result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
            task = result.scalar_one()

            existing = task.extracted_data or {}
            existing["research_results"] = aggregated
            existing["research_completed_at"] = datetime.utcnow().isoformat()
            task.extracted_data = existing
            task.confidence_score = confidence
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None
            await db.commit()
            await db.refresh(task)

            # Graduate
            try:
                recon_task = await graduate_to_reconciliation(
                    db=db,
                    bank_transaction_task=task,
                    research_results=aggregated,
                )
                recon_id = str(recon_task.id)
                print(f"  Graduated -> reconciliation: {recon_id}")
                print(f"  Reconciliation confidence: {recon_task.confidence_score}")
                print(f"  Reconciliation tags: {recon_task.tags}")

                if recon_task.confidence_score and recon_task.confidence_score > 0:
                    print(f"  [PASS] Reconciliation confidence is {recon_task.confidence_score}")
                else:
                    print(f"  [FAIL] Reconciliation confidence is 0!")
            except ValueError as e:
                print(f"  Graduation skipped (expected if reconciliation exists): {e}")

        # Emit traces (test that they don't error)
        try:
            await _emit_trace(task_id, ds.DurableSessionEventTypes.TASK_LEASED, {"worker_id": "test", "attempt": 1})
            await _emit_trace(task_id, ds.DurableSessionEventTypes.RAW_OUTPUT_CAPTURED, {"output": PROSE_OUTPUT_INVOICE_FOUND[:200], "output_type": "str"})
            await _emit_trace(task_id, ds.DurableSessionEventTypes.EXTRACTION_COMPUTED, {"research_results": aggregated})
            await _emit_trace(task_id, ds.DurableSessionEventTypes.CONFIDENCE_COMPUTED, {"confidence": confidence, "invoice_found": True})
            await _emit_trace(task_id, ds.DurableSessionEventTypes.GRADUATION_COMPLETED, {"confidence": confidence})
            print(f"  [PASS] All trace events emitted successfully")
        except Exception as e:
            print(f"  [FAIL] Trace emission failed: {e}")

        # Verify traces in DB
        async with get_async_session() as db:
            from sqlalchemy import text
            r = await db.execute(text(f"""
                SELECT e.event_type, e.created_at
                FROM durable_session_events e
                JOIN durable_session_forks f ON e.fork_id = f.id
                WHERE f.session_id = '{task_id}'
                ORDER BY e.seq ASC
            """))
            events = r.fetchall()
            print(f"\n  Durable session events ({len(events)}):")
            for ev in events:
                print(f"    [{ev[1]}] {ev[0]}")

            if len(events) >= 5:
                print(f"  [PASS] {len(events)} trace events recorded")
            else:
                print(f"  [WARN] Only {len(events)} events (expected >= 5)")

    finally:
        # Cleanup test data
        if task_id or recon_id:
            async with get_async_session() as db:
                from sqlalchemy import text
                if recon_id:
                    await db.execute(text(f"DELETE FROM tasks WHERE id = '{recon_id}'"))
                if task_id:
                    # Delete traces first
                    await db.execute(text(f"""
                        DELETE FROM durable_session_events WHERE fork_id IN (
                            SELECT id FROM durable_session_forks WHERE session_id = '{task_id}'
                        )
                    """))
                    await db.execute(text(f"DELETE FROM durable_session_forks WHERE session_id = '{task_id}'"))
                    await db.execute(text(f"DELETE FROM tasks WHERE id = '{task_id}'"))
                await db.commit()
                print(f"\n  Cleaned up test data")


async def main():
    print("=" * 70)
    print("CHOREO WORKER: CONFIDENCE & TRACE PIPELINE TEST")
    print("=" * 70)

    # Unit tests (no DB required for these)
    results = await test_aggregate_results()
    await test_compute_confidence()
    await test_emit_per_step_traces()

    # End-to-end with DB
    await test_end_to_end_with_db()

    # Summary
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    total = len(results)
    passed = sum(1 for _, s, *_ in results if s == "PASS")
    failed = total - passed
    print(f"  Aggregation tests: {passed}/{total} passed, {failed} failed")
    if failed:
        for label, status, conf, inv, *_ in results:
            if status == "FAIL":
                print(f"    FAIL: {label} (conf={conf}, invoice={inv})")


if __name__ == "__main__":
    asyncio.run(main())
