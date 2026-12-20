from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from portfolio_tracker.portfolio.models import PortfolioError, Side, Split, Trade

TS = datetime(2026, 1, 5, 14, 30, tzinfo=UTC)


def make(side: str = "BUY", qty: str = "10", price: str = "100", fee: str = "0") -> Trade:
    return Trade(
        id="t1",
        ts=TS,
        account="main",
        symbol="AAPL",
        side=Side(side),
        quantity=D(qty),
        price=D(price),
        fee=D(fee),
        currency="USD",
    )


def test_signed_quantity() -> None:
    assert make("BUY").signed_quantity == D(10)
    assert make("SELL").signed_quantity == D(-10)


@pytest.mark.parametrize(("qty", "price", "fee"), [("0", "1", "0"), ("-1", "1", "0"), ("1", "-1", "0"), ("1", "1", "-1")])
def test_rejects_invalid_values(qty: str, price: str, fee: str) -> None:
    with pytest.raises(PortfolioError):
        make(qty=qty, price=price, fee=fee)


def test_trade_is_immutable() -> None:
    t = make()
    with pytest.raises(AttributeError):
        t.price = D(1)  # type: ignore[misc]


def test_split_ratio_must_be_positive() -> None:
    with pytest.raises(PortfolioError):
        Split(id="s1", ts=TS, symbol="AAPL", ratio=D(0))


def test_decimal_is_exact() -> None:
    assert 0.1 + 0.2 != 0.3
    assert D("0.1") + D("0.2") == D("0.3")
