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
