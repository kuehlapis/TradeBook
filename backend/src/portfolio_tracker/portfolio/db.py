"""Append-only event store: events go in, positions come out via replay."""

import dataclasses
import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Table,
    Text,
    delete,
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

MIN_SIMILAR = 0.4  # "micorsoft" scores 0.44 against Microsoft; unrelated names mostly score under 0.35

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

watchlist = Table(
    "watchlist",
    metadata,
    Column("user_id", Integer, ForeignKey("users.id"), primary_key=True),
    Column("symbol", String, primary_key=True),
    Column("hidden", Boolean, nullable=False, server_default=false()),  # held, but taken off the list
)

telegram = Table(  # one row per user who has asked for a link
    "telegram",
    metadata,
    Column("user_id", Integer, ForeignKey("users.id"), primary_key=True),
    Column("chat_id", BigInteger, unique=True),  # null until the link is opened
    Column("session_version", Integer, nullable=False),  # as for sessions: a new password ends the connection
    Column("code_hash", String, unique=True),
    Column("code_expires", DateTime(timezone=True)),
    Column("news_hidden", JSONB(none_as_null=True)),  # symbols left out of the bot's news. Null: never chosen
)

companies = Table(  # filled by its migration, only to match misspelled searches
    "companies",
    metadata,
    Column("symbol", String, primary_key=True),
    Column("name", String, nullable=False),
)

screenshot_reads = Table(
    "screenshot_reads",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, ForeignKey("users.id"), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now(), index=True),
)

