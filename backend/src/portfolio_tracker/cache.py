"""A cache for public market data, never for anyone's trades. Uses Redis when PT_REDIS_URL is set, else this process's memory."""

import json
import os
import time
from contextlib import suppress
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

KEEP_SECONDS = 24 * 60 * 60  # stale values stay this long, to show when Yahoo is down


@dataclass(frozen=True)
class Entry:
    value: Any
    fresh: bool


_local: dict[str, str] = {}
MAX_LOCAL = 500  # searches are keyed by what people type, so this must not grow forever


@lru_cache
def _redis() -> Redis | None:
    url = os.environ.get("PT_REDIS_URL")
    # Give up quickly: a slow cache must not be worse than no cache.
    return (
        Redis.from_url(url, decode_responses=True, socket_timeout=1, socket_connect_timeout=1, retry=Retry(NoBackoff(), 0))
        if url
        else None
    )


def load(keys: list[str]) -> dict[str, Entry]:
    """The entries that exist. A stale one is still returned, marked fresh=False."""
    if not keys:
        return {}
    raw: list[Any] = [_local.get(k) for k in keys]
    if client := _redis():
        with suppress(RedisError):  # Redis is down: use this process's own copy
            raw = list(client.mget(keys))
    now = time.time()
    out = {}
    for key, text in zip(keys, raw, strict=True):
        if text is not None:
            fresh_until, value = json.loads(text)
            if now < fresh_until + KEEP_SECONDS:
                out[key] = Entry(value, now < fresh_until)
    return out


def save(key: str, value: Any, fresh_seconds: int) -> None:
    text = json.dumps([time.time() + fresh_seconds, value])
    _local.pop(key, None)
    _local[key] = text
    with suppress(StopIteration, RuntimeError):  # another thread got there first
        while len(_local) > MAX_LOCAL:
            _local.pop(next(iter(_local)), None)  # the one saved longest ago
    if client := _redis():
        with suppress(RedisError):
            client.set(key, text, ex=fresh_seconds + KEEP_SECONDS)
