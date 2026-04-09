"""Tests for the Reddit JSON API + Arctic Shift search service."""

from __future__ import annotations

import time

from app.services.reddit_json_search import (
    _compute_posted_ago,
    extract_reddit_source_id_from_url,
    reddit_post_to_signal_payload,
)


class TestRedditPostToSignalPayload:
    """Verify the normalized payload has all fields that parse_and_store_signals expects."""

    SAMPLE_POST = {
        "id": "1qf1br7",
        "title": "Reconciliation is killing me",
        "selftext": "I spend 3 hours a day on this",
        "author": "frustrated_accountant",
        "score": 145,
        "num_comments": 38,
        "created_utc": time.time() - 7200,  # 2 hours ago
        "permalink": "/r/accounting/comments/1qf1br7/reconciliation_is_killing_me/",
    }

    def test_required_fields_present(self):
        payload = reddit_post_to_signal_payload(self.SAMPLE_POST)
        required = {
            "source", "source_id", "source_url", "title", "content",
            "author", "author_profile_url", "score", "num_comments",
            "posted_ago", "comments", "captured_at",
            "pain_points", "buying_triggers", "sentiment", "urgency_score",
        }
        assert required.issubset(set(payload.keys()))

    def test_source_is_reddit(self):
        payload = reddit_post_to_signal_payload(self.SAMPLE_POST)
        assert payload["source"] == "reddit"

    def test_source_id_matches(self):
        payload = reddit_post_to_signal_payload(self.SAMPLE_POST)
        assert payload["source_id"] == "1qf1br7"

    def test_source_url_uses_old_reddit(self):
        payload = reddit_post_to_signal_payload(self.SAMPLE_POST)
        assert payload["source_url"].startswith("https://old.reddit.com/r/")

    def test_analysis_fields_empty(self):
        """LLM-enriched fields should be empty — analysis worker fills them later."""
        payload = reddit_post_to_signal_payload(self.SAMPLE_POST)
        assert payload["pain_points"] == []
        assert payload["buying_triggers"] == []
        assert payload["sentiment"] is None
        assert payload["urgency_score"] is None

    def test_comments_included(self):
        comments = [
            {"author": "helper", "text": "Try Xero", "score": 12, "posted_ago": "1h ago"},
        ]
        payload = reddit_post_to_signal_payload(self.SAMPLE_POST, comments=comments)
        assert len(payload["comments"]) == 1
        assert payload["comments"][0]["text"] == "Try Xero"

    def test_deleted_author_has_no_profile_url(self):
        post = {**self.SAMPLE_POST, "author": "[deleted]"}
        payload = reddit_post_to_signal_payload(post)
        assert payload["author_profile_url"] is None


class TestComputePostedAgo:
    def test_minutes(self):
        result = _compute_posted_ago(time.time() - 300)
        assert result == "5m ago"

    def test_hours(self):
        result = _compute_posted_ago(time.time() - 7200)
        assert result == "2h ago"

    def test_days(self):
        result = _compute_posted_ago(time.time() - 259200)
        assert result == "3d ago"

    def test_just_now(self):
        result = _compute_posted_ago(time.time() + 100)
        assert result == "just now"


class TestDedup:
    def test_overlapping_source_ids_deduped(self):
        """Simulate the merge logic used in growth.py."""
        batch_a = [
            {"source_id": "abc", "title": "Post A"},
            {"source_id": "def", "title": "Post B"},
        ]
        batch_b = [
            {"source_id": "abc", "title": "Post A duplicate"},
            {"source_id": "ghi", "title": "Post C"},
        ]
        seen: set[str] = set()
        merged = []
        for batch in [batch_a, batch_b]:
            for signal in batch:
                sid = signal.get("source_id")
                if sid and sid in seen:
                    continue
                if sid:
                    seen.add(sid)
                merged.append(signal)
        assert len(merged) == 3
        assert {s["source_id"] for s in merged} == {"abc", "def", "ghi"}


class TestExtractRedditSourceIdFromUrl:
    def test_standard_url(self):
        url = "https://reddit.com/r/accounting/comments/abc123/some_title/"
        assert extract_reddit_source_id_from_url(url) == "abc123"

    def test_old_reddit_url(self):
        url = "https://old.reddit.com/r/smallbusiness/comments/xyz789/title_here/"
        assert extract_reddit_source_id_from_url(url) == "xyz789"

    def test_no_match(self):
        assert extract_reddit_source_id_from_url("https://example.com") is None

    def test_none_input(self):
        assert extract_reddit_source_id_from_url(None) is None

    def test_empty_string(self):
        assert extract_reddit_source_id_from_url("") is None
