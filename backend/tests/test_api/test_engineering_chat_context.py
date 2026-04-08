from app.api.v1.engineering_chat import _context_with_task_ids_from_pins


def test_context_with_task_ids_from_pins_merges_existing_and_pinned_ids():
    ctx = {
        "task_id": "workspace:engineering:bp:2026-04",
        "task_ids": ["11111111-1111-1111-1111-111111111111"],
    }
    pinned_tasks = [
        {"id": "22222222-2222-2222-2222-222222222222", "summary": "FE-1 Frontend Setup"},
        {"id": "11111111-1111-1111-1111-111111111111", "summary": "Duplicate"},
    ]

    merged = _context_with_task_ids_from_pins(ctx, pinned_tasks)

    assert merged["task_id"] == "workspace:engineering:bp:2026-04"
    assert merged["task_ids"] == [
        "11111111-1111-1111-1111-111111111111",
        "22222222-2222-2222-2222-222222222222",
    ]
    assert merged["pinned_tasks"] == pinned_tasks
