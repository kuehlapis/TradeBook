"""Append-only event store: events go in, positions come out via replay."""

import dataclasses
import json
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Column, DateTime, ForeignKey, Integer, MetaData, String, Table, func, insert, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from portfolio_tracker.portfolio.engine import PortfolioEngine
from portfolio_tracker.portfolio.models import Dividend, Side, Split, Trade

metadata = MetaData()

users = Table(
    "users",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("email", String, nullable=False, unique=True),  # stored lowercased
    Column("password_hash", String, nullable=False),
    Column("name", String, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

trade_events = Table(
    "trade_events",
    metadata,
    Column("seq", Integer, primary_key=True, autoincrement=True),  # insertion order
    Column("event_id", String, nullable=False, unique=True),  # unique: re-importing the same event fails
    Column("kind", String, nullable=False),
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("user_id", Integer, ForeignKey("users.id"), nullable=False, index=True),
)

Event = Trade | Split | Dividend
KINDS: dict[str, type[Event]] = {"trade": Trade, "split": Split, "dividend": Dividend}


def _to_payload(event: Event) -> dict[str, Any]:
    # Decimals as strings: JSON numbers are floats and would lose exactness.
    payload: dict[str, Any] = json.loads(json.dumps(dataclasses.asdict(event), default=str))
    return payload


def _from_payload(kind: str, p: dict[str, Any]) -> Event:
    cls = KINDS[kind]
    fields: dict[str, Any] = {}
    for f in dataclasses.fields(cls):
        v = p[f.name]
        if f.name == "ts":
            v = datetime.fromisoformat(v)
        elif f.name == "side":
            v = Side(v)
        elif f.name == "tags":
            v = tuple(v)
        elif f.type is Decimal:
            v = Decimal(v)
        fields[f.name] = v
    return cls(**fields)


def create_user(conn: Connection, email: str, name: str, password_hash: str) -> int | None:
    """Returns the new user's id, or None if the email is already registered."""
    stmt = (
        pg_insert(users)
        .values(email=email, name=name, password_hash=password_hash)
        .on_conflict_do_nothing(index_elements=["email"])
        .returning(users.c.id)
    )
    user_id = conn.execute(stmt).scalar_one_or_none()
    return int(user_id) if user_id is not None else None


def find_login(conn: Connection, email: str) -> tuple[int, str] | None:
    row = conn.execute(select(users.c.id, users.c.password_hash).where(users.c.email == email)).first()
    return (int(row[0]), str(row[1])) if row else None


def get_user(conn: Connection, user_id: int) -> dict[str, Any] | None:
    row = conn.execute(select(users.c.id, users.c.email, users.c.name).where(users.c.id == user_id)).mappings().first()
    return dict(row) if row else None


# Every event read and write takes user_id: that is the only thing keeping users' data apart.
def append(conn: Connection, user_id: int, event: Event) -> None:
    kind = next(k for k, c in KINDS.items() if isinstance(event, c))
    conn.execute(
        insert(trade_events).values(event_id=event.id, kind=kind, ts=event.ts, payload=_to_payload(event), user_id=user_id)
    )


def load(conn: Connection, user_id: int) -> list[Event]:
    rows = conn.execute(
        select(trade_events.c.kind, trade_events.c.payload).where(trade_events.c.user_id == user_id).order_by(trade_events.c.seq)
    )
    return [_from_payload(kind, payload) for kind, payload in rows]


def rebuild(conn: Connection, user_id: int) -> PortfolioEngine:
    return PortfolioEngine.replay(load(conn, user_id))
