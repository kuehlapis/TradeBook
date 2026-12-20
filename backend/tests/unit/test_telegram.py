from datetime import date
from decimal import Decimal as D
from email.message import Message
from typing import Any
from urllib.error import HTTPError

import pytest

from portfolio_tracker import telegram


def row(symbol: str, quantity: str, value: str | None, currency: str = "USD") -> dict[str, Any]:
    known = None if value is None else D(value)
    figures = {"market_value": known, "day": known and D(1), "net_pnl": known and D(-5), "price": known and D("2.5")}
    return {"symbol": symbol, "account": "Tiger", "currency": currency, "quantity": D(quantity), **figures}


def test_portfolio_keeps_currencies_apart_and_says_when_a_price_is_missing() -> None:
    rows = [row("AAPL", "10.00", "1000"), row("KO", "1", None), row("OLD", "0", "0"), row("D05.SI", "2", "80", "SGD")]
    assert telegram.portfolio(rows).split("\n") == [
        "SGD 80.00",
        "Latest day +1.00, overall -5.00",
        "- D05.SI (Tiger): 2 at 2.50, overall -5.00",
        "",
        "USD 1,000.00",
        "Latest day +1.00, overall -5.00",
        "- AAPL (Tiger): 10 at 2.50, overall -5.00",
        "- KO (Tiger): 1 at no price right now",
    ]


def test_dividends_mark_guesses() -> None:
    base = {"symbol": "ES3.SI", "account": "Tiger", "currency": "SGD", "amount": D("16.089")}
    text = telegram.dividends(
        [
            {**base, "ex_date": date(2027, 2, 10), "upcoming": True, "guessed": True},
            {**base, "ex_date": date(2026, 8, 13), "upcoming": False, "guessed": False},
        ]
    )
    assert "- Feb 2027: ES3.SI (Tiger), SGD 16.09 (estimate)" in text and "- 13 Aug 2026: ES3.SI (Tiger), SGD 16.09" in text


def test_long_answers_fit_in_one_message() -> None:
    assert len(telegram.message(1, telegram.portfolio([row("A" * 20, "1", "1")] * 500))["text"]) <= 4096


def test_groups_are_ignored() -> None:
    assert telegram.read({"message": {"chat": {"id": 1, "type": "group"}, "text": "/portfolio"}}) is None
    assert telegram.read({"edited_message": {}}) is None


def test_polling_answers_then_stops_when_another_copy_has_the_bot(monkeypatch: pytest.MonkeyPatch) -> None:
    sent, offsets = [], []

    def call(token: str, method: str, **params: Any) -> Any:
        if method == "sendMessage":
            sent.append((params["chat_id"], params["text"]))
            return None
        offsets.append(params["offset"])
        if len(offsets) > 1:
            raise HTTPError("", 409, "", Message(), None)
        return [{"update_id": 7, "message": {"chat": {"id": 5, "type": "private"}, "text": "hi"}}]

    monkeypatch.setattr(telegram, "call", call)
    telegram.Bot("t", lambda chat, text: f"{chat} said {text}")._poll()
    assert (sent, offsets) == ([(5, "5 said hi")], [0, 8])


def test_set_up_is_tried_again_after_a_network_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    done: list[str] = []
    failures = iter([True, False, False])

    def call(token: str, method: str, **params: Any) -> None:
        if next(failures):
            raise OSError
        done.append(method)

    monkeypatch.setattr(telegram, "call", call)
    monkeypatch.setattr(telegram.time, "sleep", lambda seconds: None)
    telegram.Bot("t", lambda chat, text: "")._run("https://site.example", "secret")
    assert done == ["setMyCommands", "setWebhook"]
