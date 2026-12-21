from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from hypothesis import given
from hypothesis import strategies as st

from portfolio_tracker.portfolio.engine import PortfolioEngine
from portfolio_tracker.portfolio.models import Side, Trade

T0 = datetime(2026, 1, 5, tzinfo=UTC)

# Random trade lists: (side, qty, price, fee)
raw_trades = st.lists(
    st.tuples(
        st.sampled_from(["BUY", "SELL"]),
        st.integers(min_value=1, max_value=100),
        st.integers(min_value=1, max_value=500),
        st.integers(min_value=0, max_value=5),
    ),
    max_size=30,
)


def build(raw: list[tuple[str, int, int, int]]) -> list[Trade]:
    return [
        Trade(
            id=f"t{i}",
            ts=T0 + timedelta(minutes=i),
            account="main",
            symbol="AAPL",
            side=Side(side),
            quantity=D(qty),
            price=D(price),
            fee=D(fee),
            currency="USD",
        )
        for i, (side, qty, price, fee) in enumerate(raw)
    ]


@given(raw_trades)
def test_lots_stay_clean(raw: list[tuple[str, int, int, int]]) -> None:
    engine = PortfolioEngine.replay(build(raw))
    for p in engine.positions.values():
        assert all(lot.quantity != 0 for lot in p.lots)
        assert all(lot.quantity > 0 for lot in p.lots) or all(lot.quantity < 0 for lot in p.lots)


@given(raw_trades, st.integers(min_value=1, max_value=500))
def test_money_adds_up(raw: list[tuple[str, int, int, int]], mark: int) -> None:
    trades = build(raw)
    engine = PortfolioEngine.replay(trades)
    cash = sum((-t.signed_quantity * t.price - t.fee for t in trades), D(0))
    for p in engine.positions.values():
        # An average like 5/3 is not exact, so allow rounding in the 28th digit.
        assert abs(p.net_pnl(D(mark)) - (cash + p.quantity * D(mark))) < D("1e-15")
