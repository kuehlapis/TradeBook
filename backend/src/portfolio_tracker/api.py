"""HTTP API: email + password sign-in, trade journal, positions with live P&L. Serves the built frontend too."""

import dataclasses
import hashlib
import hmac
import logging
import os
import secrets
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import (
    Depends,
    FastAPI,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi import Path as UrlPath
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field, StringConstraints
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.exc import OperationalError
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware

from portfolio_tracker import azure_jobs, discussion, history, live, market, market_calendar, prices, screenshots, telegram
from portfolio_tracker.passwords import DUMMY_HASH, hash_password, verify_password
from portfolio_tracker.portfolio import db
from portfolio_tracker.portfolio.engine import PortfolioEngine
from portfolio_tracker.portfolio.models import PortfolioError, Side, Split, Trade
from portfolio_tracker.portfolio.performance import Closes, History, Holding, intraday, measure, net, on_day, timeline

USD_SGD = "USDSGD=X"  # Yahoo's name for how many SGD one USD buys
WEB_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"

# What the website may load, and from where. Anything new from another site must be added here, or browsers block it.
CONTENT_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",  # inline: the chart library adds its own styles
        "font-src https://fonts.gstatic.com",
        "img-src 'self' blob: https://s.yimg.com https://img.logo.dev",  # blob: previews of a picture before it is sent
        "connect-src 'self' https://tradebook.blob.core.windows.net",  # screenshots are uploaded straight to Azure
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)


CandleSize = Literal["5m", "15m", "30m", "1h", "1D", "1W", "1M"]


class Line(BaseModel):
    symbol: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9.\-^=]+$")
    quantity: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    currency: Literal["USD", "SGD"] = "USD"
    account: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]  # the broker it is at


class PositionIn(Line):
    average_cost: Decimal = Field(ge=0, max_digits=20, decimal_places=8)
    since: date


class TradeIn(Line):
    side: Side
    price: Decimal = Field(ge=0, max_digits=20, decimal_places=8)
    fee: Decimal = Field(default=Decimal(0), ge=0, max_digits=20, decimal_places=8)
    ts: datetime | None = None  # defaults to now
    notes: str = Field(default="", max_length=2000)


class NewTrade(TradeIn):
    repeat: bool = False  # the user says it is a second, identical trade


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
logger = logging.getLogger(__name__)
MAX_WATCHED = 30
OPENING = "Opening position"  # the note on a holding added without its trades
MAX_SIGNUPS = 30  # attempts an hour for the whole site: addresses are easy to fake, a total is not
SIGNUP_SECONDS = 60 * 60

# Every read uses the site's Gemini key, which costs its owner money, and anyone can sign up.
MAX_READS_PER_USER = 5  # a day
MAX_READS_PER_SITE = 20  # a day
MAX_SCREENSHOT_BYTES = 3_500_000

UPLOAD_SECONDS = 10 * 60  # how long after /upload the Telegram bot takes files
MAX_NEWS_FILTERS = 5  # stocks in one Telegram /news, as each may need a search

# Journal pictures live in the database, and the free one is small.
MAX_BATCH = 5000  # trades saved in one request: a day of full uploads
MAX_JOURNAL = 100  # per user
MAX_CHART_BYTES = 500_000


