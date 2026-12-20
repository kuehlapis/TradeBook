"""Public home page data from Yahoo Finance: a year of index closes and recent headlines. For display, never for money maths."""

import re
import threading
from calendar import timegm
from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from typing import Any, cast

import yfinance as yf

from portfolio_tracker import cache

Market = dict[str, list[dict[str, Any]]]

COMPANIES = 12  # the largest US-listed ones, picked by Yahoo's live ranking
ALWAYS = {"^IXIC": "Nasdaq", "^VIX": "VIX"}  # shown whatever the ranking says; the fear flag needs the VIX
KINDS = {"EQUITY", "ETF", "INDEX"}
NEWS_SYMBOLS = ("^GSPC", "^IXIC", "^HSI", "D05.SI")  # Yahoo has no headlines for ^STI, so DBS stands in for Singapore
MAX_NEWS = 9
TTL_SECONDS = 15 * 60
LIST_SECONDS = 24 * 60 * 60
RETRY_SECONDS = 60  # after a failure: anyone can open this page, so a Yahoo outage must not turn into a flood of calls

# What each candle size asks Yahoo for: how far back, Yahoo's name for the size, seconds it stays fresh.
CANDLES = {
    "5m": ("5d", "5m", 60),
    "15m": ("1mo", "15m", 5 * 60),
    "30m": ("1mo", "30m", 5 * 60),
    "1h": ("6mo", "60m", TTL_SECONDS),
    "1D": ("5y", "1d", TTL_SECONDS),
    "1W": ("10y", "1wk", TTL_SECONDS),
    "1M": ("max", "1mo", TTL_SECONDS),
}

_lock = threading.RLock()
_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)  # one per cache key, so a slow one blocks no other


def _clean(name: str) -> str:
    return re.split(r"\s{2,}|\s*\[", name.strip())[0]  # "DAX          P" and "S&P/ASX 200 [XJO]" carry exchange codes


def _largest() -> dict[str, str]:
    """The largest companies on the main US exchanges: symbol to name."""
    try:
        us = yf.EquityQuery("and", [yf.EquityQuery("eq", ["region", "us"]), yf.EquityQuery("is-in", ["exchange", "NMS", "NYQ"])])
        # Ask for more than needed: one company can have several shares, such as GOOG and GOOGL.
        rows = yf.screen(us, sortField="intradaymarketcap", sortAsc=False, size=COMPANIES * 2)["quotes"]
        names: dict[str, str] = {}
        for row in rows:
            name = _clean(row.get("displayName") or row.get("shortName") or row["symbol"])
            if name not in names.values():
                names[row["symbol"]] = name
        return dict(list(names.items())[:COMPANIES])
    except Exception:  # Yahoo hiccup
        return {}


def list_common() -> dict[str, str]:
    """What everyone sees: symbol to name."""
    with _lock:
        entry = cache.load(["common:v1"]).get("common:v1")
        if entry and entry.fresh:
            return cast(dict[str, str], entry.value)
        companies = _largest()
        names = {**companies, **ALWAYS} if companies or not entry else cast(dict[str, str], entry.value)  # an old list beats none
        cache.save("common:v1", names, LIST_SECONDS if companies else RETRY_SECONDS)
        return names


def _index(symbol: str) -> dict[str, Any] | None:
    try:
        ticker = yf.Ticker(symbol)
        closes = ticker.history(period="1y", interval="1d", auto_adjust=False)["Close"].dropna()
        points = [{"date": day.date().isoformat(), "close": round(float(close), 2)} for day, close in closes.items()]
        about = ticker.history_metadata
        if about.get("instrumentType") not in KINDS or len(points) < 2:
            return None
        return {"symbol": symbol, "name": _clean(about.get("shortName") or symbol), "points": points}
    except Exception:  # unknown symbol or Yahoo hiccup: leave this one out rather than fail the page
        return None


def _get_quote(symbol: str) -> dict[str, Any] | None:
    key = f"quote:v1:{symbol}"
    with _locks[key]:
        entry = cache.load([key]).get(key)
        if entry and entry.fresh:
            return cast(dict[str, Any] | None, entry.value)
        quote = _index(symbol)
        value = quote or (entry.value if entry else None)  # old figures beat none
        cache.save(key, value, TTL_SECONDS if quote else RETRY_SECONDS)
        return cast(dict[str, Any] | None, value)


