from app.services.growth_worker_executor import (
    _result_indicates_access_block,
    _signal_candidate_count,
)


def test_signal_candidate_count_handles_common_payload_shapes() -> None:
    assert _signal_candidate_count([{"source_id": "a"}, {"source_id": "b"}]) == 2
    assert _signal_candidate_count({"signals": [{"source_id": "a"}]}) == 1
    assert _signal_candidate_count({"results": []}) == 0
    assert _signal_candidate_count({"source_id": "abc123"}) == 1
    assert _signal_candidate_count({"foo": "bar"}) == 0


def test_signal_candidate_count_ignores_browser_step_history_rows() -> None:
    history_rows = [
        {
            "step": 1,
            "action": "navigate",
            "description": "old.reddit.com blocked by network security",
            "url": "https://old.reddit.com/r/accounting",
        },
        {
            "step": 2,
            "action": "navigate",
            "description": "www.reddit.com blocked by network security",
            "url": "https://www.reddit.com/r/accounting",
        },
    ]
    assert _signal_candidate_count(history_rows) == 0


def test_signal_candidate_count_counts_only_signal_like_rows_in_mixed_list() -> None:
    rows = [
        {
            "step": 1,
            "action": "navigate",
            "description": "blocked by network security",
            "url": "https://old.reddit.com/r/accounting",
        },
        {
            "source_id": "t3_xyz",
            "source_url": "https://reddit.com/r/accounting/comments/xyz",
            "title": "Need bookkeeping automation",
            "content": "Looking for tools for month-end close.",
        },
    ]
    assert _signal_candidate_count(rows) == 1


def test_result_indicates_access_block_from_browser_history() -> None:
    payload = {
        "platform": "reddit",
        "history": [
            {"description": "Navigated to old.reddit.com"},
            {"description": "You've been blocked by network security"},
        ],
    }
    assert _result_indicates_access_block(payload) is True


def test_result_indicates_access_block_false_for_normal_success() -> None:
    payload = {
        "platform": "reddit",
        "output": [{"source": "reddit", "source_id": "t3_abc"}],
        "history": [
            {"description": "Loaded subreddit"},
            {"description": "Captured 3 posts"},
        ],
    }
    assert _result_indicates_access_block(payload) is False
