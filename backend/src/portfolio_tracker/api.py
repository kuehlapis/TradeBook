"""HTTP API: email + password sign-in, trade journal, positions with live P&L. Serves the built frontend too."""

import os
import secrets
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field, StringConstraints
from sqlalchemy import Connection, Engine, create_engine
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware

from portfolio_tracker import history, market, prices, screenshots
from portfolio_tracker.passwords import DUMMY_HASH, hash_password, verify_password
from portfolio_tracker.portfolio import db
from portfolio_tracker.portfolio.models import PortfolioError, Side, Trade
from portfolio_tracker.portfolio.performance import History, Holding, measure, net

WEB_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"


CandleSize = Literal["5m", "15m", "30m", "1h", "1D", "1W", "1M"]


class TradeIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9.\-^=]+$")
    side: Side
    quantity: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    price: Decimal = Field(ge=0, max_digits=20, decimal_places=8)
    fee: Decimal = Field(default=Decimal(0), ge=0, max_digits=20, decimal_places=8)
    currency: Literal["USD", "SGD"] = "USD"
    account: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]  # the broker it was made at
    ts: datetime | None = None  # defaults to now
    notes: str = Field(default="", max_length=2000)


class JournalEdit(BaseModel):
    note: str = Field(max_length=5000)
    trade_id: str | None = None


