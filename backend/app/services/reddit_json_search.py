"""Reddit JSON API + Arctic Shift search for Growth demand radar.

Primary search path: Reddit's public .json endpoints (no auth required).
Historical backfill: Arctic Shift API for posts beyond Reddit's native limit.
Browser-use is demoted to fallback only (handled in the caller).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

REDDIT_USER_AGENT = "stimulir-console/1.0 (demand-radar; +https://stimulir.com)"
REDDIT_BASE = "https://old.reddit.com"
ARCTIC_SHIFT_BASE = "https://arctic-shift.photon-reddit.com/api"

# Rate limiting: Reddit allows ~60 req/min unauthenticated.
# We stay at 50/min with a 10-connection concurrency cap.
_MAX_CONCURRENT = 10
_MAX_REQUESTS_PER_MINUTE = 50
_WINDOW_SECONDS = 60


class RedditRateLimiter:
    """Asyncio-safe sliding-window rate limiter for Reddit API."""

    def __init__(
        self,
        max_per_window: int = _MAX_REQUESTS_PER_MINUTE,
        window_seconds: int = _WINDOW_SECONDS,
        max_concurrent: int = _MAX_CONCURRENT,
    ):
        self._timestamps: list[float] = []
        self._lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._max = max_per_window
        self._window = window_seconds

    async def acquire(self) -> None:
        await self._semaphore.acquire()
        async with self._lock:
            now = time.monotonic()
            self._timestamps = [t for t in self._timestamps if now - t < self._window]
            if len(self._timestamps) >= self._max:
                sleep_for = self._window - (now - self._timestamps[0]) + 0.1
                if sleep_for > 0:
                    await asyncio.sleep(sleep_for)
            self._timestamps.append(time.monotonic())

    def release(self) -> None:
        self._semaphore.release()


_rate_limiter = RedditRateLimiter()


def _compute_posted_ago(created_utc: float) -> str:
    """Convert a Unix timestamp to a human-readable relative time string."""
    diff = time.time() - created_utc
    if diff < 0:
        return "just now"
    if diff < 3600:
        minutes = max(1, int(diff / 60))
        return f"{minutes}m ago"
    if diff < 86400:
        hours = int(diff / 3600)
        return f"{hours}h ago"
    days = int(diff / 86400)
    return f"{days}d ago"


def reddit_post_to_signal_payload(
    post: Dict[str, Any],
    comments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Normalize a Reddit JSON API post into a DemandSignal-compatible dict.

    Fields that require LLM analysis (pain_points, buying_triggers, sentiment,
    urgency_score) are left empty — the analysis worker fills them after storage.
    """
    post_id = str(post.get("id") or "").strip()
    permalink = str(post.get("permalink") or "").strip()
    created_utc = float(post.get("created_utc") or 0)

    return {
        "source": "reddit",
        "source_id": post_id,
        "source_url": f"{REDDIT_BASE}{permalink}" if permalink else None,
        "title": str(post.get("title") or "").strip(),
        "content": str(post.get("selftext") or "").strip(),
        "author": str(post.get("author") or "").strip() or None,
        "author_profile_url": (
            f"https://reddit.com/user/{post['author']}"
            if post.get("author") and post["author"] != "[deleted]"
            else None
        ),
        "score": int(post.get("score") or 0),
        "num_comments": int(post.get("num_comments") or 0),
        "posted_ago": _compute_posted_ago(created_utc) if created_utc else None,
        "comments": comments or [],
        "captured_at": (
            datetime.fromtimestamp(created_utc, tz=timezone.utc).isoformat()
            if created_utc
            else None
        ),
        # Left empty — analysis worker enriches these after storage.
        "pain_points": [],
        "buying_triggers": [],
        "sentiment": None,
        "urgency_score": None,
    }


