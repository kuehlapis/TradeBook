"""What people say about a stock on Bluesky, whose search is open to everyone. Only the ticker is sent, never who is asking."""

import json
import logging
import re
import threading
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from portfolio_tracker import cache

logger = logging.getLogger(__name__)

SEARCH = "https://api.bsky.app/xrpc/app.bsky.feed.searchPosts"
TTL_SECONDS = 15 * 60
RETRY_SECONDS = 60
MAX_POSTS = 10
MAX_DAYS = 30
MIN_REACTIONS = 2  # most automated posts get none
MAX_TICKERS = 5  # more than this is usually an advert or a list
CASHTAGS = {"^GSPC": "SPX", "^DJI": "DJIA"}  # where people write something other than Yahoo's symbol

_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)


def _cashtag(symbol: str) -> str:
    return "$" + CASHTAGS.get(symbol, symbol.lstrip("^").replace("-", ".")).upper()  # Yahoo's BRK-B is written $BRK.B


def _search(tag: str, sort: str) -> list[dict[str, Any]]:
    since = (datetime.now(UTC) - timedelta(days=MAX_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    query = urlencode({"q": tag, "sort": sort, "lang": "en", "limit": 100, "since": since})
    with urlopen(Request(f"{SEARCH}?{query}", headers={"User-Agent": "stock-discussion/1.0"}), timeout=8) as answer:
        return cast(list[dict[str, Any]], json.load(answer)["posts"])


def _keep(post: dict[str, Any], tag: str) -> dict[str, Any] | None:
    author, record = post["author"], post["record"]
    text = record.get("text", "").strip()
    # Any label means trouble (spam, sexual, ...), or on an author that they don't want to be shown to people without an account.
    if post.get("labels") or author.get("labels"):
        return None
    # Bluesky's search ignores the $, so $KO also finds "Ko-fi".
    if not re.search(rf"(?<!\w){re.escape(tag)}(?![\w.]*\w)", text, re.IGNORECASE):
        return None
    if len(set(re.findall(r"\$[A-Za-z]{1,6}\b", text))) > MAX_TICKERS:
        return None
    reactions = post.get("likeCount", 0) + post.get("replyCount", 0) + post.get("repostCount", 0)
    address = re.fullmatch(r"at://(did:[a-z]+:[\w.:%-]+)/app\.bsky\.feed\.post/(\w+)", post["uri"])
    if reactions < MIN_REACTIONS or not address:
        return None
    return {
        "author": author.get("displayName") or author["handle"],
        "handle": author["handle"],
        "text": text,
        "at": post["indexedAt"],  # when Bluesky received it: the author can put any date on the post itself
        "likes": post.get("likeCount", 0),
        "replies": post.get("replyCount", 0),
        "url": f"https://bsky.app/profile/{address[1]}/post/{address[2]}",
    }


def _fetch(symbol: str) -> list[dict[str, Any]]:
    tag = _cashtag(symbol)
    posts: dict[str, dict[str, Any]] = {}
    for sort in ("top", "latest"):
        for post in _search(tag, sort):
            kept = _keep(post, tag)
            if kept:
                posts.setdefault(kept["handle"], kept)  # one each, so nobody fills the list
    return sorted(posts.values(), key=lambda p: p["at"], reverse=True)[:MAX_POSTS]


def get_discussion(symbol: str) -> dict[str, Any]:
    """For a known symbol only: it becomes part of a cache key."""
    key = f"discussion:v1:{symbol}"
    with _locks[key]:
        entry = cache.load([key]).get(key)
        if entry and entry.fresh:
            return cast(dict[str, Any], entry.value)
        try:
            data = {"posts": _fetch(symbol), "failed": False}
            cache.save(key, data, TTL_SECONDS)
        except Exception as e:  # Bluesky hiccup. Unlike prices, old posts aren't shown: they may have been deleted since
            logger.warning("Bluesky search failed for %s: %r", symbol, e)
            data = {"posts": [], "failed": True}
            cache.save(key, data, RETRY_SECONDS)
        return data
