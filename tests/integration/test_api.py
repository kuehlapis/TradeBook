import uuid
from decimal import Decimal as D
from typing import Any

import pytest
from fastapi.testclient import TestClient

from portfolio_tracker.api import create_app

PRICES = {"AAPL": D("130"), "D05.SI": D("40")}


@pytest.fixture
def app(pg_url: str) -> Any:
    return create_app(pg_url, "test-secret", get_prices=lambda syms: {s: PRICES.get(s) for s in syms})


def client(app: Any) -> TestClient:
    return TestClient(app, base_url="https://testserver")  # https: session cookie is https_only


def login(app: Any, who: str) -> TestClient:
    c = client(app)
    email = f"{who}-{uuid.uuid4().hex[:8]}@example.com"  # unique per test run
    assert c.post("/api/auth/register", json={"email": email, "password": "correct horse"}).status_code == 201
    return c


def buy(client: TestClient, symbol: str = "AAPL", qty: str = "10", price: str = "100", **kw: str) -> Any:
    return client.post("/api/trades", json={"symbol": symbol, "side": "BUY", "quantity": qty, "price": price, **kw})


def test_requires_login(app: Any) -> None:
    c = client(app)
    assert c.get("/api/positions").status_code == 401
    assert buy(c).status_code == 401


def test_register_then_sign_in_again(app: Any) -> None:
    email = f"Frank-{uuid.uuid4().hex[:8]}@Example.com"
    assert client(app).post("/api/auth/register", json={"email": email, "password": "long enough"}).status_code == 201
    again = client(app)
    r = again.post("/api/auth/login", json={"email": email.lower(), "password": "long enough"})  # email case-insensitive
    assert r.status_code == 200
    assert again.get("/api/me").json()["email"] == email.lower()


def test_wrong_password_and_unknown_email_look_the_same(app: Any) -> None:
    email = f"gina-{uuid.uuid4().hex[:8]}@example.com"
    client(app).post("/api/auth/register", json={"email": email, "password": "long enough"})
    wrong = client(app).post("/api/auth/login", json={"email": email, "password": "nope"})
    unknown = client(app).post("/api/auth/login", json={"email": "nobody@example.com", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_duplicate_email_and_short_password_rejected(app: Any) -> None:
    email = f"hal-{uuid.uuid4().hex[:8]}@example.com"
    assert client(app).post("/api/auth/register", json={"email": email, "password": "long enough"}).status_code == 201
    assert client(app).post("/api/auth/register", json={"email": email, "password": "other one"}).status_code == 409
    assert client(app).post("/api/auth/register", json={"email": "x@example.com", "password": "short"}).status_code == 422


def test_lockout_after_repeated_failures(app: Any) -> None:
    email = f"ivy-{uuid.uuid4().hex[:8]}@example.com"
    client(app).post("/api/auth/register", json={"email": email, "password": "long enough"})
    for _ in range(5):
        client(app).post("/api/auth/login", json={"email": email, "password": "guess"})
    # Locked even with the right password, so guessing can't continue.
    assert client(app).post("/api/auth/login", json={"email": email, "password": "long enough"}).status_code == 429


def test_trade_then_live_pnl(app: Any) -> None:
    c = login(app, "alice")
    assert buy(c, fee="1").status_code == 201
    [p] = c.get("/api/positions").json()
    assert D(p["quantity"]) == 10
    assert D(p["price"]) == 130
    assert D(p["unrealised"]) == 300
    assert D(p["net_pnl"]) == 299
    assert c.get("/api/trades").json()[0]["symbol"] == "AAPL"


def test_users_cannot_see_each_other(app: Any) -> None:
    bob, carol = login(app, "bob"), login(app, "carol")
    buy(bob, symbol="D05.SI", currency="SGD")
    assert carol.get("/api/positions").json() == []
    assert carol.get("/api/trades").json() == []
    assert [p["symbol"] for p in bob.get("/api/positions").json()] == ["D05.SI"]


def test_invalid_trades_rejected_and_not_stored(app: Any) -> None:
    c = login(app, "dave")
    assert buy(c, qty="-1").status_code == 422
    assert buy(c, symbol="AAPL; DROP TABLE").status_code == 422
    buy(c)
    assert buy(c, currency="SGD").status_code == 422  # currency mismatch with the USD position
    assert len(c.get("/api/trades").json()) == 1


def test_logout(app: Any) -> None:
    c = login(app, "erin")
    c.post("/api/auth/logout")
    assert c.get("/api/me").status_code == 401