class Login(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class Register(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    name: str = Field(default="", max_length=100)


class ChangePassword(BaseModel):
    current: str = Field(min_length=1, max_length=200)
    new: str = Field(min_length=8, max_length=200)


class ResetPassword(BaseModel):
    email: EmailStr


MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 15 * 60
MAX_WATCHED = 30
MAX_NEWS_SYMBOLS = 12  # each one is a request to Yahoo
MAX_SIGNUPS = 30  # attempts an hour for the whole site: addresses are easy to fake, a total is not
SIGNUP_SECONDS = 60 * 60

# Every screenshot costs the site owner money, and anyone can sign up.
MAX_READS_PER_USER = 5  # a day
MAX_READS_PER_SITE = 20  # a day
MAX_SCREENSHOT_BYTES = 3_500_000

# Journal pictures live in the database, and the free one is small.
MAX_JOURNAL = 100  # per user
MAX_CHART_BYTES = 500_000


def create_app(
    database_url: str | None = None,
    session_secret: str | None = None,
    get_prices: Callable[[set[str]], dict[str, Decimal | None]] = prices.get_prices,
    get_market: Callable[[], dict[str, Any]] = market.get_market,
    get_histories: Callable[[set[str]], dict[str, History | None]] = history.get_histories,
    read_trades: Callable[[bytes], dict[str, Any]] | None = None,
) -> FastAPI:
    database_url = database_url or os.environ.get("PT_DATABASE_URL")
    session_secret = session_secret or os.environ.get("PT_SESSION_SECRET")
    if not database_url:
        raise RuntimeError("PT_DATABASE_URL is not set")
    if not session_secret or session_secret == "change-me":  # the .env.example value: anyone could forge logins
        raise RuntimeError("PT_SESSION_SECRET must be set to a random value")
    if read_trades is None and os.environ.get("GEMINI_API_KEY"):  # no key: the feature stays off
        read_trades = screenshots.read_trades
    engine: Engine = create_engine(database_url, pool_pre_ping=True)

    app = FastAPI(title="Daybook")
    app.add_middleware(GZipMiddleware)  # a year of prices for every index shrinks a lot
    app.add_middleware(
        SessionMiddleware,
        secret_key=session_secret,
        same_site="lax",  # blocks the cookie on cross-site POSTs (CSRF)
        https_only=os.environ.get("PT_HTTPS_ONLY", "1") == "1",
        max_age=14 * 24 * 3600,
    )

    def session_user(request: Request) -> dict[str, Any]:
        user_id = request.session.get("user_id")
        if not isinstance(user_id, int):
            raise HTTPException(401, "Not signed in")
        with engine.connect() as conn:
            user = db.get_user(conn, user_id)
        if user is None or user["session_version"] != request.session.get("version", 0):  # 0: cookies from before versions
            raise HTTPException(401, "Not signed in")
        return user

    SessionUser = Annotated[dict[str, Any], Depends(session_user)]

    def current_user(user: SessionUser) -> int:
        if user["must_change_password"]:
            raise HTTPException(403, "Choose a new password first")
        return int(user["id"])

    User = Annotated[int, Depends(current_user)]

    def admin_user(user: SessionUser, user_id: User) -> int:
        if not user["is_admin"]:
            raise HTTPException(403, "Admins only")
        return user_id

    Admin = Annotated[int, Depends(admin_user)]

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/market")
    def market_overview() -> dict[str, Any]:  # public: the home page shows it before sign-in
        return get_market()

    @app.get("/api/market/{symbol}")
    def market_candles(symbol: str, size: CandleSize = "1D") -> list[dict[str, Any]]:
        if symbol not in market.list_common():  # only known markets, so this can't be used to fetch anything from Yahoo
            with engine.connect() as conn:
                if not db.is_watched(conn, symbol):
                    raise HTTPException(404, "That market isn't available")
        return market.get_candles(symbol, size)

    signups: list[float] = []
    # shortcut: sign-up and failed-login counts live in this process's memory; move to Redis if you run several app instances.
    failed_logins: dict[str, list[float]] = defaultdict(list)

    def start_session(request: Request, user_id: int) -> dict[str, Any]:
        with engine.connect() as conn:
            user = db.get_user(conn, user_id)
        if user is None:
            raise HTTPException(401, "Not signed in")
        request.session.clear()  # fresh session on login
        request.session["user_id"] = user_id
        request.session["version"] = user["session_version"]
        return user

    def check_password(email: str, password: str) -> int:
        """Returns the user's id, or raises. Repeated failures lock the email for a while."""
        now = time.monotonic()
        recent = [t for t in failed_logins[email] if now - t < LOCKOUT_SECONDS]
        failed_logins[email] = recent
        if len(recent) >= MAX_FAILED_LOGINS:
            raise HTTPException(429, "Too many failed attempts. Try again in 15 minutes.")
        with engine.connect() as conn:
            found = db.find_login(conn, email)
        # Always run one hash check, so an unknown email takes as long as a wrong password.
        ok = verify_password(password, found[1] if found else DUMMY_HASH) and found is not None
        if not ok or found is None:
            recent.append(now)
            raise HTTPException(401, "Wrong email or password")  # same message for both: don't reveal which emails exist
        failed_logins.pop(email, None)
        return found[0]

    @app.post("/api/auth/register", status_code=201)
    def register(body: Register, request: Request) -> dict[str, Any]:
        email = body.email.lower()
        name = body.name.strip() or email
        now = time.monotonic()
        signups[:] = [t for t in signups if now - t < SIGNUP_SECONDS]
        if len(signups) >= MAX_SIGNUPS:
            raise HTTPException(429, "Too many sign-ups right now. Please try again in an hour.")
        signups.append(now)  # every attempt counts, so this can't be used to check lots of emails for accounts
        with engine.begin() as conn:
            user_id = db.create_user(conn, email, name, hash_password(body.password))
            if user_id is None:
                raise HTTPException(409, "That email is already registered. Sign in instead.")
        return start_session(request, user_id)

    @app.post("/api/auth/login")
    def login(body: Login, request: Request) -> dict[str, Any]:
        return start_session(request, check_password(body.email.lower(), body.password))

    @app.post("/api/auth/password")
    def change_password(body: ChangePassword, user: SessionUser, request: Request) -> dict[str, Any]:
        if body.new == body.current:
            raise HTTPException(422, "Choose a password different from the current one")
        check_password(user["email"], body.current)
        with engine.begin() as conn:
            db.set_password(conn, user["id"], hash_password(body.new), must_change=False)
        return start_session(request, user["id"])

    @app.post("/api/auth/logout")
    def logout(request: Request) -> dict[str, str]:
        request.session.clear()
        return {"status": "ok"}

    @app.get("/api/me")
    def me(user: SessionUser) -> dict[str, Any]:
        return user

    @app.post("/api/admin/reset-password")
    def reset_password(body: ResetPassword, admin_id: Admin) -> dict[str, str]:
        email = body.email.lower()
        temporary = secrets.token_urlsafe(12)
        with engine.begin() as conn:
            found = db.find_login(conn, email)
            target = db.get_user(conn, found[0]) if found else None
            if target is None:
                raise HTTPException(404, "No account with that email")
            if target["is_admin"]:
                raise HTTPException(403, "Admin passwords can't be reset here")
            db.set_password(conn, target["id"], hash_password(temporary), must_change=True)
        failed_logins.pop(email, None)  # unlock them too
        return {"temporary_password": temporary}

    @app.post("/api/trades", status_code=201)
    def add_trade(body: TradeIn, user_id: User) -> dict[str, Any]:
        try:
            with engine.begin() as conn:
                book = db.rebuild(conn, user_id)
                # "tiger" and "Tiger" are one broker: keep the spelling used first, or the holding would split in two.
                known = {account.lower(): account for account, _ in reversed(book.positions)}
                trade = Trade(
                    id=str(uuid.uuid4()),
                    ts=body.ts or datetime.now(UTC),
                    account=known.get(body.account.lower(), body.account),
                    symbol=body.symbol.upper(),
                    side=body.side,
                    quantity=body.quantity,
                    price=body.price,
                    currency=body.currency,
                    fee=body.fee,
                    tags=(body.notes,) if body.notes else (),
                )
                # Dry-run on the user's current book first, so a bad trade (e.g. currency mismatch) is never stored.
                book.apply(trade)
                db.append(conn, user_id, trade)
        except PortfolioError as e:
            raise HTTPException(422, str(e)) from e
        return _trade_out(trade)

    @app.get("/api/screenshots")
    def screenshots_status(user_id: User) -> dict[str, bool]:
        return {"enabled": read_trades is not None}

    @app.post("/api/screenshots")
    def read_screenshot(file: UploadFile, user_id: User) -> dict[str, Any]:
        """Returns the trades found. It does not save them: the user checks them, then logs them as usual."""
        if read_trades is None:
            raise HTTPException(503, "Reading screenshots isn't set up on this site")
        jpeg = file.file.read(MAX_SCREENSHOT_BYTES + 1)
        if len(jpeg) > MAX_SCREENSHOT_BYTES:
            raise HTTPException(413, "That image is too large")
        if not jpeg.startswith(b"\xff\xd8\xff"):  # the website turns every image into a JPEG before sending it
            raise HTTPException(422, "That file isn't a JPEG image")
        with engine.connect() as conn, conn.begin() as counting:
            mine, everyone = db.count_screenshot_read(conn, user_id)
            if mine > MAX_READS_PER_USER:
                counting.rollback()
                raise HTTPException(429, f"You can read {MAX_READS_PER_USER} screenshots a day. Please try again tomorrow.")
            if everyone > MAX_READS_PER_SITE:
                counting.rollback()
                raise HTTPException(429, "The site has reached today's screenshot limit. Please try again tomorrow.")
        try:
            return read_trades(jpeg)
        except screenshots.ReadError as e:
            raise HTTPException(502, str(e)) from e

    @app.get("/api/trades")
    def list_trades(user_id: User) -> list[dict[str, Any]]:
        with engine.connect() as conn:
            events = db.load(conn, user_id)
        return [_trade_out(e) for e in reversed(events) if isinstance(e, Trade)]

    @app.get("/api/stocks/{symbol}")
    def stock_candles(symbol: str, user_id: User, size: CandleSize = "1D") -> list[dict[str, Any]]:
        with engine.connect() as conn:
            traded = {e.symbol for e in db.load(conn, user_id)}
        if symbol not in traded:  # only their own stocks, so this can't be used to fetch anything from Yahoo
            raise HTTPException(404, "You haven't traded that stock")
        return market.get_candles(symbol, size)

    def holdings(user_id: int) -> list[Holding]:
        with engine.connect() as conn:
            events = db.load(conn, user_id)
        return measure(events, get_histories({e.symbol for e in events}))

    @app.get("/api/positions")
    def positions(user_id: User) -> list[dict[str, Any]]:
        held = holdings(user_id)
        marks = get_prices({h.position.symbol for h in held if h.position.quantity != 0})
        out = []
        for h in held:
            p = h.position
            mark = marks.get(p.symbol)
            now = net(p, mark)
            out.append(
                {
                    "account": p.account,
                    "symbol": p.symbol,
                    "currency": p.currency,
                    "quantity": p.quantity,
                    "average_cost": p.average_cost,
                    "cost": p.cost_basis,
                    "price": mark,
                    "market_value": p.quantity * mark if mark is not None else None,
                    "realised": p.realised,
                    "unrealised": p.unrealised(mark) if mark is not None else None,
                    "fees": p.fees,
                    "dividends": p.dividends,
                    "net_pnl": now,
                    "day": now - h.day_start if now is not None and h.day_start is not None else None,
                    "day_base": h.day_base,
                    "ytd": now - h.year_start if now is not None and h.year_start is not None else None,
                }
            )
        return out

    @app.get("/api/dividends")
    def dividends(user_id: User) -> list[dict[str, Any]]:
        rows = [
            {
                "account": h.position.account,
                "symbol": h.position.symbol,
                "currency": h.position.currency,
                "ex_date": p.ex_date,
                "pay_date": p.pay_date,
                "per_share": p.per_share,
                "shares": p.shares,
                "amount": p.amount,
                "upcoming": p.upcoming,
            }
            for h in holdings(user_id)
            for p in h.payments
        ]
        return sorted(rows, key=lambda r: r["ex_date"], reverse=True)

    @app.get("/api/search")
    def search(q: Annotated[str, Query(min_length=2, max_length=40)], user_id: User) -> list[dict[str, str]]:
        return market.search(q)

    @app.get("/api/watchlist")
    def get_watchlist(user_id: User) -> dict[str, Any]:
        with engine.connect() as conn:
            symbols = db.get_watchlist(conn, user_id)
            book = db.rebuild(conn, user_id)
        held = sorted({symbol for (_, symbol), p in book.positions.items() if p.quantity != 0})[:MAX_WATCHED]
        own = list(dict.fromkeys(held + symbols))
        news = market.get_news(own[:MAX_NEWS_SYMBOLS])
        return {"symbols": symbols, "held": held, "indices": market.get_quotes(own), "news": news}

    @app.put("/api/watchlist/{symbol}")
    def watch(symbol: str, user_id: User) -> dict[str, str]:
        with engine.connect() as conn:
            if len(db.get_watchlist(conn, user_id)) >= MAX_WATCHED:
                raise HTTPException(409, f"You can star up to {MAX_WATCHED} markets. Remove one first.")
        if len(symbol) > 30 or (symbol not in market.list_common() and not market.get_quotes([symbol])):
            raise HTTPException(404, "That market isn't available")
        with engine.begin() as conn:
            db.watch(conn, user_id, symbol)
        return {"status": "ok"}

    @app.delete("/api/watchlist/{symbol}")
    def unwatch(symbol: str, user_id: User) -> dict[str, str]:
        with engine.begin() as conn:
            db.unwatch(conn, user_id, symbol)
        return {"status": "ok"}

    def check_trade(conn: Connection, user_id: int, trade_id: str | None, symbol: str) -> None:
        if trade_id and not any(e.id == trade_id and e.symbol == symbol for e in db.load(conn, user_id) if isinstance(e, Trade)):
            raise HTTPException(422, "That trade isn't one of yours in this stock")

    @app.get("/api/journal")
    def list_journal(user_id: User) -> list[dict[str, Any]]:
        with engine.connect() as conn:
            return db.list_journal(conn, user_id)

    @app.post("/api/journal", status_code=201)
    def add_journal(
        file: UploadFile,
        symbol: Annotated[str, Form(min_length=1, max_length=30)],
        user_id: User,
        note: Annotated[str, Form(max_length=5000)] = "",
        trade_id: Annotated[str | None, Form()] = None,
    ) -> dict[str, int]:
        jpeg = file.file.read(MAX_CHART_BYTES + 1)
        if len(jpeg) > MAX_CHART_BYTES:
            raise HTTPException(413, "That image is too large")
        if not jpeg.startswith(b"\xff\xd8\xff"):
            raise HTTPException(422, "That file isn't a JPEG image")
        with engine.begin() as conn:
            if len(db.list_journal(conn, user_id)) >= MAX_JOURNAL:
                raise HTTPException(409, f"Your journal is full at {MAX_JOURNAL} entries. Delete one first.")
            check_trade(conn, user_id, trade_id, symbol)
            return {"id": db.add_journal(conn, user_id, symbol, trade_id or None, note.strip(), jpeg)}

    @app.get("/api/journal/{entry_id}/image")
    def journal_image(entry_id: int, user_id: User) -> Response:
        with engine.connect() as conn:
            jpeg = db.get_journal_image(conn, user_id, entry_id)
        if jpeg is None:
            raise HTTPException(404, "That entry doesn't exist")
        # private: never kept by anything between here and the user's own browser
        headers = {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"}
        return Response(jpeg, media_type="image/jpeg", headers=headers)

    @app.patch("/api/journal/{entry_id}")
    def edit_journal(entry_id: int, body: JournalEdit, user_id: User) -> dict[str, str]:
        with engine.begin() as conn:
            entry = next((e for e in db.list_journal(conn, user_id) if e["id"] == entry_id), None)
            if entry is None:
                raise HTTPException(404, "That entry doesn't exist")
            check_trade(conn, user_id, body.trade_id, entry["symbol"])
            db.edit_journal(conn, user_id, entry_id, body.trade_id or None, body.note.strip())
        return {"status": "ok"}

    @app.delete("/api/journal/{entry_id}")
    def delete_journal(entry_id: int, user_id: User) -> dict[str, str]:
        with engine.begin() as conn:
            db.delete_journal(conn, user_id, entry_id)
        return {"status": "ok"}

    if WEB_DIST.exists():  # production: the built React app; in dev, Vite serves it instead
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            return FileResponse(WEB_DIST / "index.html")

    return app


def _trade_out(t: Trade) -> dict[str, Any]:
    return {
        "id": t.id,
        "ts": t.ts,
        "account": t.account,
        "symbol": t.symbol,
        "side": t.side,
        "quantity": t.quantity,
        "price": t.price,
        "fee": t.fee,
        "currency": t.currency,
        "notes": t.tags[0] if t.tags else "",
    }
