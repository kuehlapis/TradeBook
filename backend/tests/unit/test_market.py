from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
import pytest

from portfolio_tracker import cache, market


class Closes(dict[datetime, float]):
    def dropna(self) -> "Closes":
        return self


def story(title: str, url: str, published: str) -> dict[str, Any]:
    return {"content": {"title": title, "pubDate": published, "canonicalUrl": {"url": url}, "provider": {"displayName": "Wire"}}}


class FakeTicker:
    calls = 0
    down = False

    def __init__(self, symbol: str) -> None:
        self.symbol = symbol

    def history(self, **_: str) -> dict[str, Closes]:
        FakeTicker.calls += 1
        if FakeTicker.down or self.symbol == "^HSI":
            raise ConnectionError
        return {"Close": Closes({datetime(2026, 1, 1): 100.0, datetime(2026, 1, 2): 101.234})}

    @property
    def history_metadata(self) -> dict[str, str]:
        return {"shortName": f"{self.symbol}     P", "instrumentType": "CRYPTOCURRENCY" if self.symbol == "BTC-USD" else "INDEX"}

    @property
    def news(self) -> list[dict[str, Any]]:
        if FakeTicker.down:
            raise ConnectionError
        return [
            story("Old", "https://a.example/old", "2026-01-01T00:00:00Z"),
            story("New", "https://a.example/new", "2026-01-02T00:00:00Z"),
            story("Bad link", "javascript:alert(1)", "2026-01-03T00:00:00Z"),
            {"content": None},
        ]


def fake_screen(query: Any, **options: Any) -> dict[str, Any]:
    if FakeTicker.down:
        raise ConnectionError
    names = [("AAPL", "Apple"), ("GOOGL", "Alphabet"), ("GOOG", "Alphabet"), ("TSLA", None), ("LLY", "Eli Lilly")]
    return {"quotes": [{"symbol": s, "displayName": n, "shortName": "Tesla, Inc."} for s, n in names]}


class FakeLookup:
    def __init__(self, text: str) -> None:
        pass

    def get_all(self, count: int) -> pd.DataFrame:
        rows = [("NKD=F", "Nikkei Futures", "future"), ("^N225", "Nikkei 225", "index"), ("NSQRWXX", None, "equity")]
        return pd.DataFrame(rows, columns=["symbol", "shortName", "quoteType"]).set_index("symbol")


