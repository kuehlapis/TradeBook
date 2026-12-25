from datetime import UTC, date, datetime
from decimal import Decimal as D
from typing import Any

import pandas as pd
import pytest

from portfolio_tracker import cache, history

YEAR = datetime.now(UTC).year


class FakeTicker:
    broken = False

    def __init__(self, symbol: str) -> None:
        pass

    def history(self, **kw: Any) -> pd.DataFrame:
        if self.broken:
            raise RuntimeError("yahoo hiccup")
        days = pd.DatetimeIndex([f"{YEAR - 1}-12-30", f"{YEAR}-01-02", f"{YEAR}-01-05", f"{YEAR}-01-06"], tz="Asia/Singapore")
        return pd.DataFrame(
            {"Close": [10.1 + 0.2, 11, 12, float("nan")], "Dividends": [0, 0.5, 0, 0], "Stock Splits": [0, 0, 2, 0]}, index=days
        )

    @property
    def calendar(self) -> dict[str, Any]:
        return {"Ex-Dividend Date": date(YEAR, 1, 2), "Dividend Date": date(YEAR - 1, 11, 1)}


def test_keeps_what_the_portfolio_needs_and_survives_yahoo_failing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(history.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(cache, "_local", {})
    monkeypatch.setattr(cache, "_redis", lambda: None)
    h = history.get_histories({"D05.SI"})["D05.SI"]
    assert h is not None
    assert (h.last_day, h.previous_close, h.year_end_close) == (date(YEAR, 1, 5), D("11"), D("10.3"))  # no price yet on the 6th
    assert (h.dividends, h.splits) == (((date(YEAR, 1, 2), D("0.5")),), ((date(YEAR, 1, 5), D("2")),))
    assert (h.ex_date, h.pay_date) == (date(YEAR, 1, 2), None)  # that pay date is from an older dividend

    cache.save("history:v1:D05.SI", cache.load(["history:v1:D05.SI"])["history:v1:D05.SI"].value, -1)  # now stale
    monkeypatch.setattr(FakeTicker, "broken", True)
    assert history.get_histories({"D05.SI", "NOPE"}) == {"D05.SI": h, "NOPE": None}


def test_cached_stocks_take_one_read_and_only_the_others_are_fetched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(history.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(cache, "_local", {})
    monkeypatch.setattr(cache, "_redis", lambda: None)
    first = history.get_histories({"A", "B"})
    reads: list[list[str]] = []
    load = cache.load
    monkeypatch.setattr(cache, "load", lambda keys: reads.append(keys) or load(keys))

    monkeypatch.setattr(FakeTicker, "broken", True)  # so any fetch would lose the answer
    assert history.get_histories({"A", "B"}) == first
    assert len(reads) == 1

    monkeypatch.setattr(FakeTicker, "broken", False)
    assert history.get_histories({"A", "B", "C"}) == {**first, "C": first["A"]}
    assert reads[2:] == [["history:v1:C"]]


def test_falls_back_to_the_saved_copy_when_yahoo_fails_and_the_cache_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(history.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(cache, "_redis", lambda: None)
    store: dict[str, Any] = {}
    saved = (store.get, store.__setitem__)
    monkeypatch.setattr(cache, "_local", {})
    h = history.get_histories({"D05.SI"}, saved)["D05.SI"]
    assert "D05.SI" in store  # a good fetch is saved

    monkeypatch.setattr(cache, "_local", {})  # as after a restart
    monkeypatch.setattr(FakeTicker, "broken", True)
    assert history.get_histories({"D05.SI", "NOPE"}, saved) == {"D05.SI": h, "NOPE": None}


def test_a_broken_saved_copy_never_fails_the_request(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(*_: Any) -> None:
        raise RuntimeError("database down")

    monkeypatch.setattr(history.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(cache, "_local", {})
    monkeypatch.setattr(cache, "_redis", lambda: None)
    assert history.get_histories({"D05.SI"}, (down, down))["D05.SI"] is not None


ALPHA = {
    "TIME_SERIES_DAILY": {
        "Meta Data": {"5. Time Zone": "US/Eastern"},
        "Time Series (Daily)": {
            "2024-06-06": {"4. close": "1200"},
            "2024-06-07": {"4. close": "1210"},
            "2024-06-10": {"4. close": "121.5"},
        },
    },
    "SPLITS": {"data": [{"effective_date": "2024-06-10", "split_factor": "10.0000"}]},
    "DIVIDENDS": {
        "data": [{"ex_dividend_date": "2024-06-07", "amount": "0.1"}, {"ex_dividend_date": "2099-01-01", "amount": "1"}]
    },
}


def test_alpha_vantage_is_the_last_resort_and_gives_values_in_todays_shares(monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import json
    from urllib.parse import parse_qs, urlparse

    calls: list[str] = []

    def fake_urlopen(url: str, timeout: int) -> io.BytesIO:
        function = parse_qs(urlparse(url).query)["function"][0]
        calls.append(function)
        return io.BytesIO(json.dumps(ALPHA[function]).encode())

    monkeypatch.setattr(history.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(FakeTicker, "broken", True)
    monkeypatch.setattr(history, "urlopen", fake_urlopen)
    monkeypatch.setattr(cache, "_local", {})
    monkeypatch.setattr(cache, "_redis", lambda: None)
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY", raising=False)
    assert history.get_histories({"NVDA"})["NVDA"] is None and calls == []  # no key, no calls

    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "test")
    monkeypatch.setattr(cache, "_local", {})  # forget the miss
    store: dict[str, Any] = {}
    h = history.get_histories({"NVDA"}, (store.get, store.__setitem__))["NVDA"]
    assert h is not None and "NVDA" in store  # saved, so the next failure needs no more calls
    assert (h.timezone, h.last_day, h.previous_close) == ("America/New_York", date(2024, 6, 10), D("121"))  # 1210 / 10
    assert (h.splits, h.dividends) == (((date(2024, 6, 10), D("10")),), ((date(2024, 6, 7), D("0.01")),))

    monkeypatch.setattr(cache, "_local", {})
    calls.clear()
    assert history.get_histories({"NVDA"}, (store.get, store.__setitem__))["NVDA"] == h and calls == []


def test_daily_closes_are_cached_and_survive_yahoo_failing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(history.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(cache, "_local", {})
    monkeypatch.setattr(cache, "_redis", lambda: None)
    first = history.get_closes({"KO"})
    assert first == {"KO": [(date(YEAR - 1, 12, 30), 10.3), (date(YEAR, 1, 2), 11), (date(YEAR, 1, 5), 12)]}
    key = "closes:v1:KO"
    cache.save(key, cache.load([key])[key].value, -1)  # now stale
    monkeypatch.setattr(FakeTicker, "broken", True)
    assert history.get_closes({"KO", "NOPE"}) == {**first, "NOPE": None}
    rows = first["KO"] or []
    assert len(rows) >= 2
    for day, _ in rows:
        assert history.get_closes({"KO", "NOPE"}, day) == {"KO": [r for r in rows if r[0] <= day][-2:], "NOPE": None}
    assert history.get_closes({"KO"}, date(1990, 1, 1)) == {"KO": None}