def create_app(
    database_url: str | None = None,
    session_secret: str | None = None,
    get_prices: Callable[[set[str]], dict[str, Decimal | None]] = prices.get_prices,
    get_market: Callable[[], dict[str, Any]] = market.get_market,
    get_histories: Callable[[set[str]], dict[str, History | None]] | None = None,  # default: Yahoo, backed by the database
    get_closes: Callable[[set[str]], dict[str, Closes | None]] = history.get_closes,
    read_picture: Callable[[bytes, str], dict[str, Any]] = screenshots.read_screenshot,
) -> FastAPI:
    database_url = database_url or os.environ.get("PT_DATABASE_URL")
    session_secret = session_secret or os.environ.get("PT_SESSION_SECRET")
    if not database_url:
        raise RuntimeError("PT_DATABASE_URL is not set")
    if not session_secret or session_secret == "change-me":  # the .env.example value: anyone could forge logins
        raise RuntimeError("PT_SESSION_SECRET must be set to a random value")
    site_key = os.environ.get("GEMINI_API_KEY")  # optional: reads screenshots
    logo_key = os.environ.get("LOGO_API_KEY") or None  # optional: company logos from Logo.dev
    if logo_key and not logo_key.startswith("pk_"):  # browsers are given this key, so a secret one must never get through
        logger.error("LOGO_API_KEY is not a publishable key (pk_...), so logos are off")
        logo_key = None
    bot_token = os.environ.get("TELEGRAM_KEY")  # optional
    site = os.environ.get("RENDER_EXTERNAL_URL")  # set by Render
    engine: Engine = create_engine(database_url, pool_pre_ping=True)

    def load_history(symbol: str) -> dict[str, Any] | None:
        with engine.connect() as conn:
            return db.load_history(conn, symbol)

    def save_history(symbol: str, value: dict[str, Any]) -> None:
        with engine.begin() as conn:
            db.save_history(conn, symbol, value)

    get_histories = get_histories or partial(history.get_histories, saved=(load_history, save_history))

    rate_saved: list[date] = []  # the last day this process saved the exchange rate

    def usd_sgd(rate: Decimal | None) -> dict[str, Any] | None:
        """The rate, or if Yahoo has none the last one saved, with its date. The saved copy survives a restart."""
        key = "rate:USDSGD"  # shares the table of price histories; no stock symbol has a colon
        if rate is None:
            return load_history(key)
        today = datetime.now(UTC).date()
        if rate_saved != [today]:
            save_history(key, {"usd_sgd": str(rate), "as_of": today.isoformat()})
            rate_saved[:] = [today]
        return {"usd_sgd": rate, "as_of": None}

    app = FastAPI(title="TradeBook")

    @app.exception_handler(OperationalError)
    def database_down(request: Request, error: OperationalError) -> JSONResponse:
        logger.error("Database unavailable: %s", type(error.orig).__name__)  # not the message: it can name the server
        return JSONResponse({"detail": "TradeBook can't reach its database right now. Please try again in a minute."}, 503)

    @app.exception_handler(Exception)
    def unexpected(request: Request, error: Exception) -> JSONResponse:  # the server still logs the full error after this
        return JSONResponse({"detail": "Something went wrong on our side. Please try again."}, 500)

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

    hub = live.Hub()

    @app.websocket("/api/live")
    async def live_prices(socket: WebSocket, symbols: str = "") -> None:
        """Pushes {symbol, price} as Yahoo sends them. Public data, like the home page, so no sign-in."""
        wanted = {s for s in symbols.upper().split(",") if live.SYMBOL.match(s)}
        if not wanted or len(wanted) > live.MAX_SYMBOLS:
            await socket.close(code=1008)
            return
        await socket.accept()
        queue = await hub.join(wanted)
        if queue is None:
            await socket.close(code=1013)  # try again later. The page still refreshes its prices without this
            return
        try:
            while True:
                await socket.send_json(await queue.get())
        except (WebSocketDisconnect, RuntimeError):  # the browser left
            pass
        finally:
            hub.leave(queue)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/market")
    def market_overview() -> dict[str, Any]:  # public: the home page shows it before sign-in
        return get_market()

    def check_known(symbol: str) -> None:
        if symbol not in market.list_common():  # only known markets, so this can't be used to fetch anything from Yahoo
            with engine.connect() as conn:
                if not db.is_watched(conn, symbol):
                    raise HTTPException(404, "That market isn't available")

    @app.get("/api/market/{symbol}")
    def market_candles(symbol: str, size: CandleSize = "1D") -> list[dict[str, Any]]:
        check_known(symbol)
        return market.get_candles(symbol, size)

    @app.get("/api/market/{symbol}/earnings")
    def market_earnings(symbol: str) -> dict[str, Any]:
        check_known(symbol)
        return market.get_earnings(symbol)

    @app.get("/api/market/{symbol}/discussion")
    def market_discussion(symbol: str) -> dict[str, Any]:
        check_known(symbol)
        return discussion.get_discussion(symbol)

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

    @app.get("/api/config")
    def config() -> dict[str, str | None]:
        return {"logo_key": logo_key}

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

    def to_trade(trade_id: str, ts: datetime, body: TradeIn, book: PortfolioEngine) -> Trade:
        # "tiger" and "Tiger" are one broker: keep the spelling used first, or the holding would split in two.
        known = {account.lower(): account for account, _ in reversed(book.positions)}
        return Trade(
            id=trade_id,
            ts=ts,
            account=known.get(body.account.lower(), body.account),
            symbol=body.symbol.upper(),
            side=body.side,
            quantity=body.quantity,
            price=body.price,
            currency=body.currency,
            fee=body.fee,
            tags=(body.notes,) if body.notes else (),
        )

    def trade_key(t: Trade) -> tuple[Any, ...]:
        """The same for two trades that look like one trade logged twice."""
        return t.account, t.symbol, t.side, t.quantity, t.price, t.ts.astimezone(UTC).replace(second=0, microsecond=0)

    def record(bodies: Sequence[TradeIn], user_id: int, opening: bool = False) -> list[dict[str, Any]]:
        """Saves all of them, or none."""
        trades: list[Trade] = []
        try:
            with engine.begin() as conn:
                db.lock(conn, user_id)
                events = db.load(conn, user_id)
                book = PortfolioEngine.replay(events)
                logged = {trade_key(e) for e in events if isinstance(e, Trade)}
                for body in bodies:
                    trade = to_trade(str(uuid.uuid4()), body.ts or datetime.now(UTC), body, book)
                    held = book.positions.get((trade.account, trade.symbol))
                    if opening and held and held.quantity != 0:
                        raise HTTPException(409, f"You already have {trade.symbol} at {trade.account}. Log a trade to change it.")
                    # Without a time there is nothing to compare.
                    if isinstance(body, NewTrade) and body.ts and not body.repeat and trade_key(trade) in logged:
                        raise HTTPException(409, f"You've already logged this {trade.symbol} trade at {trade.account}.")
                    # Dry-run on the user's current book first, so a bad trade (e.g. currency mismatch) is never stored.
                    book.apply(trade)
                    logged.add(trade_key(trade))
                    trades.append(trade)
                db.append(conn, user_id, *trades)
        except PortfolioError as e:
            raise HTTPException(422, f"{bodies[len(trades)].symbol}: {e}" if len(bodies) > 1 else str(e)) from e
        return [_trade_out(t) for t in trades]

    @app.post("/api/trades", status_code=201)
    def add_trade(body: NewTrade, user_id: User) -> dict[str, Any]:
        return record([body], user_id)[0]

    @app.post("/api/trades/batch", status_code=201)
    def add_trades(body: Annotated[list[NewTrade], Field(min_length=1, max_length=MAX_BATCH)], user_id: User) -> dict[str, int]:
        """The trades read from a file, saved together: all of them, or none."""
        return {"saved": len(record(body, user_id))}

    @app.put("/api/trades/{trade_id}")
    def edit_trade(trade_id: str, body: TradeIn, user_id: User) -> dict[str, Any]:
        try:
            with engine.begin() as conn:
                db.lock(conn, user_id)
                events = db.load(conn, user_id)
                old = next((e for e in events if e.id == trade_id and isinstance(e, Trade)), None)
                if old is None:
                    raise HTTPException(404, "That trade isn't one of yours")
                others = [e for e in events if e.id != trade_id]
                trade = to_trade(trade_id, body.ts or old.ts, body, PortfolioEngine.replay(others))
                moved = (trade.symbol, trade.ts) != (old.symbol, old.ts)
                if moved and old.tags == (OPENING,):
                    check_opening(trade.symbol, trade.ts)
                if trade.symbol != old.symbol and any(e["trade_id"] == trade_id for e in db.list_journal(conn, user_id)):
                    raise HTTPException(409, f"A journal entry about {old.symbol} is linked to this trade. Unlink it first.")
                PortfolioEngine.replay([*others, trade])  # the rest of the book must still add up
                if trade != old:
                    db.correct(conn, user_id, trade)
        except PortfolioError as e:
            raise HTTPException(422, str(e)) from e
        return _trade_out(trade)

    @app.delete("/api/trades/{trade_id}")
    def delete_trade(trade_id: str, user_id: User) -> dict[str, bool]:
        try:
            with engine.begin() as conn:
                db.lock(conn, user_id)
                events = db.load(conn, user_id)
                if not any(e.id == trade_id and isinstance(e, Trade) for e in events):
                    raise HTTPException(404, "That trade isn't in your portfolio")
                PortfolioEngine.replay([e for e in events if e.id != trade_id])  # the rest of the book must still add up
                db.remove(conn, user_id, trade_id)
        except PortfolioError as e:
            raise HTTPException(422, str(e)) from e
        return {"ok": True}

    def check_opening(symbol: str, since: date | datetime) -> datetime:
        """When a holding bought before the user came here may start: midnight at its exchange."""
        past = get_histories({symbol})[symbol]
        if past is None:
            raise HTTPException(422, f"Couldn't check {symbol}. Check the symbol, or try again in a few minutes.")
        day = since.astimezone(ZoneInfo(past.timezone)).date() if isinstance(since, datetime) else since
        if day >= past.last_day:  # else its whole profit so far would count as today's
            raise HTTPException(422, f"Choose a date before {past.last_day}")
        if late := [split for split, _ in past.splits if split > day]:  # the shares on screen are already split
            raise HTTPException(422, f"{symbol} split its shares on {max(late)}. Choose that date or a later one.")
        return past.midnight(day)

    @app.post("/api/positions", status_code=201)
    def add_position(body: PositionIn, user_id: User) -> dict[str, Any]:
        """Kept as one purchase at its average cost."""
        trade = TradeIn(
            symbol=body.symbol,
            side=Side.BUY,
            quantity=body.quantity,
            price=body.average_cost,
            currency=body.currency,
            account=body.account,
            ts=check_opening(body.symbol.upper(), body.since),
            notes=OPENING,
        )
        return record([trade], user_id, opening=True)[0]

    @app.get("/api/screenshots")
    def screenshot_key(user_id: User) -> dict[str, bool]:
        return {"shared": bool(site_key)}

    def is_complete(data: bytes) -> bool:
        if data.startswith(b"%PDF-"):
            return b"%%EOF" in data[-1024:]  # a few bytes may follow the end marker
        return data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")

    def count_site_read(user_id: int) -> None:
        with engine.connect() as conn, conn.begin() as counting:
            mine, everyone = db.count_screenshot_read(conn, user_id)
            if mine > MAX_READS_PER_USER or everyone > MAX_READS_PER_SITE:
                counting.rollback()
                raise HTTPException(429, "Today's limit for reading screenshots has been reached. Please try again tomorrow.")

    def azure_down(error: OSError) -> HTTPException:
        logger.error("Azure screenshot reader failed: %s", type(error).__name__)  # not the message: it can name the server
        return HTTPException(502, "The screenshot reader isn't available right now. Please try again later.")

    @app.post("/api/screenshots/uploads")
    def screenshot_upload(user_id: User) -> Any:
        """A link the browser uploads the picture to. Azure then reads it in the background."""
        if not site_key or not azure_jobs.enabled():
            raise HTTPException(404, "Background reading is off")
        count_site_read(user_id)
        try:
            return azure_jobs.upload_link(user_id)
        except OSError as e:
            raise azure_down(e) from e

    @app.get("/api/screenshots/{read_id}")
    def screenshot_result(read_id: Annotated[str, UrlPath(pattern=r"^[0-9a-f]{32}$")], user_id: User) -> Any:
        if not azure_jobs.enabled():
            raise HTTPException(404, "Background reading is off")
        try:
            return azure_jobs.result(user_id, read_id)
        except OSError as e:
            raise azure_down(e) from e

    @app.post("/api/screenshots")  # the fallback without Azure, such as on your own computer
    def read_screenshot(file: UploadFile, user_id: User) -> dict[str, Any]:
        """Returns the trades and positions found. It does not save them: the user checks them first."""
        if not site_key:
            raise HTTPException(404, "Reading screenshots is off")
        upload = file.file.read(MAX_SCREENSHOT_BYTES + 1)
        if len(upload) > MAX_SCREENSHOT_BYTES:
            raise HTTPException(413, "That file is too large")
        # The website turns every image into a JPEG before sending it. Checking both ends turns away
        # other files renamed .jpg and pictures cut off on the way.
        if not is_complete(upload):
            raise HTTPException(422, "That file isn't a complete JPEG image or PDF")
        count_site_read(user_id)
        try:
            return read_picture(upload, site_key)
        except screenshots.ReadError as e:
            raise HTTPException(502, str(e)) from e

    def trade_rows(events: list[db.Event]) -> list[dict[str, Any]]:
        return [_trade_out(e) for e in reversed(events) if isinstance(e, Trade)]

    @app.get("/api/trades")
    def list_trades(user_id: User) -> list[dict[str, Any]]:
        with engine.connect() as conn:
            return trade_rows(db.load(conn, user_id))

    def check_traded(symbol: str, user_id: int) -> None:
        with engine.connect() as conn:
            traded = {e.symbol for e in db.load(conn, user_id)}
        if symbol not in traded:  # only their own stocks, so this can't be used to fetch anything from Yahoo
            raise HTTPException(404, "You haven't traded that stock")

    @app.get("/api/stocks/{symbol}")
    def stock_candles(symbol: str, user_id: User, size: CandleSize = "1D") -> list[dict[str, Any]]:
        check_traded(symbol, user_id)
        return market.get_candles(symbol, size)

    @app.get("/api/stocks/{symbol}/earnings")
    def stock_earnings(symbol: str, user_id: User) -> dict[str, Any]:
        check_traded(symbol, user_id)
        return market.get_earnings(symbol)

    @app.get("/api/stocks/{symbol}/discussion")
    def stock_discussion(symbol: str, user_id: User) -> dict[str, Any]:
        check_traded(symbol, user_id)
        return discussion.get_discussion(symbol)

    def holdings(user_id: int) -> list[Holding]:
        with engine.connect() as conn:
            events = db.load(conn, user_id)
        return measure(events, get_histories({e.symbol for e in events}))

    @app.get("/api/portfolio")
    def portfolio(user_id: User) -> dict[str, Any]:
        """Everything the portfolio page shows, from one read of the user's trades."""
        with engine.connect() as conn:
            events = db.load(conn, user_id)
        held = measure(events, get_histories({e.symbol for e in events}))
        rows, rate = priced(held)
        return {
            "positions": rows,
            "dividends": dividend_rows(held),
            "trades": trade_rows(events),
            "rate": rate,
        }

    def events_at(user_id: int, account: str | None) -> tuple[list[db.Event], set[str]]:
        """What happened at one broker, or at all of them, and to which stocks."""
        with engine.connect() as conn:
            events = db.load(conn, user_id)
        symbols = {e.symbol for e in events if account is None or isinstance(e, Split) or e.account == account}
        events = [e for e in events if e.symbol in symbols and (account is None or isinstance(e, Split) or e.account == account)]
        return events, symbols

    @app.get("/api/performance/{day}")
    def performance_on(day: date, user_id: User, account: str | None = None) -> list[dict[str, Any]]:
        """How each stock did on one day."""
        events, symbols = events_at(user_id, account)
        return [dataclasses.asdict(m) for m in on_day(events, get_histories(symbols), get_closes(symbols), day)]

    @app.get("/api/performance")
    def performance(user_id: User, account: str | None = None, today: bool = False) -> dict[str, Any]:
        """The portfolio's value and profit on each past day, or through the latest one. The page adds up currencies."""
        events, symbols = events_at(user_id, account)
        histories = get_histories(symbols)
        latest: date | None = max((h.last_day for h in histories.values() if h), default=None)
        if today:
            zones = {s: h.timezone for s, h in histories.items() if h}
            days, lines, missing = intraday(events, histories, lambda wanted: market.get_ticks(wanted, zones))
            latest = days[-1] if days else None
        else:
            days, lines, missing = timeline(events, histories, get_closes(symbols))
        return {
            "days": days,
            "lines": {
                currency: {"value": [round(v, 2) for v in line.value], "profit": [round(v, 2) for v in line.profit]}
                for currency, line in lines.items()
            },
            "latest": latest,  # may be newer than the last of `days`
            "missing": missing,
        }

    @app.get("/api/positions")
    def positions(user_id: User) -> list[dict[str, Any]]:
        held = holdings(user_id)
        return position_rows(held, get_prices(open_symbols(held)))

    def priced(held: list[Holding]) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        """Every position, and the exchange rate to add them up with."""
        marks = get_prices(open_symbols(held) | {USD_SGD})
        return position_rows(held, marks), usd_sgd(marks.get(USD_SGD))

    def open_symbols(held: list[Holding]) -> set[str]:
        return {h.position.symbol for h in held if h.position.quantity != 0}

    def position_rows(held: list[Holding], marks: dict[str, Decimal | None]) -> list[dict[str, Any]]:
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
                    "last_day": h.last_day,
                    "last_ex_date": h.last_ex_date,
                    "net_pnl": now,
                    "day": now - h.day_start if now is not None and h.day_start is not None else None,
                    "day_base": h.day_base,
                    "ytd": now - h.year_start if now is not None and h.year_start is not None else None,
                }
            )
        return out

    @app.get("/api/dividends")
    def dividends(user_id: User) -> list[dict[str, Any]]:
        return dividend_rows(holdings(user_id))

    def dividend_rows(held: list[Holding]) -> list[dict[str, Any]]:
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
                "guessed": p.guessed,
            }
            for h in held
            for p in h.payments
        ]
        return sorted(rows, key=lambda r: r["ex_date"], reverse=True)

    @app.get("/api/search")
    def search(q: Annotated[str, Query(min_length=2, max_length=40)], user_id: User) -> list[dict[str, str]]:
        found = market.search(q)
        if found:
            return found
        with engine.connect() as conn:  # Yahoo can't handle typos
            return db.find_similar(conn, q)

    def held_by(conn: Connection, user_id: int) -> list[str]:
        return sorted({symbol for (_, symbol), p in db.rebuild(conn, user_id).positions.items() if p.quantity != 0})

    def followed(user_id: int) -> tuple[list[str], list[str]]:
        """This user's watchlist (what they hold, unless they took it off, then what they added), and what they hold."""
        with engine.connect() as conn:
            held = held_by(conn, user_id)
            chosen = db.get_watchlist(conn, user_id)
        own = [s for s in held if chosen.get(s, True)][:MAX_WATCHED]
        return own + [s for s, on in chosen.items() if on and s not in own], held

    @app.get("/api/watchlist")
    def get_watchlist(user_id: User) -> dict[str, Any]:
        own, held = followed(user_id)
        return {"symbols": own, "held": held, "indices": market.get_quotes(own)}

    @app.get("/api/earnings")
    def get_earnings(user_id: User) -> list[dict[str, Any]]:
        """When each stock on the user's watchlist reports next, and its latest result."""
        own, held = followed(user_id)
        names = {q["symbol"]: q["name"] for q in market.get_quotes(own)}
        return [
            {
                "symbol": symbol,
                "name": names.get(symbol, symbol),
                "held": symbol in held,
                "next": e["next"],
                "last": e["past"][0] if e["past"] else None,
                "failed": e["failed"],
            }
            for symbol, e in zip(own, market.get_all_earnings(own), strict=True)
        ]

    @app.get("/api/events")
    def market_events(user_id: User) -> dict[str, Any]:
        """Market holidays where this user holds stocks, and important US economic news."""
        with engine.connect() as conn:
            symbols = held_by(conn, user_id)
        now = datetime.now(UTC)
        return {
            "closures": market_calendar.get_closures(market_calendar.markets_of(symbols), now),
            "news": market_calendar.get_news(now),
        }

    @app.get("/api/news")
    def get_news(user_id: User) -> dict[str, Any]:
        """Stories about the user's own symbols and about the general ones. The website filters them."""
        own = tracked(user_id)
        symbols = [*(t["symbol"] for t in own), *market.NEWS_SYMBOLS, *market.list_common()]
        return {"tracked": own, "news": market.get_news(list(dict.fromkeys(symbols)))}

    def tracked(user_id: int) -> list[dict[str, str]]:
        own, _ = followed(user_id)
        names = {q["symbol"]: q["name"] for q in market.get_quotes(own)}
        return [{"symbol": s, "name": names.get(s, s)} for s in own]

    @app.put("/api/watchlist/{symbol}")
    def watch(symbol: str, user_id: User) -> dict[str, str]:
        with engine.connect() as conn:
            if sum(db.get_watchlist(conn, user_id).values()) >= MAX_WATCHED:
                raise HTTPException(409, f"You can star up to {MAX_WATCHED} markets. Remove one first.")
        if len(symbol) > 30 or (symbol not in market.list_common() and not market.get_quotes([symbol])):
            raise HTTPException(404, "That market isn't available")
        with engine.begin() as conn:
            db.watch(conn, user_id, symbol)
        return {"status": "ok"}

    @app.delete("/api/watchlist/{symbol}")
    def unwatch(symbol: str, user_id: User) -> dict[str, str]:
        with engine.begin() as conn:
            if symbol in held_by(conn, user_id):  # it would come straight back, so remember the choice
                db.watch(conn, user_id, symbol, hidden=True)
            else:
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

    def read_file(user_id: int, file: telegram.File) -> str:
        """Passes a file from Telegram on to Azure, and answers with the page to check it on. Nothing is saved here."""
        if not bot_token or not site_key or not azure_jobs.enabled():
            return "I can't read files right now. Please upload it on the website."
        if file.get("mime_type") not in ("application/pdf", "image/jpeg"):
            return "I can only read PDFs and photos. Please send a picture as a photo, not as a file."
        too_large = "That file is too large. The limit is 3.5 MB."
        if file.get("file_size", 0) > MAX_SCREENSHOT_BYTES:
            return too_large
        data = telegram.download(bot_token, file, MAX_SCREENSHOT_BYTES)
        if len(data) > MAX_SCREENSHOT_BYTES:
            return too_large
        if not is_complete(data):
            return "That file isn't a complete picture or PDF. Please send it again."
        try:
            count_site_read(user_id)
        except HTTPException as e:
            return str(e.detail)
        link = azure_jobs.upload_link(user_id)
        azure_jobs.upload(link["url"], data)
        page = f"{site or 'http://localhost:5173'}/#/review/{link['id']}"  # localhost: your own computer, where no site is set
        return f"I'm reading your file, which can take a minute or two. Check the lines and save them here:\n{page}"

    def find_symbol(words: str, user_id: int) -> str | None:
        matches = [m["symbol"] for m in search(words, user_id)] if len(words) > 1 else []
        return words.upper() if words.upper() in matches else next(iter(matches), None)

    def news_filter(user_id: int) -> tuple[list[dict[str, str]], set[str]]:
        """What the user can tick, and what they left unticked. Stocks added later start ticked."""
        with engine.connect() as conn:
            hidden = db.get_news_hidden(conn, user_id)
        return tracked(user_id), {telegram.GENERAL} if hidden is None else set(hidden)

    def my_news(user_id: int) -> telegram.Answer:
        listed, hidden = news_filter(user_id)
        chosen = [t for t in listed if t["symbol"] not in hidden]
        general = telegram.GENERAL not in hidden or not chosen
        names = "Your stocks" if len(chosen) == len(listed) else ", ".join(t["name"] for t in chosen)
        if len(chosen) < len(listed) and len(chosen) > 4:
            names = f"{len(chosen)} of your stocks"
        title = ("Market news" if not chosen else f"{names} and the market") if general else f"{names} in the news"
        market_wide = [s for s in (*market.NEWS_SYMBOLS, *market.list_common()) if s not in hidden] if general else []
        symbols = list(dict.fromkeys([*(t["symbol"] for t in chosen), *market_wide]))
        return telegram.news(market.get_news(symbols), title), telegram.news_buttons()

    def save_news_filter(hidden: set[str], user_id: int) -> telegram.Answer:
        known = {telegram.GENERAL, *followed(user_id)[0]}
        with engine.begin() as conn:
            db.set_news_hidden(conn, user_id, sorted(hidden & known))
        return my_news(user_id)

    def filtered_news(words: str, user_id: int) -> telegram.Answer:
        """/news general, /news AAPL, /news AAPL KO, or /news apple, coca cola"""
        if words.lower() == telegram.GENERAL:
            return telegram.news(get_news(user_id)["news"], "All news"), telegram.news_buttons()
        own = set(followed(user_id)[0])
        parts = words.upper().split()
        if "," in words or not own.issuperset(parts):  # else a list of their own symbols, which needs no lookup
            parts = [p.strip() for p in words.split(",") if p.strip()]
        found = {p: p.upper() if p.upper() in own else find_symbol(p, user_id) for p in parts[:MAX_NEWS_FILTERS]}
        if missing := [p for p, symbol in found.items() if not symbol]:
            sorry = f"I couldn't find {', '.join(missing)}. Try the symbol, such as /news AAPL or /news AAPL, KO"
            return sorry, telegram.news_buttons()
        symbols = list(dict.fromkeys(s for s in found.values() if s))
        shown = telegram.news(market.get_news(symbols), f"News about {', '.join(symbols)}")
        return shown, telegram.news_buttons([s for s in symbols if s not in own])

    def add_to_watchlist(symbol: str, user_id: int) -> telegram.Answer:
        try:
            watch(symbol, user_id)
        except HTTPException as e:  # full, or not a market
            return str(e.detail)
        return f"Added {symbol} to your watchlist.", telegram.news_buttons()

    uploading: dict[int, float] = {}  # when each chat last sent /upload. In memory, like the failed logins

    def bot_reply(chat_id: int, text: str, file: telegram.File | None = None) -> telegram.Answer:
        command, _, words = text.strip().partition(" ")
        command, rest = command.partition("@")[0].lower(), words.strip()[:40]
        try:
            with engine.begin() as conn:
                if command == "/start" and rest and db.finish_telegram(conn, rest, chat_id):
                    return f"{telegram.WELCOME}\n\n{telegram.HELP}"
                user_id = db.telegram_user(conn, chat_id)
                if user_id is None:
                    return f"That link has expired or was already used. {telegram.CONNECT}" if rest else telegram.CONNECT
                if command == "/disconnect" and not file:
                    db.stop_telegram(conn, user_id)
                    return "Disconnected. This chat can no longer see your portfolio."
            if command == "/upload":  # on its own, or as the file's caption
                uploading[chat_id] = time.monotonic()
            if file:
                waiting = chat_id in uploading and time.monotonic() - uploading[chat_id] < UPLOAD_SECONDS
                return read_file(user_id, file) if waiting else telegram.UPLOAD_FIRST
            if command == "/upload":
                return telegram.UPLOAD
            if command == "/portfolio":
                return telegram.portfolio(*priced(holdings(user_id)), "SGD" if rest.upper() == "SGD" else "USD")
            if command == "/events":
                return telegram.events(**market_events(user_id))
            if command == "/dividends":
                return telegram.dividends(dividends(user_id))
            if command == "/news" and rest:
                return filtered_news(rest, user_id)
            if command == "/news":
                return my_news(user_id)
            if command == "/filter":
                return telegram.CHOOSE, telegram.filter_buttons(*news_filter(user_id))
            if command == "/save":  # with what was left unticked
                return save_news_filter(set(words.split()), user_id)
            if command == "/find":
                return telegram.matches(search(rest, user_id) if len(rest) > 1 else []) if rest else telegram.ask_company()
            if command == "/watch" and rest:
                return add_to_watchlist(rest.upper(), user_id)
            if command == "/price" and rest:
                symbol = find_symbol(rest, user_id)
                return telegram.price(next(iter(market.get_quotes([symbol])), None) if symbol else None)
            return telegram.HELP
        except Exception as e:  # an error here would make Telegram send the same message again and again
            logger.error("Telegram reply failed: %s", type(e).__name__)
            return "Something went wrong on our side. Please try again in a minute."

    bot = telegram.Bot(bot_token, bot_reply) if bot_token else None
    bot_secret = hmac.new(session_secret.encode(), b"telegram webhook", hashlib.sha256).hexdigest()
    if bot:
        bot.start(f"{site}/api/telegram/webhook" if site else None, bot_secret)

    @app.post("/api/telegram/webhook")
    def telegram_webhook(
        update: dict[str, Any], x_telegram_bot_api_secret_token: Annotated[str, Header()] = ""
    ) -> dict[str, Any]:
        if not bot or not hmac.compare_digest(x_telegram_bot_api_secret_token.encode(), bot_secret.encode()):
            raise HTTPException(403, "Not from Telegram")
        return bot.answer(update) or {}

    @app.get("/api/telegram")
    def telegram_status(user: SessionUser, user_id: User) -> dict[str, bool]:
        with engine.connect() as conn:
            return {"available": bot is not None, "connected": db.has_telegram(conn, user_id, user["session_version"])}

    @app.post("/api/telegram")
    def telegram_connect(user: SessionUser, user_id: User) -> dict[str, str]:
        name = bot.name() if bot else None
        if not name:
            raise HTTPException(503, "Telegram isn't available right now")
        with engine.begin() as conn:
            return {"url": f"https://t.me/{name}?start={db.start_telegram(conn, user_id, user['session_version'])}"}

    @app.delete("/api/telegram")
    def telegram_disconnect(user_id: User) -> dict[str, bool]:
        with engine.begin() as conn:
            db.stop_telegram(conn, user_id)
        return {"ok": True}

    if WEB_DIST.exists():  # production: the built React app; in dev, Vite serves it instead
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            return FileResponse(WEB_DIST / "index.html", headers={"Content-Security-Policy": CONTENT_POLICY})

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
