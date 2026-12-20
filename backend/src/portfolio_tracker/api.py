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

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import Engine, create_engine
from starlette.middleware.sessions import SessionMiddleware

from portfolio_tracker import prices
from portfolio_tracker.passwords import DUMMY_HASH, hash_password, verify_password
from portfolio_tracker.portfolio import db
from portfolio_tracker.portfolio.models import PortfolioError, Side, Trade

WEB_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"


class TradeIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9.\-^=]+$")
    side: Side
    quantity: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    price: Decimal = Field(ge=0, max_digits=20, decimal_places=8)
    fee: Decimal = Field(default=Decimal(0), ge=0, max_digits=20, decimal_places=8)
    currency: Literal["USD", "SGD"] = "USD"
    account: str = Field(default="main", min_length=1, max_length=40)
    ts: datetime | None = None  # defaults to now
    notes: str = Field(default="", max_length=2000)


class Login(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class Register(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    name: str = Field(default="", max_length=100)
    invite: str = Field(default="", max_length=100)


class ChangePassword(BaseModel):
    current: str = Field(min_length=1, max_length=200)
    new: str = Field(min_length=8, max_length=200)


class ResetPassword(BaseModel):
    email: EmailStr


MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 15 * 60


def create_app(
    database_url: str | None = None,
    session_secret: str | None = None,
    get_prices: Callable[[set[str]], dict[str, Decimal | None]] = prices.get_prices,
) -> FastAPI:
    database_url = database_url or os.environ.get("PT_DATABASE_URL")
    session_secret = session_secret or os.environ.get("PT_SESSION_SECRET")
    if not database_url:
        raise RuntimeError("PT_DATABASE_URL is not set")
    if not session_secret or session_secret == "change-me":  # the .env.example value: anyone could forge logins
        raise RuntimeError("PT_SESSION_SECRET must be set to a random value")
    engine: Engine = create_engine(database_url, pool_pre_ping=True)

    app = FastAPI(title="Portfolio Tracker")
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

    # shortcut: failed-login counts live in this process's memory; move to Redis if you run several app instances.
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
        with engine.begin() as conn:  # raising in here rolls back, so a failed sign-up doesn't use up the code
            # The very first account needs no code: nobody exists yet to create one.
            # Checked before the email, so people without a code can't find out who has an account.
            if db.has_users(conn) and not db.use_invite(conn, body.invite.strip()):
                raise HTTPException(403, "That invite code is missing, used or expired. Ask the admin for a new one.")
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

    @app.post("/api/admin/invites", status_code=201)
    def create_invite(admin_id: Admin) -> dict[str, str]:
        with engine.begin() as conn:
            return {"code": db.create_invite(conn, admin_id)}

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
            trade = Trade(
                id=str(uuid.uuid4()),
                ts=body.ts or datetime.now(UTC),
                account=body.account,
                symbol=body.symbol.upper(),
                side=body.side,
                quantity=body.quantity,
                price=body.price,
                currency=body.currency,
                fee=body.fee,
                tags=(body.notes,) if body.notes else (),
            )
            with engine.begin() as conn:
                # Dry-run on the user's current book first, so a bad trade (e.g. currency mismatch) is never stored.
                db.rebuild(conn, user_id).apply(trade)
                db.append(conn, user_id, trade)
        except PortfolioError as e:
            raise HTTPException(422, str(e)) from e
        return _trade_out(trade)

    @app.get("/api/trades")
    def list_trades(user_id: User) -> list[dict[str, Any]]:
        with engine.connect() as conn:
            events = db.load(conn, user_id)
        return [_trade_out(e) for e in reversed(events) if isinstance(e, Trade)]

    @app.get("/api/positions")
    def positions(user_id: User) -> list[dict[str, Any]]:
        with engine.connect() as conn:
            book = db.rebuild(conn, user_id)
        marks = get_prices({p.symbol for p in book.positions.values() if p.quantity != 0})
        out = []
        for p in book.positions.values():
            mark = marks.get(p.symbol)
            out.append(
                {
                    "account": p.account,
                    "symbol": p.symbol,
                    "currency": p.currency,
                    "quantity": p.quantity,
                    "average_cost": p.average_cost,
                    "price": mark,
                    "market_value": p.quantity * mark if mark is not None else None,
                    "realised": p.realised,
                    "unrealised": p.unrealised(mark) if mark is not None else None,
                    "fees": p.fees,
                    "dividends": p.dividends,
                    "net_pnl": p.net_pnl(mark) if mark is not None else None,
                }
            )
        return out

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
