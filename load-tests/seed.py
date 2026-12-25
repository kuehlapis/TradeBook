"""Fills the empty test database: 500 users with 50 trades each, and one with 10,000. All share LOAD_PASSWORD."""

import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import create_engine, func, insert, select

from portfolio_tracker.passwords import hash_password
from portfolio_tracker.portfolio import db
from portfolio_tracker.portfolio.models import Side, Trade

SYMBOLS = ["AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA", "KO", "PEP", "JPM"]
START = datetime.now(UTC) - timedelta(days=700)


def trades(user_id: int, count: int) -> list[dict[str, object]]:
    rows = []
    for i in range(count):
        trade = Trade(
            id=f"{user_id}-{i}",
            ts=START + timedelta(minutes=i * 60),
            account="moomoo",
            symbol=SYMBOLS[i % len(SYMBOLS)],
            side=Side.BUY,
            quantity=Decimal(2),
            price=Decimal("100.5"),
            fee=Decimal(1),
            currency="USD",
        )
        rows.append({"event_id": trade.id, "kind": "trade", "ts": trade.ts, "payload": db._to_payload(trade), "user_id": user_id})
    return rows


with create_engine(os.environ["PT_DATABASE_URL"]).begin() as conn:
    if conn.scalar(select(func.count()).select_from(db.users)) == 0:  # a restart keeps what is there
        password = hash_password(os.environ["LOAD_PASSWORD"])
        for name, count in [*((f"user{i}", 50) for i in range(500)), ("heavy", 10_000)]:
            user_id = db.create_user(conn, f"{name}@example.com", name, password)
            assert user_id is not None
            conn.execute(insert(db.trade_events), trades(user_id, count))
    elif db.find_login(conn, "user0@example.com") is None:
        raise SystemExit("This database has other people's accounts in it. Use an empty one: this writes made-up prices.")
