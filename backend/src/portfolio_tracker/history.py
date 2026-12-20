"""Each stock's key past prices, dividends and splits from Yahoo Finance."""

import logging
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import yfinance as yf

from portfolio_tracker import cache
from portfolio_tracker.portfolio.performance import History

logger = logging.getLogger(__name__)

# shortcut: for up to this long after a market opens, the day's figures still compare with the close before last.
TTL_SECONDS = 5 * 60
RETRY_SECONDS = 60

_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)


def _text(value: float) -> str:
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


def _get(symbol: str) -> History | None:
    key = f"history:v1:{symbol}"
    with _locks[symbol]:  # the positions and dividends requests arrive together: one fetches, the other waits
        entry = cache.load([key]).get(key)
        value = entry.value if entry else None
        if entry is None or not entry.fresh:
            fetched = _fetch(symbol)
            value = fetched or value
            cache.save(key, value, TTL_SECONDS if fetched else RETRY_SECONDS)
    return _parse(value) if value else None


def get_histories(symbols: set[str]) -> dict[str, History | None]:
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(symbols, pool.map(_get, symbols), strict=True))
