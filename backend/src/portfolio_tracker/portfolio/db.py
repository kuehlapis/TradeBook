"""Append-only event store: events go in, positions come out via replay."""

import dataclasses
import hashlib
import json
import secrets
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    false,
    func,
    insert,
    select,
    update,
)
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
    Column("is_admin", Boolean, nullable=False, server_default=false()),  # set only by SQL, never through the API
    Column("must_change_password", Boolean, nullable=False, server_default=false()),
    Column("session_version", Integer, nullable=False, server_default="0"),  # bumping it ends every existing session
)

invites = Table(
    "invites",
    metadata,
    Column("code_hash", String, primary_key=True),  # only the hash: a leaked table can't be used to register
    Column("created_by", Integer, ForeignKey("users.id"), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("used_at", DateTime(timezone=True)),
)
INVITE_LIFETIME = timedelta(days=7)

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
    columns = (users.c.id, users.c.email, users.c.name, users.c.is_admin, users.c.must_change_password, users.c.session_version)
    row = conn.execute(select(*columns).where(users.c.id == user_id)).mappings().first()
    return dict(row) if row else None


def has_users(conn: Connection) -> bool:
    return conn.execute(select(users.c.id).limit(1)).first() is not None


def set_password(conn: Connection, user_id: int, password_hash: str, must_change: bool) -> None:
    """Also signs the user out everywhere."""
    conn.execute(
        update(users)
        .where(users.c.id == user_id)
        .values(password_hash=password_hash, must_change_password=must_change, session_version=users.c.session_version + 1)
    )


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()  # fast hash is fine: codes are long and random, unlike passwords


def create_invite(conn: Connection, admin_id: int) -> str:
    code = secrets.token_urlsafe(12)
    conn.execute(insert(invites).values(code_hash=_hash_code(code), created_by=admin_id))
    return code


def use_invite(conn: Connection, code: str) -> bool:
    """Claims the code. One UPDATE, so two people can't both use it; a rollback frees it again."""
    stmt = (
        update(invites)
        .where(
            invites.c.code_hash == _hash_code(code),
            invites.c.used_at.is_(None),
            invites.c.created_at > func.now() - INVITE_LIFETIME,
        )
        .values(used_at=func.now())
        .returning(invites.c.code_hash)
    )
    return conn.execute(stmt).first() is not None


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
