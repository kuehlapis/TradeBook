import io
import json
from datetime import UTC, date, datetime
from typing import Any

import pytest

from portfolio_tracker import cache, market_calendar


def test_closures_use_each_exchanges_own_day() -> None:
    friday = datetime(2026, 12, 25, 18, tzinfo=UTC)  # already Saturday in Singapore
    [us] = market_calendar.get_closures({"US", "Singapore"}, friday)
    assert (us["market"], us["name"], us["today"], us["reopens"]) == ("US", "Christmas Day", True, "2026-12-28")
    ahead = market_calendar.get_closures({"US", "Singapore"}, datetime(2027, 3, 24, 15, tzinfo=UTC))
    assert [(c["market"], c["name"], c["today"], c["reopens"]) for c in ahead] == [
        ("US", "Good Friday", False, "2027-03-29"),
        ("Singapore", "Good Friday", False, "2027-03-29"),
    ]


def test_early_close_shows_until_it_happens() -> None:
    day = datetime(2027, 11, 26, 17, 59, tzinfo=UTC)
    [c] = market_calendar.get_closures({"US"}, day)
    assert (c["early"], c["reopens"]) == ("2027-11-26T18:00:00+00:00", None)
    assert market_calendar.get_closures({"US"}, day.replace(hour=18, minute=0)) == []


def test_listed_days_are_weekdays() -> None:
    days = [d for listed in (*market_calendar.CLOSED.values(), market_calendar.EARLY) for d in listed]
    assert [d for d in days if date.fromisoformat(d).weekday() >= 5] == []


def test_markets_come_from_what_is_held() -> None:
    assert market_calendar.markets_of([]) == {"US"}
    assert market_calendar.markets_of(["D05.SI"]) == {"Singapore"}
    assert market_calendar.markets_of(["D05.SI", "KO"]) == {"US", "Singapore"}
    assert market_calendar.markets_of(["VOD.L"]) == set()


def test_only_important_us_news_of_the_next_day_and_survives_a_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    def event(title: str, at: str, country: str = "USD", impact: str = "High") -> dict[str, str]:
        return {"title": title, "country": country, "date": at, "impact": impact, "forecast": "0.2%", "previous": ""}

    rows = [
        event("PCE", "2026-12-23T08:30:00-05:00"),
        event("Later", "2026-12-26T08:30:00-05:00"),
        event("Minor", "2026-12-23T08:30:00-05:00", impact="Low"),
        event("Canada", "2026-12-23T08:30:00-05:00", country="CAD"),
    ]
    page = [json.dumps(rows).encode()]
    asked: list[Any] = []
    monkeypatch.setattr(market_calendar, "urlopen", lambda *a, **kw: asked.append(a) or io.BytesIO(page[0]))
    monkeypatch.setattr(cache, "_local", {})
    monkeypatch.setattr(cache, "_redis", lambda: None)
    now = datetime(2026, 12, 23, 1, tzinfo=UTC)
    expected = [{"title": "PCE", "at": "2026-12-23T13:30:00+00:00", "forecast": "0.2%", "previous": ""}]
    assert market_calendar.get_news(now) == market_calendar.get_news(now) == expected
    assert len(asked) == 1

    cache.save("forexfactory:v1", cache.load(["forexfactory:v1"])["forexfactory:v1"].value, -1)  # now stale
    page[0] = b"<html>Request Denied"
    assert market_calendar.get_news(now) == expected