def _normalize_comment(comment: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a Reddit JSON comment into the standard comment dict."""
    created_utc = float(comment.get("created_utc") or 0)
    return {
        "author": str(comment.get("author") or "anonymous").strip(),
        "text": str(comment.get("body") or "").strip(),
        "score": int(comment.get("score") or 0),
        "posted_ago": _compute_posted_ago(created_utc) if created_utc else None,
    }


# ---------------------------------------------------------------------------
# Reddit JSON API
# ---------------------------------------------------------------------------


async def search_subreddit_json(
    subreddit: str,
    keyword: str,
    *,
    sort: str = "new",
    time_filter: str = "week",
    limit: int = 25,
) -> List[Dict[str, Any]]:
    """Search a subreddit via Reddit's public .json endpoint.

    Returns a list of raw post data dicts (from ``data.children[].data``).
    """
    url = (
        f"{REDDIT_BASE}/r/{subreddit}/search.json"
        f"?q={keyword}&restrict_sr=1&sort={sort}&t={time_filter}&limit={limit}"
    )
    await _rate_limiter.acquire()
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url, headers={"User-Agent": REDDIT_USER_AGENT})

            if resp.status_code == 429:
                retry_after = float(resp.headers.get("Retry-After", "5"))
                logger.warning("Reddit 429, retrying after %.1fs", retry_after)
                await asyncio.sleep(min(retry_after, 30))
                resp = await client.get(url, headers={"User-Agent": REDDIT_USER_AGENT})

            if resp.status_code != 200:
                logger.warning("Reddit search returned %d for r/%s q=%s", resp.status_code, subreddit, keyword)
                return []

            data = resp.json()
            children = data.get("data", {}).get("children", [])
            return [child["data"] for child in children if isinstance(child, dict) and "data" in child]
    except Exception as exc:
        logger.error("Reddit JSON search failed for r/%s: %s", subreddit, exc)
        return []
    finally:
        _rate_limiter.release()


async def fetch_post_comments_json(
    post_id: str,
    subreddit: str,
    *,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """Fetch top-level comments for a Reddit post via the .json endpoint."""
    url = f"{REDDIT_BASE}/r/{subreddit}/comments/{post_id}.json?limit={limit}&sort=top"
    await _rate_limiter.acquire()
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url, headers={"User-Agent": REDDIT_USER_AGENT})
            if resp.status_code != 200:
                return []
            listings = resp.json()
            if not isinstance(listings, list) or len(listings) < 2:
                return []
            comment_children = listings[1].get("data", {}).get("children", [])
            comments = []
            for child in comment_children:
                if not isinstance(child, dict):
                    continue
                if child.get("kind") != "t1":
                    continue
                cdata = child.get("data", {})
                body = str(cdata.get("body") or "").strip()
                if body and cdata.get("author") != "[deleted]":
                    comments.append(_normalize_comment(cdata))
            return comments
    except Exception as exc:
        logger.error("Reddit comments fetch failed for %s: %s", post_id, exc)
        return []
    finally:
        _rate_limiter.release()


# ---------------------------------------------------------------------------
# Arctic Shift (historical backfill)
# ---------------------------------------------------------------------------


async def search_arctic_shift(
    subreddit: str,
    keyword: str,
    *,
    limit: int = 25,
) -> List[Dict[str, Any]]:
    """Search Arctic Shift for historical Reddit posts.

    Returns raw post dicts with the same field names as Reddit's JSON API
    (id, title, selftext, author, score, num_comments, created_utc, permalink).
    """
    url = (
        f"{ARCTIC_SHIFT_BASE}/posts/search"
        f"?q={keyword}&subreddit={subreddit}&limit={limit}&sort=created_utc:desc"
    )
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url, headers={"User-Agent": REDDIT_USER_AGENT})
            if resp.status_code != 200:
                logger.warning("Arctic Shift returned %d for r/%s", resp.status_code, subreddit)
                return []
            body = resp.json()
            posts = body.get("data", [])
            if not isinstance(posts, list):
                return []
            # Normalize field names to match Reddit JSON API conventions.
            normalized = []
            for post in posts:
                if not isinstance(post, dict):
                    continue
                normalized.append({
                    "id": str(post.get("id") or "").strip(),
                    "title": str(post.get("title") or "").strip(),
                    "selftext": str(post.get("selftext") or post.get("body") or "").strip(),
                    "author": str(post.get("author") or "").strip(),
                    "score": int(post.get("score") or 0),
                    "num_comments": int(post.get("num_comments") or 0),
                    "created_utc": float(post.get("created_utc") or 0),
                    "permalink": str(
                        post.get("permalink")
                        or f"/r/{subreddit}/comments/{post.get('id', '')}/"
                    ).strip(),
                })
            return normalized
    except Exception as exc:
        logger.error("Arctic Shift search failed for r/%s: %s", subreddit, exc)
        return []


# ---------------------------------------------------------------------------
# Exa URL helpers
# ---------------------------------------------------------------------------

_REDDIT_COMMENT_ID_RE = re.compile(r"/comments/([a-z0-9]+)/")


def extract_reddit_source_id_from_url(url: str) -> Optional[str]:
    """Extract a Reddit post ID from a URL like .../comments/abc123/..."""
    match = _REDDIT_COMMENT_ID_RE.search(url or "")
    return match.group(1) if match else None


# ---------------------------------------------------------------------------
# Multi-source orchestrator
# ---------------------------------------------------------------------------


async def reddit_multi_source_search(
    subreddit: str,
    keyword: str,
    *,
    sort: str = "new",
    time_filter: str = "week",
    fetch_comments_for_top_n: int = 5,
) -> List[Dict[str, Any]]:
    """Search Reddit via JSON API with Arctic Shift backfill.

    Returns DemandSignal-compatible payload dicts.
    """
    # 1. Primary: Reddit JSON API
    posts = await search_subreddit_json(
        subreddit, keyword, sort=sort, time_filter=time_filter, limit=25,
    )

    # 2. Backfill: Arctic Shift if JSON API returned few results
    if len(posts) < 5:
        arctic_posts = await search_arctic_shift(subreddit, keyword, limit=25)
        seen_ids = {str(p.get("id", "")) for p in posts}
        for ap in arctic_posts:
            if str(ap.get("id", "")) not in seen_ids:
                posts.append(ap)
                seen_ids.add(str(ap.get("id", "")))

    if not posts:
        return []

    # 3. Fetch comments for top N posts (by score) concurrently
    sorted_posts = sorted(posts, key=lambda p: int(p.get("score") or 0), reverse=True)
    top_posts = sorted_posts[:fetch_comments_for_top_n]
    comment_coros = [
        fetch_post_comments_json(
            str(p.get("id", "")),
            subreddit,
        )
        for p in top_posts
    ]
    comment_results = await asyncio.gather(*comment_coros, return_exceptions=True)
    comments_by_id: Dict[str, List[Dict[str, Any]]] = {}
    for post, result in zip(top_posts, comment_results):
        pid = str(post.get("id", ""))
        if isinstance(result, list):
            comments_by_id[pid] = result

    # 4. Build signal payloads
    payloads = []
    for post in posts:
        pid = str(post.get("id", ""))
        payloads.append(
            reddit_post_to_signal_payload(post, comments=comments_by_id.get(pid))
        )

    return payloads
