from app.api.v1.engineering_chat import (
    GRID_ARTIFACT_TYPE,
    _context_with_task_ids_from_pins,
    _explicit_artifact_required,
    _preferred_artifact_type,
)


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


def test_engineering_artifact_required_for_spreadsheet_requests():
    assert _explicit_artifact_required({}, "put this in a spreadsheet") is True


def test_engineering_preferred_artifact_type_uses_grid_for_spreadsheet_requests():
    assert _preferred_artifact_type({}, "put this in a spreadsheet") == GRID_ARTIFACT_TYPE
