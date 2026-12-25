import dataclasses
import uuid
from calendar import timegm
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError

from portfolio_tracker import api
from portfolio_tracker.api import create_app
from portfolio_tracker.portfolio.performance import History

PRICES = {"AAPL": D("130"), "D05.SI": D("40"), "KO": D("70"), "USDSGD=X": D("1.3")}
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
    monkeypatch.setattr(api.market, "get_news", lambda symbols: [{"symbols": [s]} for s in symbols])
    monkeypatch.setattr(api.market, "list_common", lambda: known)
    monkeypatch.setattr(
        api.market, "get_quotes", lambda symbols: [{"symbol": s, "name": s} for s in symbols if s.startswith("^")]
    )


@pytest.fixture
def app(pg_url: str) -> Any:
    return create_app(
        pg_url,
        "test-secret",
        get_prices=lambda syms: {s: PRICES.get(s) for s in syms},
        get_market=lambda: {"indices": [], "news": []},
        get_histories=lambda syms: {s: HISTORIES.get(s) for s in syms},
        get_closes=lambda syms, day=None: {
            s: [(date(2026, 12, 17), 68.0), (date(2026, 12, 18), 69.0)] if s == "KO" else None for s in syms
        },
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
    assert c.get("/api/portfolio").status_code == 401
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


def test_screenshot_is_read_and_nothing_is_saved(pg_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    found = {"broker": "moomoo", "trades": [{"symbol": "AAPL", "side": "BUY", "quantity": "1", "price": "2"}]}
    keys: list[str] = []

    def read(jpeg: bytes, key: str) -> Any:
        keys.append(key)
        if b"unreadable" in jpeg:
            raise api.screenshots.ReadError("not readable")
        return found

    monkeypatch.setenv("GEMINI_API_KEY", "the-sites-key")
    c = client(create_app(pg_url, "test-secret", read_picture=read))
    jpeg = {"file": ("s.jpg", b"\xff\xd8\xff rest\xff\xd9")}
    assert c.post("/api/screenshots", files=jpeg).status_code == 401
    c.post("/api/auth/register", json={"email": new_email("sam"), "password": "long enough"})
    assert c.post("/api/screenshots", files={"file": ("s.svg", b"<svg>")}).status_code == 422
    assert c.post("/api/screenshots", files={"file": ("s.jpg", b"\xff\xd8\xff cut off")}).status_code == 422
    assert c.post("/api/screenshots", files={"file": ("s.pdf", b"%PDF-1.7 cut off")}).status_code == 422
    assert keys == []
    assert c.post("/api/screenshots", files={"file": ("s.pdf", b"%PDF-1.7 rest\n%%EOF\n")}).json() == found
    keys.clear()
    assert c.post("/api/screenshots", files=jpeg).json() == found
    assert keys == ["the-sites-key"]
    assert c.get("/api/trades").json() == []  # the user confirms first
    assert c.post("/api/screenshots", files={"file": ("s.jpg", b"\xff\xd8\xff unreadable\xff\xd9")}).status_code == 502
    monkeypatch.setattr(api, "MAX_SCREENSHOT_BYTES", 3)
    assert c.post("/api/screenshots", files=jpeg).status_code == 413


def test_screenshots_are_off_without_a_key(pg_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    c = client(create_app(pg_url, "test-secret", read_picture=lambda jpeg, key: {}))
    c.post("/api/auth/register", json={"email": new_email("tom"), "password": "long enough"})
    assert c.get("/api/screenshots").json() == {"shared": False}
    jpeg = {"file": ("s.jpg", b"\xff\xd8\xff rest\xff\xd9")}
    assert c.post("/api/screenshots", files=jpeg).status_code == 404
    monkeypatch.setattr(api.azure_jobs, "enabled", lambda: True)
    assert c.post("/api/screenshots/uploads").status_code == 404


def test_azure_reads_are_limited_and_belong_to_one_user(pg_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "the-sites-key")
    monkeypatch.setattr(api, "MAX_READS_PER_USER", 1)
    monkeypatch.setattr(api, "MAX_READS_PER_SITE", 10**6)
    monkeypatch.setattr(api.azure_jobs, "enabled", lambda: False)
    monkeypatch.setattr(api.azure_jobs, "upload_link", lambda user_id: {"id": "a" * 32, "url": f"https://blob/{user_id}"})
    monkeypatch.setattr(api.azure_jobs, "result", lambda user_id, read_id: {"status": "pending", "asked": [user_id, read_id]})
    c = client(create_app(pg_url, "test-secret"))
    read = f"/api/screenshots/{'a' * 32}"
    assert (c.post("/api/screenshots/uploads").status_code, c.get(read).status_code) == (401, 401)
    me = c.post("/api/auth/register", json={"email": new_email("uma"), "password": "long enough"}).json()["id"]
    assert (c.post("/api/screenshots/uploads").status_code, c.get(read).status_code) == (404, 404)  # Azure isn't set up
    monkeypatch.setattr(api.azure_jobs, "enabled", lambda: True)
    assert c.post("/api/screenshots/uploads").json() == {"id": "a" * 32, "url": f"https://blob/{me}"}
    assert c.post("/api/screenshots/uploads").status_code == 429
    assert c.get(read).json() == {"status": "pending", "asked": [me, "a" * 32]}
    for bad in ("a" * 31, "A" * 32, "uploads"):
        assert c.get(f"/api/screenshots/{bad}").status_code == 422


def test_azure_being_down_is_a_plain_message(
    pg_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def down(*_: Any) -> Any:
        raise TimeoutError("secret-host")

    monkeypatch.setenv("GEMINI_API_KEY", "the-sites-key")
    monkeypatch.setattr(api, "MAX_READS_PER_SITE", 10**6)
    monkeypatch.setattr(api.azure_jobs, "enabled", lambda: True)
    monkeypatch.setattr(api.azure_jobs, "upload_link", down)
    monkeypatch.setattr(api.azure_jobs, "result", down)
    c = client(create_app(pg_url, "test-secret"))
    c.post("/api/auth/register", json={"email": new_email("vic"), "password": "long enough"})
    for answer in (c.post("/api/screenshots/uploads"), c.get(f"/api/screenshots/{'a' * 32}")):
        assert (answer.status_code, "available" in answer.json()["detail"]) == (502, True)
    assert "TimeoutError" in caplog.text and "secret-host" not in caplog.text


def test_files_uploaded_together_cannot_pass_the_limit(pg_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "the-sites-key")
    monkeypatch.setattr(api, "MAX_READS_PER_USER", 2)
    monkeypatch.setattr(api, "MAX_READS_PER_SITE", 10**6)
    c = client(create_app(pg_url, "test-secret", read_picture=lambda upload, key: {}))
    c.post("/api/auth/register", json={"email": new_email("zed"), "password": "long enough"})
    pdf = {"file": ("s.pdf", b"%PDF-1.7 rest %%EOF")}
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: c.post("/api/screenshots", files=pdf).status_code, range(8)))
    assert sorted(codes) == [200] * 2 + [429] * 6


def test_screenshot_reads_are_limited(pg_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    keys: list[str] = []
    monkeypatch.setenv("GEMINI_API_KEY", "the-sites-key")
    monkeypatch.setattr(api, "MAX_READS_PER_USER", 2)
    monkeypatch.setattr(api, "MAX_READS_PER_SITE", 10**6)
    c = client(create_app(pg_url, "test-secret", read_picture=lambda jpeg, key: keys.append(key) or {}))
    jpeg = {"file": ("s.jpg", b"\xff\xd8\xff rest\xff\xd9")}
    c.post("/api/auth/register", json={"email": new_email("yan"), "password": "long enough"})
    assert c.get("/api/screenshots").json() == {"shared": True}  # says that there is one, never what it is
    assert [c.post("/api/screenshots", files=jpeg).status_code for _ in range(3)] == [200, 200, 429]
    assert keys == ["the-sites-key", "the-sites-key"]
    monkeypatch.setattr(api, "MAX_READS_PER_USER", 99)
    monkeypatch.setattr(api, "MAX_READS_PER_SITE", 0)
    assert c.post("/api/screenshots", files=jpeg).status_code == 429


def test_failures_are_plain_messages_that_give_nothing_away(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    c = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
    c.post("/api/auth/register", json={"email": new_email("zed"), "password": "long enough"})

    def fail(error: Exception) -> Any:
        def broken(*_: Any) -> Any:
            raise error

        monkeypatch.setattr(api.db, "list_journal", broken)
        return c.get("/api/journal")

    down = fail(OperationalError("SELECT secret", {}, Exception("host db.internal")))
    assert (down.status_code, "database" in down.json()["detail"]) == (503, True)
    bug = fail(RuntimeError("secret detail"))
    assert (bug.status_code, "went wrong" in bug.json()["detail"]) == (500, True)
    assert "secret" not in down.text + bug.text
    assert "internal" not in down.text


def test_editing_a_trade(login: Callable[[str], TestClient], pg_url: str) -> None:
    ada, bob = login("ada"), login("bob")
    first = buy(ada, "AAPL", "10", "100", account="tigr", ts="2026-01-05T10:00:00Z").json()
    buy(ada, "KO", account="Tiger")
    url = f"/api/trades/{first['id']}"
    body = {"symbol": "AAPL", "side": "BUY", "quantity": "12", "price": "101.5", "account": "tiger", "notes": "fixed"}
    assert bob.put(url, json=body).status_code == 404
    for _ in range(2):  # the second one changes nothing
        assert ada.put(url, json=body).status_code == 200
    trades = ada.get("/api/trades").json()
    assert [t["symbol"] for t in trades] == ["KO", "AAPL"]  # same place, not added again
    assert (trades[1]["id"], trades[1]["quantity"], trades[1]["account"], trades[1]["ts"][:10]) == (
        first["id"],
        "12",
        "Tiger",
        "2026-01-05",
    )
    held = {p["symbol"]: p for p in ada.get("/api/positions").json()}
    assert (held["AAPL"]["quantity"], D(held["AAPL"]["average_cost"])) == ("12", D("101.5"))
    with create_engine(pg_url).connect() as conn:  # the first version is still on record
        rows = conn.execute(text("SELECT count(*) FROM trade_events WHERE payload->>'id' = :id"), {"id": first["id"]})
        assert rows.scalar_one() == 2

    buy(ada, "AAPL", account="tiger")
    assert ada.put(url, json={**body, "currency": "SGD"}).status_code == 422  # the other AAPL trade there is in USD
    assert ada.put(url, json={**body, "quantity": "0"}).status_code == 422
    ada.post("/api/journal", files=JPEG, data={"symbol": "AAPL", "note": "why", "trade_id": first["id"]})
    assert ada.put(url, json={**body, "symbol": "TSLA"}).status_code == 409


def test_editing_an_opening_position_keeps_its_date_sensible(login: Callable[[str], TestClient]) -> None:
    eve = login("eve")
    opening = {"symbol": "KO", "quantity": "10", "average_cost": "55", "account": "Tiger", "since": "2025-03-03"}
    trade = eve.post("/api/positions", json=opening).json()
    body = {k: trade[k] for k in ("symbol", "side", "quantity", "price", "account", "notes")}
    url = f"/api/trades/{trade['id']}"
    assert eve.put(url, json={**body, "ts": "2026-12-18T15:00:00Z"}).status_code == 422
    assert eve.put(url, json={**body, "ts": "2025-06-02T15:00:00Z", "price": "56"}).status_code == 200
    assert D(eve.get("/api/positions").json()[0]["average_cost"]) == D("56")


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
    rate = {"usd_sgd": "1.3", "as_of": None}
    everything = {"positions": [p], "dividends": rows, "trades": c.get("/api/trades").json(), "rate": rate}
    assert c.get("/api/portfolio").json() == everything
    assert login("vic").get("/api/dividends").json() == []
    assert login("vic").get("/api/portfolio").json() == {"positions": [], "dividends": [], "trades": [], "rate": rate}


def test_performance_is_private_and_follows_the_broker(
    login: Callable[[str], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    c = login("wes")
    buy(c, "KO", "10", "50", ts="2025-03-03T15:00:00Z")
    buy(c, "KO", "1", "68", ts="2026-12-18T15:00:00Z", account="other")
    buy(c, "NOPE", "1", "1", ts="2025-03-03T15:00:00Z")
    both = c.get("/api/performance").json()
    assert both == {
        "days": ["2026-12-17", "2026-12-18"],
        "lines": {"USD": {"value": [680, 759], "profit": [185, 196]}},  # 5 of it is the dividend
        "latest": "2026-12-18",
        "missing": ["NOPE"],
    }
    other = c.get("/api/performance?account=other").json()
    assert (other["lines"], other["missing"]) == ({"USD": {"value": [69], "profit": [1]}}, [])
    moves = c.get("/api/performance/2026-12-18").json()
    assert moves == [{"symbol": "KO", "currency": "USD", "value": 759, "profit": 11, "base": 748}]
    assert c.get("/api/performance/2026-12-18?account=other").json()[0]["profit"] == 1
    assert login("xia").get("/api/performance/2026-12-18").json() == []
    noon = timegm((2026, 12, 18, 12, 0, 0))  # New York's clock time
    monkeypatch.setattr(api.market, "get_candles", lambda symbol, size: [{"time": noon, "close": 69.5}])
    today = c.get("/api/performance?today=true").json()
    assert today["days"] == ["2026-12-18T17:00:00Z", "2026-12-18T17:05:00Z"]
    assert (today["lines"]["USD"]["profit"], today["latest"], today["missing"]) == ([185, 201.5], today["days"][-1], ["NOPE"])
    assert login("xia").get("/api/performance").json() == {"days": [], "lines": {}, "latest": None, "missing": []}


def test_last_exchange_rate_is_kept_for_when_yahoo_fails(pg_url: str, login: Callable[[str], TestClient]) -> None:
    login("yan").get("/api/portfolio")  # saves today's rate
    down = client(create_app(pg_url, "test-secret", get_prices=dict.fromkeys))
    down.post("/api/auth/register", json={"email": new_email("zoe"), "password": "correct horse"})
    rate = down.get("/api/portfolio").json()["rate"]
    assert (rate["usd_sgd"], rate["as_of"]) == ("1.3", datetime.now(UTC).date().isoformat())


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
    assert vera.get("/api/watchlist").json() == {"symbols": [], "held": [], "indices": []}
    assert vera.get("/api/news").json()["tracked"] == []
    assert vera.get("/api/news").json()["news"] != []  # general news, so a new user has something to read
    buy(vera, "KO")
    buy(vera, "AAPL")
    sell = {"symbol": "AAPL", "side": "SELL", "quantity": "10", "price": "120", "account": "main"}
    assert vera.post("/api/trades", json=sell).status_code == 201  # sold out: no longer held
    vera.put("/api/watchlist/^STI")
    feed = vera.get("/api/watchlist").json()
    assert (feed["held"], feed["symbols"]) == (["KO"], ["KO", "^STI"])
    news = vera.get("/api/news").json()
    assert [t["symbol"] for t in news["tracked"]] == ["KO", "^STI"]
    about = [n["symbols"][0] for n in news["news"]]
    assert about[:2] == ["KO", "^STI"]
    assert len(about) == len(set(about)) > 2


def test_a_held_stock_can_be_taken_off_the_watchlist_and_put_back(login: Callable[[str], TestClient]) -> None:
    wes = login("wes")
    buy(wes, "KO")
    for _ in range(2):
        assert wes.delete("/api/watchlist/KO").status_code == 200
        assert wes.get("/api/watchlist").json() == {"symbols": [], "held": ["KO"], "indices": []}
        assert wes.get("/api/news").json()["tracked"] == []
    assert wes.get("/api/positions").json()[0]["quantity"] == "10"  # still held
    with pytest.MonkeyPatch.context() as m:
        m.setattr(api.market, "get_quotes", lambda symbols: [{"symbol": s, "name": s} for s in symbols])
        assert wes.put("/api/watchlist/KO").status_code == 200
    assert wes.get("/api/watchlist").json()["symbols"] == ["KO"]


def test_opening_position(login: Callable[[str], TestClient], monkeypatch: pytest.MonkeyPatch) -> None:
    xia = login("xia")

    def add(**kw: str) -> Any:
        body = {"symbol": "ko", "quantity": "10", "average_cost": "55.5", "account": "Tiger", "since": "2025-03-03", **kw}
        return xia.post("/api/positions", json=body)

    assert add(symbol="NOPE").status_code == 422  # no history, so splits can't be checked
    assert add(since="2026-12-18").status_code == 422  # its whole profit would count as today's
    assert add(quantity="0").status_code == 422
    with monkeypatch.context() as m:
        m.setitem(HISTORIES, "KO", dataclasses.replace(HISTORIES["KO"], splits=((date(2025, 6, 2), D("2")),)))
        assert "split" in add().json()["detail"]
        assert xia.get("/api/trades").json() == []
    assert add().status_code == 201
    held = xia.get("/api/positions").json()[0]
    assert (held["quantity"], D(held["average_cost"]), held["account"]) == ("10", D("55.5"), "Tiger")
    assert D(held["day"]) == (70 - 68) * 10  # not the whole profit since it was bought
    assert xia.get("/api/trades").json()[0]["notes"] == "Opening position"
    assert add(account="tiger").status_code == 409  # sending it twice can't double it
    assert add(account="moomoo").status_code == 201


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


def test_earnings_cover_the_watchlist_and_only_known_symbols(
    app: Any, login: Callable[[str], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    report = {"next": {"days": 3}, "past": [{"actual": 1}, {"actual": 2}], "failed": False}
    monkeypatch.setattr(api.market, "get_earnings", lambda symbol: report)
    guest, ada = TestClient(app), login("ada")
    assert guest.get("/api/earnings").status_code == 401
    assert ada.get("/api/earnings").json() == []
    buy(ada, "KO")
    row = ada.get("/api/earnings").json()[0]
    assert (row["symbol"], row["held"], row["next"], row["last"]) == ("KO", True, {"days": 3}, {"actual": 1})
    assert ada.get("/api/stocks/KO/earnings").json() == report
    assert login("bob").get("/api/stocks/KO/earnings").status_code == 404
    assert guest.get("/api/market/UNKNOWN/earnings").status_code == 404

    monkeypatch.setattr(api.discussion, "get_discussion", lambda symbol: {"asked": symbol})
    assert ada.get("/api/stocks/KO/discussion").json() == {"asked": "KO"}
    assert login("bob").get("/api/stocks/KO/discussion").status_code == 404
    assert guest.get("/api/market/UNKNOWN/discussion").status_code == 404


def test_the_same_trade_is_not_logged_twice_by_accident(login: Callable[[str], TestClient]) -> None:
    ada = login("ada")
    at = "2026-01-05T15:30:10Z"
    assert buy(ada, ts=at).status_code == 201
    again = buy(ada, qty="10.0", account="MAIN", ts="2026-01-05T23:30:45+08:00")  # the same minute, written differently
    assert (again.status_code, again.json()["detail"]) == (409, "You've already logged this AAPL trade at main.")
    assert buy(ada, ts=at, repeat="true").status_code == 201  # two equal purchases do happen
    for other in ({"qty": "11"}, {"price": "101"}, {"account": "Tiger"}):
        assert buy(ada, ts=at, **other).status_code == 201
    assert buy(ada, ts="2026-01-05T15:31:00Z").status_code == 201
    assert buy(login("bob"), ts=at).status_code == 201


def test_a_batch_is_saved_whole_or_not_at_all(login: Callable[[str], TestClient]) -> None:
    ada = login("ada")

    def line(minute: int, **kw: Any) -> dict[str, Any]:
        at = f"2026-01-05T15:{minute:02}:00Z"
        return {"symbol": "AAPL", "side": "BUY", "quantity": "1", "price": "100", "account": "main", "ts": at, **kw}

    def save(*lines: dict[str, Any]) -> tuple[int, int]:
        """The answer, and how many trades there are afterwards."""
        return ada.post("/api/trades/batch", json=lines).status_code, len(ada.get("/api/trades").json())

    assert save(line(1), line(2), line(3, side="SELL")) == (201, 3)
    assert save(line(4), line(1)) == (409, 3)  # the second is logged already
    assert save(line(4), line(4)) == (409, 3)  # twice in one file
    assert save(line(4), line(5, currency="SGD")) == (422, 3)
    assert save(line(4), line(5, quantity="-1")) == (422, 3)
    assert save() == (422, 3)
    assert save(line(4), line(4, repeat=True)) == (201, 5)
    assert client(ada.app).post("/api/trades/batch", json=[line(6)]).status_code == 401
    assert login("bob").get("/api/trades").json() == []


def test_deleting_a_trade(login: Callable[[str], TestClient], pg_url: str) -> None:
    ada, bob = login("ada"), login("bob")
    at = "2026-01-05T15:30:00Z"
    trade = buy(ada, "AAPL", ts=at).json()
    buy(ada, "KO")
    url = f"/api/trades/{trade['id']}"
    ada.put(url, json={"symbol": "AAPL", "side": "BUY", "quantity": "12", "price": "100", "account": "main"})
    ada.post("/api/journal", files=JPEG, data={"symbol": "AAPL", "note": "why", "trade_id": trade["id"]})
    assert bob.delete(url).status_code == 404
    assert ada.delete(url).status_code == 200
    assert [t["symbol"] for t in ada.get("/api/trades").json()] == ["KO"]
    assert [p["symbol"] for p in ada.get("/api/positions").json()] == ["KO"]
    entry = ada.get("/api/journal").json()
    entry = (entry["entries"] if isinstance(entry, dict) else entry)[0]
    assert (entry["note"], entry["trade_id"]) == ("why", None)  # the journal entry is kept
    assert ada.delete(url).status_code == 404
    assert (
        ada.put(url, json={"symbol": "AAPL", "side": "BUY", "quantity": "1", "price": "1", "account": "main"}).status_code == 404
    )
    assert buy(ada, "AAPL", ts=at).status_code == 201  # no longer a duplicate
    with create_engine(pg_url).connect() as conn:  # what was deleted is still on record
        rows = conn.execute(text("SELECT count(*) FROM trade_events WHERE payload->>'id' = :id"), {"id": trade["id"]})
        assert rows.scalar_one() == 3


def test_a_misspelled_search_finds_similar_names(login: Callable[[str], TestClient], monkeypatch: pytest.MonkeyPatch) -> None:
    ada = login("ada")
    monkeypatch.setattr(api.market, "search", lambda q: [])
    for typo, symbol in {"micorsoft": "MSFT", "gogle": "GOOG", "nvidea": "NVDA", "singtell": "Z74.SI"}.items():
        assert ada.get("/api/search", params={"q": typo}).json()[0]["symbol"] == symbol
    assert ada.get("/api/search", params={"q": "qwertyuiop"}).json() == []
    monkeypatch.setattr(api.market, "search", lambda q: [{"symbol": "X", "name": "Yahoo's answer"}])
    assert [f["symbol"] for f in ada.get("/api/search", params={"q": "micorsoft"}).json()] == ["X"]


@pytest.mark.parametrize(("key", "given"), [("pk_public", "pk_public"), ("sk_secret", None), ("", None)])
def test_only_a_publishable_logo_key_reaches_the_browser(
    pg_url: str, monkeypatch: pytest.MonkeyPatch, key: str, given: str | None
) -> None:
    monkeypatch.setenv("LOGO_API_KEY", key)
    assert client(create_app(pg_url, "test-secret")).get("/api/config").json() == {"logo_key": given}


def test_telegram_connects_once_and_shows_only_that_users_portfolio(pg_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[Any] = []
    monkeypatch.setenv("TELEGRAM_KEY", "token")
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://site.example")
    monkeypatch.setattr(api.telegram, "call", lambda token, method, **params: {"username": "tradebook_bot"})
    monkeypatch.setattr(api.telegram.Bot, "start", lambda self, webhook, secret: started.append((webhook, secret)))
    site = create_app(
        pg_url, "test-secret", get_prices=lambda syms: {s: D(70) for s in syms}, get_histories=lambda syms: dict.fromkeys(syms)
    )
    [(webhook, secret)] = started
    assert webhook == "https://site.example/api/telegram/webhook"

    def person() -> TestClient:
        c = client(site)
        assert c.post("/api/auth/register", json={"email": new_email("tg"), "password": "first-password"}).status_code == 201
        return c

    chat = uuid.uuid4().int % 10**12

    def say(text: str, chat_id: int = chat, kind: str = "private") -> Any:
        body = {"update_id": 1, "message": {"chat": {"id": chat_id, "type": kind}, "text": text}}
        return (
            client(site)
            .post("/api/telegram/webhook", json=body, headers={"X-Telegram-Bot-Api-Secret-Token": secret})
            .json()
            .get("text")
        )

    ada, bob = person(), person()
    buy(ada, "KO", "10")
    buy(bob, "AAPL", "3")
    assert client(site).post("/api/telegram/webhook", json={}).status_code == 403
    assert client(site).post("/api/telegram").status_code == 401
    assert "isn't connected" in say("/portfolio")

    code = ada.post("/api/telegram").json()["url"].removeprefix("https://t.me/tradebook_bot?start=")
    assert ada.get("/api/telegram").json() == {"available": True, "connected": False}
    assert "Connected" in say(f"/start {code}")
    assert ada.get("/api/telegram").json()["connected"] and not bob.get("/api/telegram").json()["connected"]
    assert "expired" in say(f"/start {code}", chat + 1)  # the link works once
    shown = say("/portfolio@tradebook_bot")
    assert "KO" in shown and "USD 700.00" in shown and "AAPL" not in shown
    assert "SGD 49,000.00" in say("/portfolio sgd")  # this fake gives the exchange rate as 70 too
    monkeypatch.setattr(api.market_calendar, "get_news", lambda now: [])
    assert "Stock markets" in say("/events")
    assert say("/portfolio", kind="group") is None
    assert "/dividends" in say("hello")

    monkeypatch.setattr(
        api.market, "search", lambda q: [{"symbol": "KOF", "name": "Femsa"}, {"symbol": "KO", "name": "Coca-Cola"}]
    )
    monkeypatch.setattr(
        api.market, "get_quotes", lambda s: [{"symbol": s[0], "name": "Coca-Cola", "points": [{"close": 50.0}, {"close": 51.0}]}]
    )
    assert say("/price ko").startswith("Coca-Cola KO: 51.00 (+2.00%")

    def headlines(symbols: list[str]) -> list[dict[str, Any]]:
        return [{"title": f"About {s}", "url": f"https://news/{s}", "symbols": [s]} for s in symbols if s != "QUIET"]

    names = {"apple": "AAPL", "coca cola": "KO", "quiet": "QUIET"}
    monkeypatch.setattr(api.market, "get_news", headlines)
    monkeypatch.setattr(api.market, "list_common", lambda: {"MSFT": "Microsoft"})
    monkeypatch.setattr(api.market, "search", lambda q: [{"symbol": names[q], "name": q}] if q in names else [])
    assert say("/news") == "Your stocks in the news:\n\nAbout KO\nhttps://news/KO"
    assert say("/news ko") == "News about KO:\n\nAbout KO\nhttps://news/KO"  # their own: no search
    assert say("/news apple, coca cola").startswith("News about AAPL, KO:")
    assert say("/news general").startswith("All news:") and "About ^GSPC" in say("/news general")

    def press(command: str) -> tuple[str, list[str]]:
        body = {"callback_query": {"id": "1", "data": command, "message": {"chat": {"id": chat, "type": "private"}}}}
        headers = {"X-Telegram-Bot-Api-Secret-Token": secret}
        sent = client(site).post("/api/telegram/webhook", json=body, headers=headers).json()
        rows = sent.get("reply_markup", {}).get("inline_keyboard", [])
        return sent["text"], [key["callback_data"] for row in rows for key in row]

    menu = ["/filter"]  # the companies themselves only show once it is pressed
    assert press("/news")[1] == menu
    assert press("/find") == (api.telegram.ASK, [])
    assert press("/find apple") == ("Which one?", ["/news AAPL"])
    names["AAPL"] = "AAPL"
    shown, keys = press("/news AAPL")
    assert shown.startswith("News about AAPL:") and keys == ["/watch AAPL", *menu]
    added, keys = press("/watch AAPL")
    assert (added, keys) == ("Added AAPL to your watchlist.", menu) and press("/news AAPL")[1] == menu
    panel = api.telegram.picks(api.telegram.filter_buttons([], set()))
    assert panel == {"general": True}

    def filter_shown() -> dict[str, bool]:
        body = {"message": {"chat": {"id": chat, "type": "private"}, "text": "/filter"}}
        headers = {"X-Telegram-Bot-Api-Secret-Token": secret}
        sent = client(site).post("/api/telegram/webhook", json=body, headers=headers).json()
        return api.telegram.picks(sent["reply_markup"])

    assert filter_shown() == {"KO": True, "AAPL": True, "general": False}
    assert say("/save KO general NOTMINE").startswith("AAPL in the news:\n\nAbout AAPL")
    assert filter_shown() == {"KO": False, "AAPL": True, "general": False}
    assert "About KO" not in say("/news")  # remembered
    shown = say("/save KO")
    assert shown.startswith("AAPL and the market:") and "About KO" not in shown and "About ^GSPC" in shown
    assert say("/save KO AAPL general").startswith("Market news:")  # never nothing at all
    assert say("/save general").startswith("Your stocks in the news:")
    assert "AAPL" in ada.get("/api/watchlist").json()["symbols"]
    monkeypatch.setattr(api, "MAX_WATCHED", 1)
    assert "up to 1" in press("/watch MSFT")[0]
    monkeypatch.setattr(api, "MAX_WATCHED", 30)
    assert "no headlines" in say("/news quiet") and "couldn't find zzzzqq" in say("/news apple, zzzzqq")
    monkeypatch.setattr(api.market, "search", lambda q: 1 / 0)
    assert "went wrong" in say("/price ko")

    code = bob.post("/api/telegram").json()["url"].partition("=")[2]
    assert "Connected" in say(f"/start {code}")  # the same chat, now bob's
    assert "AAPL" in say("/portfolio") and not ada.get("/api/telegram").json()["connected"]
    assert bob.post("/api/auth/password", json={"current": "first-password", "new": "second-password"}).status_code == 200
    assert "isn't connected" in say("/portfolio") and not bob.get("/api/telegram").json()["connected"]

    code = bob.post("/api/telegram").json()["url"].partition("=")[2]
    with create_engine(pg_url).begin() as conn:
        conn.execute(text("UPDATE telegram SET code_expires = now() - interval '1 minute'"))
    assert "expired" in say(f"/start {code}")
    code = bob.post("/api/telegram").json()["url"].partition("=")[2]
    say(f"/start {code}")
    assert "Disconnected" in say("/disconnect") and "isn't connected" in say("/portfolio")


def test_a_file_sent_to_the_bot_is_read_for_its_owner_and_nothing_is_saved(pg_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    files = {
        "good": b"%PDF-1.7 rest %%EOF",
        "cut": b"%PDF-1.7",
        "photo": b"\xff\xd8\xff\xff\xd9",
        "big": b"%PDF-" + b"x" * 40 + b"%%EOF",
    }
    uploaded: list[tuple[str, bytes]] = []
    secrets: list[str] = []
    monkeypatch.setenv("TELEGRAM_KEY", "token")
    monkeypatch.setenv("GEMINI_API_KEY", "the-sites-key")
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://site.example")
    monkeypatch.setattr(api, "MAX_READS_PER_USER", 1)
    monkeypatch.setattr(api, "MAX_READS_PER_SITE", 10**6)
    monkeypatch.setattr(api, "MAX_SCREENSHOT_BYTES", 30)
    monkeypatch.setattr(api.telegram, "call", lambda token, method, **params: {"username": "tradebook_bot"})
    monkeypatch.setattr(api.telegram.Bot, "start", lambda self, webhook, secret: secrets.append(secret))
    monkeypatch.setattr(api.telegram, "download", lambda token, file, limit: files[file["file_id"]])
    monkeypatch.setattr(api.azure_jobs, "enabled", lambda: True)
    monkeypatch.setattr(api.azure_jobs, "upload_link", lambda user_id: {"id": "a" * 32, "url": f"https://blob/{user_id}"})
    monkeypatch.setattr(api.azure_jobs, "upload", lambda url, data: uploaded.append((url, data)))
    c = client(create_app(pg_url, "test-secret"))
    me = c.post("/api/auth/register", json={"email": new_email("pdf"), "password": "long enough"}).json()["id"]
    chat = uuid.uuid4().int % 10**12

    def say(**message: Any) -> str:
        body = {"update_id": 1, "message": {"chat": {"id": chat, "type": "private"}, **message}}
        headers = {"X-Telegram-Bot-Api-Secret-Token": secrets[0]}
        return str(c.post("/api/telegram/webhook", json=body, headers=headers).json()["text"])

    def send(name: str, **about: Any) -> str:
        return say(document={"file_id": name, "mime_type": "application/pdf", **about})

    assert "isn't connected" in send("good")
    say(text=f"/start {c.post('/api/telegram').json()['url'].partition('=')[2]}")
    assert say(document={"file_id": "good", "mime_type": "application/pdf"}) == api.telegram.UPLOAD_FIRST
    assert say(text="/upload") == api.telegram.UPLOAD
    assert "as a photo" in send("good", mime_type="image/png")
    assert "too large" in send("good", file_size=31) and "too large" in send("big")
    assert "complete picture or PDF" in send("cut")
    assert uploaded == []  # and none of these used up the one read allowed
    assert f"https://site.example/#/review/{'a' * 32}" in say(
        document={"file_id": "good", "mime_type": "application/pdf"}, caption="/disconnect"
    )
    assert uploaded == [(f"https://blob/{me}", files["good"])]
    assert "limit" in send("good") and len(uploaded) == 1
    assert c.get("/api/trades").json() == []
    monkeypatch.setattr(api, "MAX_READS_PER_USER", 2)
    assert "/#/review/" in say(photo=[{"file_id": "small"}, {"file_id": "photo"}])
    assert uploaded[1:] == [(f"https://blob/{me}", files["photo"])]
    monkeypatch.setattr(api, "UPLOAD_SECONDS", 0)
    assert send("good") == api.telegram.UPLOAD_FIRST  # too long ago
    monkeypatch.setattr(api, "UPLOAD_SECONDS", 600)
    monkeypatch.setattr(api.azure_jobs, "enabled", lambda: False)
    assert "on the website" in send("good", caption="ignored")


def test_the_website_may_only_run_its_own_code(pg_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html>")
    monkeypatch.setattr(api, "WEB_DIST", tmp_path)
    site = client(create_app(pg_url, "test-secret"))
    for page in ("/", "/any/page"):
        policy = site.get(page).headers["Content-Security-Policy"].split("; ")
        assert {
            "script-src 'self'",
            "connect-src 'self' https://tradebook.blob.core.windows.net",
            "frame-ancestors 'none'",
        } <= set(policy)


def test_market_events_follow_what_is_held(login: Callable[[str], TestClient], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api.market_calendar, "get_closures", lambda markets, now: sorted(markets))
    monkeypatch.setattr(api.market_calendar, "get_news", lambda now: [])
    c = login("abe")
    assert c.get("/api/events").json() == {"closures": ["US"], "news": []}
    buy(c, "D05.SI", currency="SGD")
    assert c.get("/api/events").json()["closures"] == ["Singapore"]