@pytest.fixture(autouse=True)
def fake_yahoo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(market.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(market.yf, "screen", fake_screen)
    monkeypatch.setattr(market.yf, "Lookup", FakeLookup)
    monkeypatch.setattr(market, "COMPANIES", 3)
    monkeypatch.setattr(cache, "_local", {})
    monkeypatch.setattr(cache, "_redis", lambda: None)
    FakeTicker.calls = 0
    FakeTicker.down = False


def test_yahoo_picks_the_companies_failed_ones_are_left_out_and_news_is_safe_unique_and_newest_first() -> None:
    data = market.get_market()
    names = [(i["symbol"], i["name"]) for i in data["indices"]]
    assert names == [("AAPL", "Apple"), ("GOOGL", "Alphabet"), ("TSLA", "Tesla, Inc."), ("^IXIC", "Nasdaq"), ("^VIX", "VIX")]
    assert data["indices"][0]["points"][1] == {"date": "2026-01-02", "close": 101.23}
    assert [n["title"] for n in data["news"]] == ["New", "Old"]


def test_cached_and_old_data_kept_when_yahoo_is_down() -> None:
    first = market.get_market()
    calls = FakeTicker.calls
    assert market.get_market() == first
    assert FakeTicker.calls == calls
    FakeTicker.down = True
    for key, entry in cache.load(list(cache._local)).items():
        cache.save(key, entry.value, -1)  # now stale
    assert market.get_market() == first
    assert FakeTicker.calls > calls


def test_a_busy_stock_does_not_crowd_out_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    def stories(symbol: str) -> list[dict[str, Any]]:
        many = 20 if symbol == "BUSY" else 1
        return [{"url": f"{symbol}{i}", "published": f"2026-01-{30 - i}", "symbol": symbol} for i in range(many)]

    monkeypatch.setattr(market, "_headlines", stories)
    news = market.get_news(["BUSY", "QUIET", "SLOW"], limit=9)
    assert len(news) == 9
    assert {n["symbols"][0] for n in news} == {"BUSY", "QUIET", "SLOW"}
    assert len(market.get_news(["BUSY", "QUIET", "SLOW"])) == 22


def test_one_story_about_two_stocks_is_listed_once_under_both(monkeypatch: pytest.MonkeyPatch) -> None:
    shared = {"url": "same", "published": "2026-01-01"}
    monkeypatch.setattr(market, "_headlines", lambda symbol: [shared])
    assert [n["symbols"] for n in market.get_news(["AAPL", "TSLA"])] == [["AAPL", "TSLA"]]
    assert "symbols" not in shared  # the cached copy is left alone
    assert market.get_news([]) == []


def test_only_stocks_funds_and_indices_can_be_found_or_added(monkeypatch: pytest.MonkeyPatch) -> None:
    assert [q["symbol"] for q in market.get_quotes(["^GDAXI", "BTC-USD", "AAPL"])] == ["^GDAXI", "AAPL"]
    assert market.search("nikkei") == [{"symbol": "^N225", "name": "Nikkei 225"}]
    monkeypatch.setattr(market.yf, "Lookup", None)
    assert market.search(" Nikkei") != []  # remembered
    assert market.search("other") == []
    assert "search:v1:other" not in cache._local  # a failure is not


def test_memory_cache_stays_small(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cache, "MAX_LOCAL", 2)
    for key in ("a", "b", "a", "c"):
        cache.save(key, key, 60)
    assert list(cache._local) == ["a", "c"]


@pytest.mark.parametrize(
    ("thumbnail", "expected"),
    [
        (None, None),
        ({"resolutions": []}, None),
        ({"resolutions": [{"url": "http://a.example/x.jpg", "width": 170}]}, None),
        (
            {"resolutions": [{"url": "https://a.example/big", "width": 1200}, {"url": "https://a.example/small", "width": 170}]},
            "https://a.example/small",
        ),
    ],
)
def test_story_image_is_smallest_https_copy_or_none(thumbnail: dict[str, Any] | None, expected: str | None) -> None:
    assert market._image({"thumbnail": thumbnail}) == expected


def test_candles_use_exchange_time_skip_gaps_and_survive_yahoo_failing(monkeypatch: pytest.MonkeyPatch) -> None:
    times = pd.DatetimeIndex(["2026-01-02 09:00", "2026-01-02 09:05"], tz="Asia/Singapore")
    frame = pd.DataFrame(
        {"Open": [1.0, 2.0], "High": 3.0, "Low": 0.5, "Close": [2.005, float("nan")], "Volume": [7, 8]}, index=times
    )
    answers: list[Any] = [frame, ConnectionError()]
    asked = []

    def history(self: FakeTicker, **kw: str) -> Any:
        asked.append(kw)
        answer = answers[len(asked) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(FakeTicker, "history", history)
    first = market.get_candles("^STI", "5m")
    nine_am = int(datetime(2026, 1, 2, 9, tzinfo=UTC).timestamp())
    assert [(c["time"], c["open"], c["volume"]) for c in first] == [(nine_am, 1.0, 7)]
    assert market.get_candles("^STI", "5m") == first
    assert asked == [{"period": "5d", "interval": "5m"}]  # the second call came from the cache
    cache.save("candles:v2:^STI:5m", first, -1)  # now stale
    assert market.get_candles("^STI", "5m") == first
    assert len(asked) == 2


class FakeReports:
    down = False

    def __init__(self, symbol: str) -> None:
        if FakeReports.down:
            raise ConnectionError
        self.info = {
            "quoteType": "EQUITY",
            "exchangeTimezoneName": "Asia/Singapore",
            "financialCurrency": "SGD",
            "isEarningsDateEstimate": False,
        }
        quarters = {pd.Timestamp("2026-09-30"): [5.0, 2.0], pd.Timestamp("2025-06-30"): [None, None]}
        self.quarterly_income_stmt = pd.DataFrame(quarters, index=["Operating Revenue", "Net Income"])

    def get_earnings_dates(self, limit: int) -> pd.DataFrame:
        soon = pd.Timestamp.now("America/New_York").normalize() + timedelta(days=3, hours=17)
        reported = pd.to_datetime(["2026-11-04 17:00", "2026-08-05 16:00"]).tz_localize("America/New_York")
        columns = {
            "EPS Estimate": [0.9, 0.8, 1.02, None],
            "Reported EPS": [None, None, 0.98, 0.5],
            "Surprise(%)": [None, None, -4.18, None],
        }
        return pd.DataFrame(columns, index=[soon + timedelta(days=90), soon, *reported])


def test_earnings_use_the_exchanges_own_date_and_survive_an_outage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(market.yf, "Ticker", FakeReports)
    first = market.get_earnings("D05.SI")
    assert (first["next"]["expected"], first["next"]["estimated"]) == (0.8, False)  # the nearest of the two
    assert first["next"]["days"] >= 3
    assert first["past"][0]["at"].startswith("2026-11-05T06:00")  # still 4 November in New York
    assert (first["past"][0]["surprise"], first["past"][1]["expected"]) == (-4.18, None)
    assert first["quarters"] == [{"ended": "2026-09-30", "revenue": 5.0, "profit": 2.0}]

    monkeypatch.setattr(FakeReports, "down", True)
    cache.save("earnings:v1:D05.SI", cache.load(["earnings:v1:D05.SI"])["earnings:v1:D05.SI"].value, -1)
    assert market.get_earnings("D05.SI") == first
    assert market.get_earnings("NEW")["failed"]


def test_a_report_date_that_has_passed_is_not_shown_as_coming() -> None:
    old = {**market.NO_EARNINGS, "next": {"at": "2026-01-05T16:00:00-05:00", "expected": 1.0, "estimated": False}}
    cache.save("earnings:v1:AAPL", old, 60)
    assert market.get_earnings("AAPL")["next"] is None