def get_quotes(symbols: list[str]) -> list[dict[str, Any]]:
    """A year of closes for each. Any that Yahoo can't give right now are left out."""
    with ThreadPoolExecutor(max_workers=8) as pool:
        return [quote for quote in pool.map(_get_quote, symbols) if quote]


def search(text: str) -> list[dict[str, str]]:
    try:
        rows = yf.Lookup(text).get_all(count=50)  # futures and funds come mixed in, and are dropped here
        found = [
            {"symbol": str(symbol), "name": _clean(str(row["shortName"]))}
            for symbol, row in rows.iterrows()
            if str(row["quoteType"]).upper() in KINDS and isinstance(row["shortName"], str)
        ]
        return found[:10]
    except Exception:  # Yahoo hiccup
        return []


def _image(content: dict[str, Any]) -> str | None:
    """Yahoo's smallest copy of the story's picture, or None: many stories have no picture."""
    sizes = (content.get("thumbnail") or {}).get("resolutions") or []
    urls = [(r.get("width") or 0, r["url"]) for r in sizes if (r.get("url") or "").startswith("https://")]
    return min(urls)[1] if urls else None


def _fetch_headlines(symbol: str) -> list[dict[str, Any]]:
    out = []
    try:
        for item in yf.Ticker(symbol).news or []:
            c = item.get("content") or {}
            url = (c.get("canonicalUrl") or {}).get("url") or ""
            # https only: a link from outside must never be able to carry a javascript: address.
            if c.get("title") and c.get("pubDate") and url.startswith("https://"):
                source = (c.get("provider") or {}).get("displayName") or "Yahoo Finance"
                story = {"title": c["title"], "source": source, "url": url, "published": c["pubDate"], "image": _image(c)}
                out.append({**story, "symbol": symbol})
    except Exception:
        return []
    return sorted(out, key=lambda n: n["published"], reverse=True)


def _headlines(symbol: str) -> list[dict[str, Any]]:
    key = f"news:v2:{symbol}"
    with _locks[key]:
        entry = cache.load([key]).get(key)
        if entry and entry.fresh:
            return cast(list[dict[str, Any]], entry.value)
        news = _fetch_headlines(symbol)
        data = news or (entry.value if entry else [])
        cache.save(key, data, TTL_SECONDS if news else RETRY_SECONDS)
        return cast(list[dict[str, Any]], data)


def get_news(symbols: Sequence[str]) -> list[dict[str, Any]]:
    """The newest stories, with every symbol given a fair share so one busy stock can't fill the page."""
    if not symbols:
        return []
    with ThreadPoolExecutor(max_workers=8) as pool:
        batches = list(pool.map(_headlines, symbols))
    unique: dict[str, dict[str, Any]] = {}
    for turn in zip_longest(*batches):  # each symbol's newest, then each one's second newest, and so on
        for story in turn:
            if story and len(unique) < MAX_NEWS:
                unique.setdefault(story["url"], story)
    return sorted(unique.values(), key=lambda n: n["published"], reverse=True)


def get_market() -> Market:
    names = list_common()
    return {"indices": [{**i, "name": names[i["symbol"]]} for i in get_quotes(list(names))], "news": get_news(NEWS_SYMBOLS)}


def _fetch_candles(symbol: str, period: str, interval: str) -> list[dict[str, Any]]:
    try:
        rows = yf.Ticker(symbol).history(period=period, interval=interval)[["Open", "High", "Low", "Close", "Volume"]].dropna()
        return [
            {
                # The exchange's own clock time, stored as if it were UTC: charts then show local trading hours.
                "time": timegm(at.timetuple()),
                "open": round(float(o), 2),
                "high": round(float(h), 2),
                "low": round(float(low), 2),
                "close": round(float(c), 2),
                "volume": int(v),
            }
            for at, o, h, low, c, v in rows.itertuples()
        ]
    except Exception:  # Yahoo hiccup
        return []


def get_candles(symbol: str, size: str) -> list[dict[str, Any]]:
    """For a known symbol and size only: both become part of a cache key."""
    period, interval, ttl = CANDLES[size]
    key = f"candles:v2:{symbol}:{size}"
    with _locks[key]:
        entry = cache.load([key]).get(key)
        if entry and entry.fresh:
            return cast(list[dict[str, Any]], entry.value)
        candles = _fetch_candles(symbol, period, interval)
        data = candles or (entry.value if entry else [])  # an old chart beats an empty one
        cache.save(key, data, ttl if candles else RETRY_SECONDS)
        return cast(list[dict[str, Any]], data)
