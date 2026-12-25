"""Each stock's key past prices, dividends and splits from Yahoo Finance."""

import json
import logging
import os
import threading
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode
from urllib.request import urlopen

import yfinance as yf

from portfolio_tracker import cache
from portfolio_tracker.portfolio.performance import Closes, History

logger = logging.getLogger(__name__)

# shortcut: for up to this long after a market opens, the day's figures still compare with the close before last.
TTL_SECONDS = 5 * 60
RETRY_SECONDS = 60
CLOSES_SECONDS = 60 * 60  # the page adds the latest price itself
# shortcut: a portfolio's chart starts at most this long ago; keep more if someone logs older trades.
CLOSES_DAYS = 3653

# The database's copy: (load, save). Used when Yahoo fails and the cache is empty, as after a restart.
Saved = tuple[Callable[[str], dict[str, Any] | None], Callable[[str, dict[str, Any]], None]]

_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)


def _text(value: float | Decimal) -> str:
    return str(round(float(value), 6))  # drops the float's binary noise


def _fetch(symbol: str) -> dict[str, Any] | None:
    try:
        ticker = yf.Ticker(symbol)
        # auto_adjust=False: otherwise old prices are lowered by every dividend since.
        rows = ticker.history(period="max", interval="1d", auto_adjust=False)
        closes = [(at.date(), close) for at, close in rows["Close"].dropna().items()]
        year = datetime.now(rows.index.tz).year
        before = [c for day, c in closes if day.year < year]
        found = {
            "timezone": str(rows.index.tz),
            "last_day": closes[-1][0].isoformat(),
            "previous_close": _text(closes[-2][1]) if len(closes) > 1 else None,
            "year": year,
            "year_end_close": _text(before[-1]) if before else None,
            "dividends": [(at.date().isoformat(), _text(v)) for at, v in rows["Dividends"].items() if v > 0],
            "splits": [(at.date().isoformat(), _text(v)) for at, v in rows["Stock Splits"].items() if v > 0],
            "ex_date": None,
            "pay_date": None,
        }
    except Exception as e:  # unknown symbol or Yahoo hiccup
        logger.warning("Yahoo history failed for %s: %r", symbol, e)
        return None
    with suppress(Exception):  # only the next dividend is lost without it
        calendar = ticker.calendar
        for key, name in (("ex_date", "Ex-Dividend Date"), ("pay_date", "Dividend Date")):
            found[key] = calendar[name].isoformat() if calendar.get(name) else None
    return found


def _alpha_vantage(symbol: str) -> dict[str, Any] | None:
    """The same history from Alpha Vantage, for when Yahoo fails. Needs ALPHAVANTAGE_API_KEY."""
    key = os.environ.get("ALPHAVANTAGE_API_KEY")
    if not key:
        return None

    def get(function: str) -> dict[str, Any]:
        url = "https://www.alphavantage.co/query?" + urlencode({"function": function, "symbol": symbol, "apikey": key})
        with urlopen(url, timeout=10) as r:  # a fixed https URL, never one a user typed
            found: dict[str, Any] = json.load(r)
            return found

    try:
        daily = get("TIME_SERIES_DAILY")
        splits = sorted((d["effective_date"], Decimal(d["split_factor"])) for d in get("SPLITS")["data"])
        paid = get("DIVIDENDS")["data"]
        meta, rows = daily["Meta Data"], daily["Time Series (Daily)"]  # a KeyError here is a bad symbol or the daily limit

        def later(day: str) -> Decimal:  # Alpha Vantage gives old values in old shares; Yahoo, and this app, use today's
            ratio = Decimal(1)
            for at, factor in splits:
                ratio *= factor if at > day else 1
            return ratio

        # shortcut: the free daily series is the last 100 days, so year_end_close is None until April; fine for a fallback.
        closes = sorted((day, Decimal(v["4. close"]) / later(day)) for day, v in rows.items())
        year = date.fromisoformat(closes[-1][0]).year
        before = [c for day, c in closes if int(day[:4]) < year]
        return {
            "timezone": {"US/Eastern": "America/New_York"}.get(meta["5. Time Zone"], meta["5. Time Zone"]),
            "last_day": closes[-1][0],
            "previous_close": _text(closes[-2][1]) if len(closes) > 1 else None,
            "year": year,
            "year_end_close": _text(before[-1]) if before else None,
            "dividends": sorted(
                (d["ex_dividend_date"], _text(Decimal(d["amount"]) / later(d["ex_dividend_date"])))
                for d in paid
                if d["ex_dividend_date"] not in (None, "None") and d["ex_dividend_date"] <= closes[-1][0]
            ),
            "splits": [(at, _text(factor)) for at, factor in splits],
            "ex_date": None,  # shortcut: no upcoming dividend from this source; only the next payment's date is missing
            "pay_date": None,
        }
    except Exception as e:  # unknown symbol, daily limit reached, or the site is down
        logger.warning("Alpha Vantage history failed for %s: %r", symbol, e)
        return None


