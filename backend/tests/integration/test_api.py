import uuid
from collections.abc import Callable
from decimal import Decimal as D
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from portfolio_tracker.api import create_app
from portfolio_tracker.portfolio import db

PRICES = {"AAPL": D("130"), "D05.SI": D("40")}


@pytest.fixture
def app(pg_url: str) -> Any:
    return create_app(pg_url, "test-secret", get_prices=lambda syms: {s: PRICES.get(s) for s in syms})


def client(app: Any) -> TestClient:
    return TestClient(app, base_url="https://testserver")  # https: session cookie is https_only


def new_email(who: str) -> str:
    return f"{who}-{uuid.uuid4().hex[:8]}@example.com"  # unique per test run


@pytest.fixture
def invite(engine: Engine) -> Callable[[], str]:
    with engine.begin() as conn:
        admin_id = db.create_user(conn, new_email("inviter"), "I", "hash")
    assert admin_id is not None

    def make() -> str:
        with engine.begin() as conn:
            return db.create_invite(conn, admin_id)

    return make


@pytest.fixture
def login(app: Any, invite: Callable[[], str]) -> Callable[[str], TestClient]:
    def make(who: str) -> TestClient:
        c = client(app)
        r = c.post("/api/auth/register", json={"email": new_email(who), "password": "correct horse", "invite": invite()})
        assert r.status_code == 201
        return c

    return make


@pytest.fixture
def admin(login: Callable[[str], TestClient], engine: Engine) -> TestClient:
    c = login("admin")
    with engine.begin() as conn:
        conn.execute(text("UPDATE users SET is_admin = true WHERE id = :id"), {"id": c.get("/api/me").json()["id"]})
    return c


def buy(client: TestClient, symbol: str = "AAPL", qty: str = "10", price: str = "100", **kw: str) -> Any:
    return client.post("/api/trades", json={"symbol": symbol, "side": "BUY", "quantity": qty, "price": price, **kw})


def test_requires_login(app: Any) -> None:
    c = client(app)
    assert c.get("/api/positions").status_code == 401
    assert buy(c).status_code == 401


def test_register_then_sign_in_again(app: Any, invite: Callable[[], str]) -> None:
    email = f"Frank-{uuid.uuid4().hex[:8]}@Example.com"
    assert (
        client(app).post("/api/auth/register", json={"email": email, "password": "long enough", "invite": invite()}).status_code
        == 201
    )
    again = client(app)
    r = again.post("/api/auth/login", json={"email": email.lower(), "password": "long enough"})  # email case-insensitive
    assert r.status_code == 200
    assert again.get("/api/me").json()["email"] == email.lower()


