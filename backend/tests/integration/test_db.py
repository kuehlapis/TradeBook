import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, IntegrityError

from portfolio_tracker.portfolio import db
from portfolio_tracker.portfolio.models import Dividend, Side, Split, Trade

T0 = datetime(2026, 1, 5, tzinfo=UTC)


@pytest.fixture
def uid(engine: Engine) -> int:
    with engine.begin() as conn:
        user_id = db.create_user(conn, f"{uuid.uuid4()}@example.com", "A", "hash")
        assert user_id is not None
        return user_id


def test_round_trip_rebuilds_positions(engine: Engine, uid: int) -> None:
    events = [
        Trade(
            id="t1",
            ts=T0,
            account="main",
            symbol="AAPL",
            side=Side.BUY,
            quantity=D("10"),
            price=D("400.10"),
            fee=D("1.5"),
            currency="USD",
            tags=("momentum",),
        ),
        Split(id="s1", ts=T0 + timedelta(days=1), symbol="AAPL", ratio=D(4)),
        Dividend(id="d1", ts=T0 + timedelta(days=2), account="main", symbol="AAPL", amount=D("2.4"), currency="USD"),
    ]
    with engine.begin() as conn:
        for e in events:
            db.append(conn, uid, e)
    with engine.connect() as conn:
        assert db.load(conn, uid) == events  # Decimals, datetimes and enums come back exactly
        p = db.rebuild(conn, uid).positions[("main", "AAPL")]
    assert p.quantity == D(40)
    assert p.dividends == D("2.4")


def test_duplicate_event_rejected(engine: Engine, uid: int) -> None:
    t = Trade(id="dup", ts=T0, account="main", symbol="MSFT", side=Side.BUY, quantity=D(1), price=D(1), currency="USD")
    with engine.begin() as conn:
        db.append(conn, uid, t)
    with pytest.raises(IntegrityError), engine.begin() as conn:
        db.append(conn, uid, t)


@pytest.mark.parametrize("sql", ["UPDATE trade_events SET kind = 'x'", "DELETE FROM trade_events"])
def test_events_cannot_be_changed(engine: Engine, sql: str) -> None:
    with pytest.raises(DBAPIError, match="append-only"), engine.begin() as conn:
        conn.execute(text(sql))


def test_history_is_saved_and_replaced(engine: Engine) -> None:
    with engine.begin() as conn:
        assert db.load_history(conn, "ZZTEST") is None
        db.save_history(conn, "ZZTEST", {"splits": [["2024-06-10", "10"]]})
        db.save_history(conn, "ZZTEST", {"splits": []})
        assert db.load_history(conn, "ZZTEST") == {"splits": []}