market_history = Table(  # each stock's last good Yahoo history, for when Yahoo is down and the cache is empty
    "market_history",
    metadata,
    Column("symbol", String, primary_key=True),
    Column("value", JSONB, nullable=False),
    Column("saved_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

journal = Table(
    "journal",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, ForeignKey("users.id"), nullable=False, index=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("symbol", String, nullable=False),
    Column("trade_id", String, nullable=True),  # the event_id of one of this user's trades
    Column("note", Text, nullable=False),
    Column("image", LargeBinary, nullable=False),  # shortcut: in the database; move to file storage if Neon fills up
)

Event = Trade | Split | Dividend
CORRECTION = "correction"  # holds a whole trade, under the id of the one it replaces
DELETION = "deletion"  # holds only the id of the trade to leave out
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


def set_password(conn: Connection, user_id: int, password_hash: str, must_change: bool) -> None:
    """Also signs the user out everywhere."""
    conn.execute(
        update(users)
        .where(users.c.id == user_id)
        .values(password_hash=password_hash, must_change_password=must_change, session_version=users.c.session_version + 1)
    )


def count_screenshot_read(conn: Connection, user_id: int) -> tuple[int, int]:
    """Records one read, then returns how many this user and the whole site made in the last 24 hours, this one included."""
    # One at a time: files uploaded together would not see each other in the count. -1: user ids are locked elsewhere.
    conn.execute(select(func.pg_advisory_xact_lock(-1)))
    conn.execute(insert(screenshot_reads).values(user_id=user_id))
    mine = func.count().filter(screenshot_reads.c.user_id == user_id)
    recent = screenshot_reads.c.created_at > func.now() - timedelta(days=1)
    row = conn.execute(select(mine, func.count()).select_from(screenshot_reads).where(recent)).one()
    return int(row[0]), int(row[1])


def get_watchlist(conn: Connection, user_id: int) -> dict[str, bool]:
    """Each symbol this user added (True), or holds but took off the list (False)."""
    rows = conn.execute(select(watchlist.c.symbol, watchlist.c.hidden).where(watchlist.c.user_id == user_id))
    return {symbol: not hidden for symbol, hidden in rows}


def is_watched(conn: Connection, symbol: str) -> bool:
    """By anyone."""
    found = select(watchlist.c.symbol).where(watchlist.c.symbol == symbol, watchlist.c.hidden.is_(False)).limit(1)
    return conn.execute(found).first() is not None


def watch(conn: Connection, user_id: int, symbol: str, hidden: bool = False) -> None:
    row = pg_insert(watchlist).values(user_id=user_id, symbol=symbol, hidden=hidden)
    conn.execute(row.on_conflict_do_update(index_elements=["user_id", "symbol"], set_={"hidden": hidden}))


def save_history(conn: Connection, symbol: str, value: dict[str, Any]) -> None:
    row = pg_insert(market_history).values(symbol=symbol, value=value)
    conn.execute(row.on_conflict_do_update(index_elements=["symbol"], set_={"value": value, "saved_at": func.now()}))


def load_history(conn: Connection, symbol: str) -> dict[str, Any] | None:
    return conn.execute(select(market_history.c.value).where(market_history.c.symbol == symbol)).scalar_one_or_none()


def unwatch(conn: Connection, user_id: int, symbol: str) -> None:
    conn.execute(delete(watchlist).where(watchlist.c.user_id == user_id, watchlist.c.symbol == symbol))


def add_journal(conn: Connection, user_id: int, symbol: str, trade_id: str | None, note: str, image: bytes) -> int:
    row = insert(journal).values(user_id=user_id, symbol=symbol, trade_id=trade_id, note=note, image=image)
    return int(conn.execute(row.returning(journal.c.id)).scalar_one())


def list_journal(conn: Connection, user_id: int) -> list[dict[str, Any]]:
    """Newest first, without the pictures."""
    columns = (journal.c.id, journal.c.created_at, journal.c.symbol, journal.c.trade_id, journal.c.note)
    rows = conn.execute(select(*columns).where(journal.c.user_id == user_id).order_by(journal.c.id.desc())).mappings()
    return [dict(r) for r in rows]


def get_journal_image(conn: Connection, user_id: int, entry_id: int) -> bytes | None:
    return conn.execute(select(journal.c.image).where(journal.c.user_id == user_id, journal.c.id == entry_id)).scalar()


def edit_journal(conn: Connection, user_id: int, entry_id: int, trade_id: str | None, note: str) -> None:
    mine = (journal.c.user_id == user_id, journal.c.id == entry_id)
    conn.execute(update(journal).where(*mine).values(trade_id=trade_id, note=note))


def delete_journal(conn: Connection, user_id: int, entry_id: int) -> None:
    conn.execute(delete(journal).where(journal.c.user_id == user_id, journal.c.id == entry_id))


# Every event read and write takes user_id: that is the only thing keeping users' data apart.
def append(conn: Connection, user_id: int, *events: Event) -> None:
    kinds = {c: k for k, c in KINDS.items()}
    rows = [{"event_id": e.id, "kind": kinds[type(e)], "ts": e.ts, "payload": _to_payload(e), "user_id": user_id} for e in events]
    conn.execute(insert(trade_events), rows)


def correct(conn: Connection, user_id: int, trade: Trade) -> None:
    """Replaces the trade with the same id. The table is append-only, so the earlier version stays as a record of the change."""
    row = {"event_id": str(uuid.uuid4()), "kind": CORRECTION, "ts": trade.ts, "payload": _to_payload(trade), "user_id": user_id}
    conn.execute(insert(trade_events).values(row))


def remove(conn: Connection, user_id: int, trade_id: str) -> None:
    """Leaves the trade out from now on. Its row stays, like the earlier versions of a corrected trade."""
    row = {"event_id": str(uuid.uuid4()), "kind": DELETION, "ts": func.now(), "payload": {"id": trade_id}, "user_id": user_id}
    conn.execute(insert(trade_events).values(row))
    # Journal entries about it are the user's own writing, so they stay, without the link.
    conn.execute(update(journal).where(journal.c.user_id == user_id, journal.c.trade_id == trade_id).values(trade_id=None))


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def start_telegram(conn: Connection, user_id: int, session_version: int) -> str:
    """A code that connects one chat to this user, once, in the next 10 minutes. Any chat connected before is dropped."""
    code = secrets.token_urlsafe(24)
    row = {
        "chat_id": None,
        "session_version": session_version,
        "code_hash": _hash(code),
        "code_expires": func.now() + timedelta(minutes=10),
    }
    new = pg_insert(telegram).values(user_id=user_id, **row)
    conn.execute(new.on_conflict_do_update(index_elements=["user_id"], set_=row))
    return code


def finish_telegram(conn: Connection, code: str, chat_id: int) -> bool:
    valid = (telegram.c.code_hash == _hash(code), telegram.c.code_expires > func.now())
    user_id = conn.execute(select(telegram.c.user_id).where(*valid).with_for_update()).scalar()
    if user_id is None:
        return False
    conn.execute(delete(telegram).where(telegram.c.chat_id == chat_id, telegram.c.user_id != user_id))  # one account per chat
    used = {"chat_id": chat_id, "code_hash": None, "code_expires": None}
    conn.execute(update(telegram).where(telegram.c.user_id == user_id).values(used))
    return True


def telegram_user(conn: Connection, chat_id: int) -> int | None:
    same = (telegram.c.user_id == users.c.id, telegram.c.session_version == users.c.session_version)
    found = select(users.c.id).where(*same, telegram.c.chat_id == chat_id, users.c.must_change_password.is_(False))
    return conn.execute(found).scalar()


def has_telegram(conn: Connection, user_id: int, session_version: int) -> bool:
    live = (telegram.c.session_version == session_version, telegram.c.chat_id.is_not(None))
    return conn.execute(select(telegram.c.user_id).where(telegram.c.user_id == user_id, *live)).scalar() is not None


def get_news_hidden(conn: Connection, user_id: int) -> list[str] | None:
    return conn.execute(select(telegram.c.news_hidden).where(telegram.c.user_id == user_id)).scalar()


def set_news_hidden(conn: Connection, user_id: int, hidden: list[str]) -> None:
    conn.execute(update(telegram).where(telegram.c.user_id == user_id).values(news_hidden=hidden))


def stop_telegram(conn: Connection, user_id: int) -> None:
    conn.execute(delete(telegram).where(telegram.c.user_id == user_id))


def find_similar(conn: Connection, text: str) -> list[dict[str, str]]:
    """Companies whose name looks like the text, closest first. Of two equally close, the shorter name wins."""
    score = func.word_similarity(text, companies.c.name)
    closest = (score.desc(), func.similarity(text, companies.c.name).desc(), companies.c.symbol)
    rows = conn.execute(select(companies.c.symbol, companies.c.name).where(score >= MIN_SIMILAR).order_by(*closest).limit(5))
    return [{"symbol": symbol, "name": name} for symbol, name in rows]


def lock(conn: Connection, user_id: int) -> None:
    """One change to a user's trades at a time, until the transaction ends. Otherwise two could both pass the same check."""
    conn.execute(select(func.pg_advisory_xact_lock(user_id)))


def load(conn: Connection, user_id: int) -> list[Event]:
    rows = conn.execute(
        select(trade_events.c.kind, trade_events.c.payload).where(trade_events.c.user_id == user_id).order_by(trade_events.c.seq)
    )
    events: dict[str, Event] = {}
    for kind, payload in rows:
        if kind == DELETION:
            events.pop(payload["id"], None)
            continue
        event = _from_payload("trade" if kind == CORRECTION else kind, payload)
        events[event.id] = event  # a correction takes the place of the trade it corrects
    return list(events.values())


def rebuild(conn: Connection, user_id: int) -> PortfolioEngine:
    return PortfolioEngine.replay(load(conn, user_id))
