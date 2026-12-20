import uuid
from collections.abc import Callable
from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from portfolio_tracker import api
from portfolio_tracker.api import create_app
from portfolio_tracker.portfolio.performance import History

PRICES = {"AAPL": D("130"), "D05.SI": D("40"), "KO": D("70")}
HISTORIES = {
    "KO": History(
        timezone="America/New_York",
        last_day=date(2026, 12, 18),
        previous_close=D("68"),
        year=2026,
        year_end_close=D("60"),
        dividends=((date(2026, 6, 12), D("0.5")),),
        splits=(),
        ex_date=date(2027, 3, 12),
        pay_date=date(2027, 4, 1),
    )
}


@pytest.fixture(autouse=True)
def fake_markets(monkeypatch: pytest.MonkeyPatch) -> None:
    known = {"^STI": "Straits Times Index", "^VIX": "VIX"}
    monkeypatch.setattr(api.market, "get_news", lambda symbols: [{"symbol": s} for s in symbols])
    monkeypatch.setattr(api.market, "list_common", lambda: known)
    monkeypatch.setattr(api.market, "get_quotes", lambda symbols: [{"symbol": s} for s in symbols if s.startswith("^")])


@pytest.fixture
def app(pg_url: str) -> Any:
    return create_app(
        pg_url,
        "test-secret",
        get_prices=lambda syms: {s: PRICES.get(s) for s in syms},
        get_market=lambda: {"indices": [], "news": []},
        get_histories=lambda syms: {s: HISTORIES.get(s) for s in syms},
    )


def client(app: Any) -> TestClient:
    return TestClient(app, base_url="https://testserver")  # https: session cookie is https_only


def new_email(who: str) -> str:
    return f"{who}-{uuid.uuid4().hex[:8]}@example.com"  # unique per test run


@pytest.fixture
def login(app: Any) -> Callable[[str], TestClient]:
    def make(who: str) -> TestClient:
        c = client(app)
        r = c.post("/api/auth/register", json={"email": new_email(who), "password": "correct horse"})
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
    return client.post(
        "/api/trades", json={"symbol": symbol, "side": "BUY", "quantity": qty, "price": price, "account": "main", **kw}
    )


def test_requires_login(app: Any) -> None:
    c = client(app)
    assert c.get("/api/positions").status_code == 401
    assert buy(c).status_code == 401
    assert c.get("/api/market").json() == {"indices": [], "news": []}  # the home page is public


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


def test_chart_is_public_and_only_for_known_markets(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api.market, "get_candles", lambda symbol, size: [{"asked": f"{symbol} {size}"}])
    assert client(app).get("/api/market/^STI?size=1D").json() == [{"asked": "^STI 1D"}]
    assert client(app).get("/api/market/NOPE").status_code == 404
    assert client(app).get("/api/market/^STI?size=2D").status_code == 422