def _parse(h: dict[str, Any]) -> History:
    def day(text: str | None) -> date | None:
        return date.fromisoformat(text) if text else None

    def number(text: str | None) -> Decimal | None:
        return Decimal(text) if text else None

    ex_date, pay_date = day(h["ex_date"]), day(h["pay_date"])
    return History(
        timezone=h["timezone"],
        last_day=date.fromisoformat(h["last_day"]),
        previous_close=number(h["previous_close"]),
        year=h["year"],
        year_end_close=number(h["year_end_close"]),
        dividends=tuple((date.fromisoformat(d), Decimal(v)) for d, v in h["dividends"]),
        splits=tuple((date.fromisoformat(d), Decimal(v)) for d, v in h["splits"]),
        ex_date=ex_date,
        pay_date=pay_date if ex_date and pay_date and pay_date >= ex_date else None,  # else it belongs to an older dividend
    )


def _get(symbol: str, saved: Saved | None = None) -> History | None:
    key = f"history:v1:{symbol}"
    with _locks[symbol]:  # the positions and dividends requests arrive together: one fetches, the other waits
        entry = cache.load([key]).get(key)
        value = entry.value if entry else None
        if entry is None or not entry.fresh:
            fetched = _fetch(symbol)
            try:
                if saved and not fetched and value is None:
                    value = saved[0](symbol)
                if not fetched and value is None:  # last resort: its free key allows 25 calls a day and this makes 3
                    fetched = _alpha_vantage(symbol)
                if saved and fetched:
                    saved[1](symbol, fetched)  # Yahoo's next good fetch replaces an Alpha Vantage copy
            except Exception as e:  # the saved copy is only a backup: never fail the request over it
                logger.warning("Saved history failed for %s: %r", symbol, e)
            value = fetched or value
            cache.save(key, value, TTL_SECONDS if fetched else RETRY_SECONDS)
    return _parse(value) if value else None


def get_histories(symbols: set[str], saved: Saved | None = None) -> dict[str, History | None]:
    # One read for all of them. Usually every stock is cached, and a read, lock and thread for each is slow with many users.
    cached = cache.load([f"history:v1:{s}" for s in symbols])
    found = {
        s: _parse(e.value) if e.value else None for s in symbols if (e := cached.get(f"history:v1:{s}")) is not None and e.fresh
    }
    if stale := symbols - found.keys():
        with ThreadPoolExecutor(max_workers=8) as pool:
            found.update(zip(stale, pool.map(lambda s: _get(s, saved), stale), strict=True))
    return found


def _fetch_closes(symbol: str) -> list[tuple[str, float]] | None:
    try:
        # "max", then cut: Yahoo refuses "10y" for a stock listed more recently than that.
        closes = yf.Ticker(symbol).history(period="max", interval="1d", auto_adjust=False)["Close"].dropna()
        since = date.today() - timedelta(days=CLOSES_DAYS)
        return [(at.date().isoformat(), round(float(close), 4)) for at, close in closes.items() if at.date() >= since] or None
    except Exception as e:  # unknown symbol or Yahoo hiccup
        logger.warning("Yahoo daily prices failed for %s: %r", symbol, e)
        return None


def _get_closes(symbol: str) -> Any:
    key = f"closes:v1:{symbol}"
    with _locks[key]:
        entry = cache.load([key]).get(key)
        if entry and entry.fresh:
            return entry.value
        fetched = _fetch_closes(symbol)
        value = fetched or (entry.value if entry else None)
        cache.save(key, value, CLOSES_SECONDS if fetched else RETRY_SECONDS)
        return value


def get_closes(symbols: set[str], day: date | None = None) -> dict[str, Closes | None]:
    """Each stock's daily closing prices, not lowered for dividends as the candles are. None if there are none.

    day: only the last two up to that day. Turning ten years of text into dates is slow on a small server.
    """
    cached = cache.load([f"closes:v1:{s}" for s in symbols])
    found = {s: e.value for s in symbols if (e := cached.get(f"closes:v1:{s}")) is not None and e.fresh}
    if stale := symbols - found.keys():
        with ThreadPoolExecutor(max_workers=8) as pool:
            found.update(zip(stale, pool.map(_get_closes, stale), strict=True))
    if day:
        for s, rows in found.items():
            end = bisect_right(rows or [], day.isoformat(), key=lambda row: str(row[0]))
            found[s] = rows and rows[max(0, end - 2) : end]
    return {s: [(date.fromisoformat(d), c) for d, c in rows] if rows else None for s, rows in found.items()}
