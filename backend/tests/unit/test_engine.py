import itertools
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from portfolio_tracker.portfolio.engine import PortfolioEngine
from portfolio_tracker.portfolio.models import Dividend, PortfolioError, Side, Split, Trade

T0 = datetime(2026, 1, 5, tzinfo=UTC)
_n = itertools.count(1)


def trade(side: str, qty: int, price: int, fee: int = 0, currency: str = "USD") -> Trade:
    n = next(_n)
    return Trade(
        id=f"t{n}",
        ts=T0 + timedelta(minutes=n),
        account="main",
        symbol="AAPL",
        side=Side(side),
        quantity=D(qty),
        price=D(price),
        fee=D(fee),
        currency=currency,
    )


def pos(e: PortfolioEngine):
    return e.positions[("main", "AAPL")]


def test_average_cost_partial_sell() -> None:
    e = PortfolioEngine.replay([trade("BUY", 10, 100, 1), trade("BUY", 10, 110, 1), trade("SELL", 15, 120, 1)])
    assert pos(e).realised == D(225)  # 15x(120-105): sold at the average cost
    assert pos(e).average_cost == D(105)  # selling leaves it unchanged
    assert pos(e).quantity == D(5)
    assert pos(e).net_pnl(D(130)) == D(347)  # 225 + 5x(130-105) - 3 fees: the same total as before


def test_reducing_keeps_average_cost() -> None:
    e = PortfolioEngine.replay([trade("BUY", 10, 100), trade("SELL", 4, 150)])
    assert pos(e).average_cost == D(100)
    assert pos(e).realised == D(200)


def test_sell_through_zero_flips_short() -> None:
    e = PortfolioEngine.replay([trade("BUY", 10, 100), trade("SELL", 15, 90)])
    assert pos(e).realised == D(-100)
    assert pos(e).quantity == D(-5)


def test_cover_short() -> None:
    e = PortfolioEngine.replay([trade("SELL", 5, 90), trade("BUY", 5, 80)])
    assert pos(e).realised == D(50)
    assert pos(e).quantity == 0


def test_split() -> None:
    buy = trade("BUY", 10, 400)
    split = Split(id="s1", ts=buy.ts + timedelta(seconds=1), symbol="AAPL", ratio=D(4))
    e = PortfolioEngine.replay([buy, split])
    assert pos(e).quantity == D(40)
    assert pos(e).average_cost == D(100)


def test_currency_mismatch_rejected() -> None:
    with pytest.raises(PortfolioError):
        PortfolioEngine.replay([trade("BUY", 1, 1), trade("BUY", 1, 1, currency="SGD")])


def test_dividend_adds_to_net_pnl() -> None:
    buy = trade("BUY", 10, 100)
    div = Dividend(id="d1", ts=buy.ts + timedelta(seconds=1), account="main", symbol="AAPL", amount=D(5), currency="USD")
    e = PortfolioEngine.replay([buy, div])
    assert pos(e).net_pnl(D(100)) == D(5)


def test_dividend_without_position_rejected() -> None:
    div = Dividend(id="d1", ts=T0, account="main", symbol="AAPL", amount=D(5), currency="USD")
    with pytest.raises(PortfolioError):
        PortfolioEngine.replay([div])