def test_stock_chart_only_for_stocks_you_traded(
    app: Any, login: Callable[[str], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api.market, "get_candles", lambda symbol, size: [{"asked": f"{symbol} {size}"}])
    quinn, rita = login("quinn"), login("rita")
    buy(quinn)
    assert quinn.get("/api/stocks/AAPL?size=1W").json() == [{"asked": "AAPL 1W"}]
    assert quinn.get("/api/stocks/TSLA").status_code == 404
    assert rita.get("/api/stocks/AAPL").status_code == 404
    assert client(app).get("/api/stocks/AAPL").status_code == 401


def test_screenshot_is_read_but_not_saved_and_limited(app: Any, pg_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    found = {"broker": "moomoo", "trades": [{"symbol": "AAPL", "side": "BUY", "quantity": "1", "price": "2"}]}
    answers: list[Any] = [found, api.screenshots.ReadError("unreadable")]

    def read(jpeg: bytes) -> Any:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(api, "MAX_READS_PER_USER", 2)
    c = client(create_app(pg_url, "test-secret", read_trades=read))
    jpeg = {"file": ("s.jpg", b"\xff\xd8\xff rest")}
    assert c.post("/api/screenshots", files=jpeg).status_code == 401
    c.post("/api/auth/register", json={"email": new_email("sam"), "password": "long enough"})
    assert c.get("/api/screenshots").json() == {"enabled": True}
    assert c.post("/api/screenshots", files={"file": ("s.svg", b"<svg>")}).status_code == 422
    assert c.post("/api/screenshots", files=jpeg).json() == found
    assert c.get("/api/trades").json() == []  # the user confirms first
    assert c.post("/api/screenshots", files=jpeg).status_code == 502
    assert c.post("/api/screenshots", files=jpeg).status_code == 429
    monkeypatch.setattr(api, "MAX_READS_PER_USER", 99)
    monkeypatch.setattr(api, "MAX_READS_PER_SITE", 0)
    assert c.post("/api/screenshots", files=jpeg).status_code == 429
    monkeypatch.setattr(api, "MAX_SCREENSHOT_BYTES", 3)
    assert c.post("/api/screenshots", files=jpeg).status_code == 413

    off = client(app)  # no key set
    off.post("/api/auth/register", json={"email": new_email("tia"), "password": "long enough"})
    assert off.get("/api/screenshots").json() == {"enabled": False}
    assert off.post("/api/screenshots", files=jpeg).status_code == 503


def test_brokers_are_kept_apart(login: Callable[[str], TestClient]) -> None:
    c = login("wes")
    assert buy(c, qty="10", account=" Tiger Brokers ").status_code == 201
    assert buy(c, qty="3", account="moomoo").status_code == 201
    assert buy(c, qty="5", account="tiger brokers").json()["account"] == "Tiger Brokers"
    held = {p["account"]: D(p["quantity"]) for p in c.get("/api/positions").json()}
    assert held == {"Tiger Brokers": 15, "moomoo": 3}
    assert buy(c, account=" ").status_code == 422
    assert c.post("/api/trades", json={"symbol": "AAPL", "side": "BUY", "quantity": "1", "price": "1"}).status_code == 422


def test_day_year_and_dividends(login: Callable[[str], TestClient]) -> None:
    c = login("uma")
    assert buy(c, "KO", "10", "50", ts="2025-03-03T15:00:00Z", fee="1").status_code == 201
    [p] = c.get("/api/positions").json()
    assert (D(p["day"]), D(p["day_base"])) == (20, 680)
    assert (D(p["dividends"]), D(p["ytd"]), D(p["net_pnl"])) == (5, 105, 204)
    rows = c.get("/api/dividends").json()
    assert [(r["ex_date"], D(r["amount"]), r["upcoming"]) for r in rows] == [("2027-03-12", 5, True), ("2026-06-12", 5, False)]
    assert login("vic").get("/api/dividends").json() == []


def test_watchlist_is_saved_private_and_limited(
    app: Any, login: Callable[[str], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    olga, pete = login("olga"), login("pete")
    for symbol in ("^STI", "^STI", "^N300"):  # starring twice is harmless, and ^N300 is only found by searching
        assert olga.put(f"/api/watchlist/{symbol}").status_code == 200
    assert sorted(olga.get("/api/watchlist").json()["symbols"]) == ["^N300", "^STI"]
    assert {i["symbol"] for i in olga.get("/api/watchlist").json()["indices"]} == {"^N300", "^STI"}
    assert olga.put("/api/watchlist/NOPE").status_code == 404
    pete.delete("/api/watchlist/^STI")
    assert pete.get("/api/watchlist").json()["symbols"] == []
    olga.delete("/api/watchlist/^STI")
    assert olga.get("/api/watchlist").json()["symbols"] == ["^N300"]
    monkeypatch.setattr(api, "MAX_WATCHED", 1)
    assert olga.put("/api/watchlist/^STI").status_code == 409
    assert client(app).get("/api/watchlist").status_code == 401
    assert client(app).get("/api/search?q=nikkei").status_code == 401

    monkeypatch.setattr(api.market, "get_candles", lambda symbol, size: [])
    assert client(app).get("/api/market/^N300").status_code == 200  # someone starred it
    assert client(app).get("/api/market/^N500").status_code == 404


def test_feed_is_about_stocks_held_or_starred(login: Callable[[str], TestClient]) -> None:
    vera = login("vera")
    assert vera.get("/api/watchlist").json() == {"symbols": [], "held": [], "indices": [], "news": []}
    buy(vera, "KO")
    buy(vera, "AAPL")
    sell = {"symbol": "AAPL", "side": "SELL", "quantity": "10", "price": "120", "account": "main"}
    assert vera.post("/api/trades", json=sell).status_code == 201  # sold out: no longer held
    vera.put("/api/watchlist/^STI")
    feed = vera.get("/api/watchlist").json()
    assert (feed["held"], feed["symbols"]) == (["KO"], ["^STI"])
    assert [n["symbol"] for n in feed["news"]] == ["KO", "^STI"]


JPEG = {"file": ("chart.jpg", b"\xff\xd8\xff chart", "image/jpeg")}


def test_journal_is_private_and_links_only_to_your_own_trades(
    app: Any, login: Callable[[str], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    sam, tess = login("sam"), login("tess")
    trade = buy(sam).json()["id"]
    r = sam.post("/api/journal", files=JPEG, data={"symbol": "AAPL", "note": " Bounced off support ", "trade_id": trade})
    entry = r.json()["id"]
    [saved] = sam.get("/api/journal").json()
    assert (saved["id"], saved["symbol"], saved["note"], saved["trade_id"]) == (entry, "AAPL", "Bounced off support", trade)
    image = sam.get(f"/api/journal/{entry}/image")
    assert (image.content, image.headers["content-type"]) == (JPEG["file"][1], "image/jpeg")

    assert tess.get("/api/journal").json() == []
    assert tess.get(f"/api/journal/{entry}/image").status_code == 404
    assert tess.patch(f"/api/journal/{entry}", json={"note": "mine now"}).status_code == 404
    tess.delete(f"/api/journal/{entry}")
    assert tess.post("/api/journal", files=JPEG, data={"symbol": "AAPL", "trade_id": trade}).status_code == 422
    assert sam.post("/api/journal", files=JPEG, data={"symbol": "KO", "trade_id": trade}).status_code == 422
    assert client(app).get("/api/journal").status_code == 401

    assert sam.patch(f"/api/journal/{entry}", json={"note": "Sold too early"}).status_code == 200
    [edited] = sam.get("/api/journal").json()
    assert (edited["note"], edited["trade_id"]) == ("Sold too early", None)
    monkeypatch.setattr(api, "MAX_JOURNAL", 1)
    assert sam.post("/api/journal", files=JPEG, data={"symbol": "AAPL"}).status_code == 409
    sam.delete(f"/api/journal/{entry}")
    assert sam.get("/api/journal").json() == []


def test_journal_takes_only_small_jpegs(login: Callable[[str], TestClient]) -> None:
    uma = login("uma")
    for content, status in ((b"<script>", 422), (b"\xff\xd8\xff" + b"0" * api.MAX_CHART_BYTES, 413)):
        assert uma.post("/api/journal", files={"file": ("c.jpg", content)}, data={"symbol": "AAPL"}).status_code == status


def test_logout(app: Any, login: Callable[[str], TestClient]) -> None:
    c = login("erin")
    c.post("/api/auth/logout")
    assert c.get("/api/me").status_code == 401


def test_only_admins_can_use_admin_routes(app: Any, login: Callable[[str], TestClient]) -> None:
    for c, status in ((client(app), 401), (login("mallory"), 403)):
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


def test_sign_ups_are_limited(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "MAX_SIGNUPS", 2)

    def register() -> int:
        return client(app).post("/api/auth/register", json={"email": new_email("bot"), "password": "long enough"}).status_code

    assert [register(), register(), register()] == [201, 201, 429]
    monkeypatch.setattr(api, "SIGNUP_SECONDS", -1)  # an hour later
    assert register() == 201
