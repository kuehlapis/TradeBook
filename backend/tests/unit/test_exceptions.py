from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from portfolio_tracker.api import create_app
from portfolio_tracker.portfolio.engine import PortfolioEngine
from portfolio_tracker.portfolio.models import Dividend, PortfolioError, Side, Split, Trade

TS = datetime(2026, 1, 1, tzinfo=UTC)
NAIVE = datetime(2026, 1, 1)


def make(kind: str, ts: datetime, number: D) -> None:
    if kind == "split":
        Split(id="1", ts=ts, symbol="X", ratio=number)
    elif kind == "dividend":
        Dividend(id="1", ts=ts, account="main", symbol="X", amount=number, currency="USD")
    else:
        values = {"quantity": D(1), "price": D(1), "fee": D(0), kind: number}
        Trade(id="1", ts=ts, account="main", symbol="X", side=Side.BUY, currency="USD", **values)


@pytest.mark.parametrize("kind", ["quantity", "price", "fee", "split", "dividend"])
def test_bad_time_and_numbers_rejected(kind: str) -> None:
    with pytest.raises(PortfolioError, match="timezone"):
        make(kind, NAIVE, D(1))
    for bad in ("NaN", "Infinity"):
        with pytest.raises(PortfolioError, match="finite"):
            make(kind, TS, D(bad))


def test_unknown_event_rejected() -> None:
    with pytest.raises(TypeError, match="Unknown event"):
        PortfolioEngine().apply("oops")  # type: ignore[arg-type]


def test_missing_or_placeholder_settings_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PT_DATABASE_URL", raising=False)
    monkeypatch.delenv("PT_SESSION_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="PT_DATABASE_URL"):
        create_app()
    for secret in (None, "change-me"):
        with pytest.raises(RuntimeError, match="PT_SESSION_SECRET"):
            create_app("postgresql+psycopg://x", secret)
