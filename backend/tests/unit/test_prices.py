from decimal import Decimal as D
from typing import Any

import pytest

from portfolio_tracker import cache, prices


class FakeTicker:
    calls = 0

    def __init__(self, symbol: str) -> None:
        self.symbol = symbol

    @property
    def fast_info(self) -> dict[str, Any]:
        FakeTicker.calls += 1
        if self.symbol == "BOOM":
            raise KeyError("yahoo hiccup")
        return {"last_price": 0.1 + 0.2 if self.symbol == "AAPL" else None}


@pytest.fixture(autouse=True)
def fake_yahoo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prices.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(cache, "_local", {})
    monkeypatch.setattr(cache, "_redis", lambda: None)
    FakeTicker.calls = 0


def test_float_noise_removed_and_missing_is_none() -> None:
    assert prices.get_prices({"AAPL", "NOPE", "BOOM"}) == {"AAPL": D("0.3000"), "NOPE": None, "BOOM": None}


def test_cached_within_ttl() -> None:
    prices.get_prices({"AAPL"})
    prices.get_prices({"AAPL"})
    assert FakeTicker.calls == 1


def test_failures_not_cached() -> None:
    prices.get_prices({"NOPE"})
    prices.get_prices({"NOPE"})
    assert FakeTicker.calls == 2


def test_last_known_price_kept_when_refresh_fails() -> None:
    cache.save("price:BOOM", "12.5000", -1)  # already stale
    assert prices.get_prices({"BOOM"}) == {"BOOM": D("12.5000")}
    assert FakeTicker.calls == 1
