from datetime import UTC, datetime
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
    news = [n["symbol"] for n in market.get_news(["BUSY", "QUIET", "SLOW"])]
    assert len(news) == market.MAX_NEWS
    assert {"QUIET", "SLOW"} < set(news)
    assert market.get_news([]) == []


def test_only_stocks_funds_and_indices_can_be_found_or_added() -> None:
    assert [q["symbol"] for q in market.get_quotes(["^GDAXI", "BTC-USD", "AAPL"])] == ["^GDAXI", "AAPL"]
    assert market.search("nikkei") == [{"symbol": "^N225", "name": "Nikkei 225"}]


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