def test_wrong_password_and_unknown_email_look_the_same(app: Any, invite: Callable[[], str]) -> None:
    email = f"gina-{uuid.uuid4().hex[:8]}@example.com"
    client(app).post("/api/auth/register", json={"email": email, "password": "long enough", "invite": invite()})
    wrong = client(app).post("/api/auth/login", json={"email": email, "password": "nope"})
    unknown = client(app).post("/api/auth/login", json={"email": "nobody@example.com", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_duplicate_email_and_short_password_rejected(app: Any, invite: Callable[[], str]) -> None:
    email = f"hal-{uuid.uuid4().hex[:8]}@example.com"
    assert (
        client(app).post("/api/auth/register", json={"email": email, "password": "long enough", "invite": invite()}).status_code
        == 201
    )
    assert (
        client(app).post("/api/auth/register", json={"email": email, "password": "other one", "invite": invite()}).status_code
        == 409
    )
    assert (
        client(app)
        .post("/api/auth/register", json={"email": "x@example.com", "password": "short", "invite": invite()})
        .status_code
        == 422
    )


def test_lockout_after_repeated_failures(app: Any, invite: Callable[[], str]) -> None:
    email = f"ivy-{uuid.uuid4().hex[:8]}@example.com"
    client(app).post("/api/auth/register", json={"email": email, "password": "long enough", "invite": invite()})
    for _ in range(5):
        client(app).post("/api/auth/login", json={"email": email, "password": "guess"})
    # Locked even with the right password, so guessing can't continue.
    assert client(app).post("/api/auth/login", json={"email": email, "password": "long enough"}).status_code == 429


def test_trade_then_live_pnl(app: Any, login: Callable[[str], TestClient]) -> None:
    c = login("alice")
    assert buy(c, fee="1").status_code == 201
    [p] = c.get("/api/positions").json()
    assert D(p["quantity"]) == 10
    assert D(p["price"]) == 130
    assert D(p["unrealised"]) == 300
    assert D(p["net_pnl"]) == 299
    assert c.get("/api/trades").json()[0]["symbol"] == "AAPL"


def test_users_cannot_see_each_other(app: Any, login: Callable[[str], TestClient]) -> None:
    bob, carol = login("bob"), login("carol")
    buy(bob, symbol="D05.SI", currency="SGD")
    assert carol.get("/api/positions").json() == []
    assert carol.get("/api/trades").json() == []
    assert [p["symbol"] for p in bob.get("/api/positions").json()] == ["D05.SI"]


def test_invalid_trades_rejected_and_not_stored(app: Any, login: Callable[[str], TestClient]) -> None:
    c = login("dave")
    assert buy(c, qty="-1").status_code == 422
    assert buy(c, symbol="AAPL; DROP TABLE").status_code == 422
    buy(c)
    assert buy(c, currency="SGD").status_code == 422  # currency mismatch with the USD position
    assert len(c.get("/api/trades").json()) == 1


def test_logout(app: Any, login: Callable[[str], TestClient]) -> None:
    c = login("erin")
    c.post("/api/auth/logout")
    assert c.get("/api/me").status_code == 401


def test_invite_required_and_single_use(app: Any, admin: TestClient) -> None:
    def register(email: str, code: str) -> int:
        return (
            client(app).post("/api/auth/register", json={"email": email, "password": "long enough", "invite": code}).status_code
        )

    code = admin.post("/api/admin/invites").json()["code"]
    taken = admin.get("/api/me").json()["email"]
    assert register(new_email("jo"), "") == 403
    assert register(taken, "wrong") == 403  # not 409: no code, no hint that the email exists
    assert register(taken, code) == 409  # a failed sign-up leaves the code usable
    assert register(new_email("jo"), code) == 201
    assert register(new_email("kim"), code) == 403


def test_expired_invite_rejected(app: Any, invite: Callable[[], str], engine: Engine) -> None:
    code = invite()
    with engine.begin() as conn:
        conn.execute(text("UPDATE invites SET created_at = now() - interval '8 days' WHERE used_at IS NULL"))
    r = client(app).post("/api/auth/register", json={"email": new_email("lee"), "password": "long enough", "invite": code})
    assert r.status_code == 403


def test_only_admins_can_use_admin_routes(app: Any, login: Callable[[str], TestClient]) -> None:
    for c, status in ((client(app), 401), (login("mallory"), 403)):
        assert c.post("/api/admin/invites").status_code == status
        assert c.post("/api/admin/reset-password", json={"email": "x@example.com"}).status_code == status


def test_password_reset(app: Any, admin: TestClient, login: Callable[[str], TestClient]) -> None:
    nina = login("nina")
    email = nina.get("/api/me").json()["email"]
    for _ in range(5):
        client(app).post("/api/auth/login", json={"email": email, "password": "guess"})
    temp = admin.post("/api/admin/reset-password", json={"email": email}).json()["temporary_password"]
    assert nina.get("/api/me").status_code == 401  # signed out everywhere

    again = client(app)
    assert again.post("/api/auth/login", json={"email": email, "password": "correct horse"}).status_code == 401
    assert again.post("/api/auth/login", json={"email": email, "password": temp}).status_code == 200  # lockout cleared
    assert again.get("/api/trades").status_code == 403  # must choose a new password first
    assert again.post("/api/auth/password", json={"current": temp, "new": temp}).status_code == 422
    assert again.post("/api/auth/password", json={"current": "wrong", "new": "my own password"}).status_code == 401
    assert again.post("/api/auth/password", json={"current": temp, "new": "my own password"}).status_code == 200
    assert again.get("/api/trades").status_code == 200


def test_reset_refused_for_admins_and_unknown_emails(admin: TestClient) -> None:
    own = admin.get("/api/me").json()["email"]
    assert admin.post("/api/admin/reset-password", json={"email": own}).status_code == 403
    assert admin.post("/api/admin/reset-password", json={"email": "nobody@example.com"}).status_code == 404


def test_first_account_needs_no_invite(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db, "has_users", lambda conn: False)
    assert (
        client(app).post("/api/auth/register", json={"email": new_email("first"), "password": "long enough"}).status_code == 201
    )
