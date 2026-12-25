"""Days the stock markets close, and today's important US economic news from ForexFactory."""

import json
import logging
import threading
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from portfolio_tracker import cache

logger = logging.getLogger(__name__)

# Updated hourly. Asking more than about twice in 5 minutes is refused.
CALENDAR = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
TTL_SECONDS = 60 * 60
RETRY_SECONDS = 5 * 60
DAYS_AHEAD = 3  # so a Friday already warns about Monday

ZONES = {"US": ZoneInfo("America/New_York"), "Singapore": ZoneInfo("Asia/Singapore")}
# shortcut: Singapore's dates end in 2027 and the US ones in 2028. Add Singapore's next year each June, when MOM announces it.
# Weekend dates are left out. https://www.nyse.com/markets/hours-calendars and https://www.mom.gov.sg/employment-practices/public-holidays
CLOSED = {
    "US": {
        "2026-12-25": "Christmas Day",
        "2027-01-01": "New Year's Day",
        "2027-01-18": "Martin Luther King Jr. Day",
        "2027-02-15": "Washington's Birthday",
        "2027-03-26": "Good Friday",
        "2027-05-31": "Memorial Day",
        "2027-06-18": "Juneteenth",
        "2027-07-05": "Independence Day",
        "2027-09-06": "Labor Day",
        "2027-11-25": "Thanksgiving",
        "2027-12-24": "Christmas Day",
        "2028-01-17": "Martin Luther King Jr. Day",
        "2028-02-21": "Washington's Birthday",
        "2028-04-14": "Good Friday",
        "2028-05-29": "Memorial Day",
        "2028-06-19": "Juneteenth",
        "2028-07-04": "Independence Day",
        "2028-09-04": "Labor Day",
        "2028-11-23": "Thanksgiving",
        "2028-12-25": "Christmas Day",
    },
    "Singapore": {
        "2026-12-25": "Christmas Day",
        "2027-01-01": "New Year's Day",
        "2027-02-08": "Chinese New Year",
        "2027-03-10": "Hari Raya Puasa",
        "2027-03-26": "Good Friday",
        "2027-05-17": "Hari Raya Haji",
        "2027-05-20": "Vesak Day",
        "2027-08-09": "National Day",
        "2027-10-28": "Deepavali",
    },
}
# The US market shuts at 1 p.m. on these. shortcut: Singapore's half days aren't here; add them once SGX's dates are checked.
EARLY = {
    "2027-11-26": "the day after Thanksgiving",
    "2028-07-03": "the day before Independence Day",
    "2028-11-24": "the day after Thanksgiving",
}

_lock = threading.Lock()


def _fetch() -> list[dict[str, str]] | None:
    try:
        with urlopen(Request(CALENDAR, headers={"User-Agent": "Mozilla/5.0"}), timeout=10) as r:  # a fixed https URL
            rows = json.load(r)
        return [
            {
                "title": str(e["title"]),
                "at": datetime.fromisoformat(e["date"]).astimezone(UTC).isoformat(),
                "forecast": str(e["forecast"]),
                "previous": str(e["previous"]),
            }
            for e in rows
            if e["country"] == "USD" and e["impact"] == "High"
        ]
    except Exception as e:  # the site is down, or refused us with a web page
        logger.warning("ForexFactory calendar failed: %r", e)
        return None


def get_news(now: datetime) -> list[dict[str, str]]:
    """Important US releases and speeches from an hour ago to a day ahead."""
    key = "forexfactory:v1"
    with _lock:
        entry = cache.load([key]).get(key)
        rows = entry.value if entry else None
        if entry is None or not entry.fresh:
            fetched = _fetch()
            rows = rows if fetched is None else fetched  # an empty list is a quiet week, not a failure
            cache.save(key, rows, RETRY_SECONDS if fetched is None else TTL_SECONDS)
    soon = now - timedelta(hours=1), now + timedelta(days=1)
    return [e for e in rows or [] if soon[0] <= datetime.fromisoformat(e["at"]) <= soon[1]]


def get_closures(markets: set[str], now: datetime) -> list[dict[str, Any]]:
    """Days these markets are shut, or shut early, from today to a few days ahead."""
    out: list[dict[str, Any]] = []
    for market in sorted(markets, reverse=True):
        today = now.astimezone(ZONES[market]).date()
        for ahead in range(DAYS_AHEAD + 1):
            day = today + timedelta(days=ahead)
            found = {"market": market, "date": day.isoformat(), "today": ahead == 0, "early": None, "reopens": None}
            if name := CLOSED[market].get(day.isoformat()):
                out.append({**found, "name": name, "reopens": _next_open(market, day).isoformat()})
            elif market == "US" and (name := EARLY.get(day.isoformat())):
                shuts = datetime(day.year, day.month, day.day, 13, tzinfo=ZONES[market])
                if now < shuts:
                    out.append({**found, "name": name, "early": shuts.astimezone(UTC).isoformat()})
    return out


def _next_open(market: str, day: date) -> date:
    day += timedelta(days=1)
    while day.weekday() >= 5 or day.isoformat() in CLOSED[market]:
        day += timedelta(days=1)
    return day


def markets_of(symbols: list[str]) -> set[str]:
    """Where these stocks trade. The US for someone who holds none."""
    found = {"Singapore" if s.endswith(".SI") else "US" for s in symbols if s.endswith(".SI") or "." not in s}
    return found if symbols else {"US"}
