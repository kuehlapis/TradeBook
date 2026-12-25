from datetime import date
from decimal import Decimal as D
from email.message import Message
from io import BytesIO
from typing import Any
from urllib.error import HTTPError

import pytest

from portfolio_tracker import telegram


def row(symbol: str, quantity: str, value: str | None, currency: str = "USD") -> dict[str, Any]:
    known = None if value is None else D(value)
    figures = {"market_value": known, "day": known and D(1), "net_pnl": known and D(-5), "price": known and D("2.5")}
    return {"symbol": symbol, "account": "Tiger", "currency": currency, "quantity": D(quantity), **figures}


RATE = {"usd_sgd": D("1.25"), "as_of": None}


def test_portfolio_adds_everything_up_in_the_chosen_currency() -> None:
    rows = [row("AAPL", "10.00", "1000"), row("KO", "1", None), row("OLD", "0", "0"), row("D05.SI", "2", "80", "SGD")]
    text, keys = telegram.portfolio(rows, RATE)
    assert text.split("\n") == [
        "USD 1,064.00",
        "Latest day +1.80, overall -9.00",
        "1 USD = 1.2500 SGD",
        "",
        "- AAPL (Tiger): 10 at USD 2.50, overall -5.00",
        "- KO (Tiger): 1 at no price right now",
        "- D05.SI (Tiger): 2 at SGD 2.50, overall -4.00",
    ]
    assert keys == telegram.buttons([("Show in SGD", "/portfolio SGD")])
    text, keys = telegram.portfolio(rows, {"usd_sgd": "1.25", "as_of": "2026-12-24"}, "SGD")  # the saved rate is text
    assert text.startswith("SGD 1,330.00\n") and "SGD on 2026-12-24" in text
    assert keys == telegram.buttons([("Show in USD", "/portfolio USD")])


def test_portfolio_without_a_rate_only_adds_up_one_currency() -> None:
    sgd = row("D05.SI", "2", "80", "SGD")
    alone = telegram.portfolio([sgd], None)
    assert isinstance(alone, str) and alone.startswith("SGD 80.00\n")
    both = telegram.portfolio([row("AAPL", "1", "9"), sgd], None)
    assert isinstance(both, str) and both.startswith("No total right now") and "D05.SI" in both


def test_switching_currency_changes_the_same_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telegram, "call", lambda *a, **k: None)
    bot = telegram.Bot("t", lambda chat, text, file: telegram.portfolio([row("KO", "1", "1")], RATE, text.split()[1]))
    press = {"id": "9", "data": "/portfolio SGD", "message": {"message_id": 5, "chat": {"id": 1, "type": "private"}}}
    sent = bot.answer({"callback_query": press})
    assert sent and (sent["method"], sent["message_id"], sent["text"][:8]) == ("editMessageText", 5, "SGD 1.25")


def test_events_give_both_times_and_say_when_there_are_none() -> None:
    closed = {
        "market": "US",
        "date": "2026-12-25",
        "today": True,
        "name": "Christmas Day",
        "early": None,
        "reopens": "2026-12-28",
    }
    early = {**closed, "date": "2027-11-26", "today": False, "early": "2027-11-26T18:00:00+00:00", "reopens": None}
    release = {"title": "Core PCE", "at": "2026-12-23T13:30:00+00:00", "forecast": "0.2%", "previous": ""}
    text = telegram.events([closed, early], [release])
    assert "- US closed today, Fri 25 Dec, for Christmas Day. Opens again Mon 28 Dec" in text
    assert "closes early Fri 26 Nov, for Christmas Day: Sat 27 Nov 02:00 Singapore / Fri 26 Nov 13:00 New York" in text
    assert "- Core PCE: Wed 23 Dec 21:30 Singapore / Wed 23 Dec 08:30 New York (forecast 0.2%)" in text
    assert "No holidays." in telegram.events([], []) and "None found." in telegram.events([], [])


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
    assert len(telegram.message(1, telegram.portfolio([row("A" * 20, "1", "1")] * 500, RATE))["text"]) <= 4096


def test_groups_are_ignored() -> None:
    assert telegram.read({"message": {"chat": {"id": 1, "type": "group"}, "text": "/portfolio"}}) is None
    assert telegram.read({"edited_message": {}}) is None


def test_files_are_passed_on_and_photos_in_their_largest_size() -> None:
    chat = {"id": 1, "type": "private"}
    pdf = {"file_id": "f", "mime_type": "application/pdf"}
    assert telegram.read({"message": {"chat": chat, "document": pdf}}) == (1, "", pdf)
    assert telegram.read({"message": {"chat": chat, "photo": [{"file_id": "s"}, {"file_id": "l"}]}}) == (
        1,
        "",
        {"file_id": "l", "mime_type": "image/jpeg"},
    )
    assert telegram.read({"message": {"chat": chat, "document": pdf, "caption": "/upload"}}) == (1, "/upload", pdf)
    assert telegram.read({"message": {"chat": chat, "sticker": {}}}) is None
    assert telegram.read({"message": {"chat": {"id": 1, "type": "group"}, "document": pdf}}) is None


def test_buttons_and_replies_to_the_search_question_become_commands() -> None:
    chat = {"id": 1, "type": "private"}
    asked = {"text": telegram.ASK}
    press = {"id": "9", "data": "/news KO", "message": {"chat": chat, "text": "old answer"}}
    assert telegram.read({"callback_query": press}) == (1, "/news KO", None)
    assert telegram.read({"callback_query": {**press, "message": {"chat": {"id": 1, "type": "group"}}}}) is None
    assert telegram.read({"message": {"chat": chat, "text": "tesla", "reply_to_message": asked}}) == (1, "/find tesla", None)
    assert telegram.read({"message": {"chat": chat, "text": "/news", "reply_to_message": asked}}) == (1, "/news", None)


def test_buttons_stay_within_telegrams_limits() -> None:
    many = [{"symbol": f"{i:030}", "name": "N" * 90} for i in range(200)]
    rows = (
        telegram.filter_buttons(many, set())["inline_keyboard"]
        + telegram.news_buttons([m["symbol"] for m in many[:5]])["inline_keyboard"]
    )
    keys = [key for row in rows for key in row]
    assert len(keys) <= 100 and all(len(row) <= 2 for row in rows)
    assert all(len(key["callback_data"].encode()) <= 64 for key in keys)


def test_a_press_is_answered_even_if_the_spinner_cannot_be_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telegram, "call", lambda *a, **k: (_ for _ in ()).throw(TimeoutError()))
    press = {"id": "9", "data": "/find", "message": {"chat": {"id": 1, "type": "private"}}}
    sent = telegram.Bot("t", lambda chat, text, file: telegram.ask_company()).answer({"callback_query": press})
    assert sent and (sent["text"], sent["reply_markup"]["force_reply"]) == (telegram.ASK, True)


def test_quick_presses_in_the_filter_are_all_kept_and_save_sends_what_is_unticked(monkeypatch: pytest.MonkeyPatch) -> None:
    alerts: list[Any] = []
    asked: list[str] = []
    monkeypatch.setattr(telegram, "call", lambda *a, **k: alerts.append(k.get("text")))

    def reply(chat: int, text: str, file: Any) -> telegram.Answer:
        asked.append(text)
        return "new headlines", telegram.news_buttons()

    bot = telegram.Bot("t", reply)
    panel = telegram.filter_buttons([{"symbol": s, "name": s.title()} for s in ("AAPL", "KO", "TSLA")], {"TSLA", "general"})
    assert telegram.picks(panel) == {"AAPL": True, "KO": True, "TSLA": False, "general": False}
    assert panel["inline_keyboard"][0][0] == {"text": "✅ Aapl", "callback_data": "/pick AAPL", "style": "success"}

    def press(data: str) -> Any:  # always with the panel as it was first shown, as when pressing quickly
        shown = {"message_id": 5, "chat": {"id": 1, "type": "private"}, "reply_markup": panel}
        return bot.answer({"callback_query": {"id": "9", "data": data, "message": shown}})

    press("/pick AAPL")
    edited = press("/pick TSLA")
    assert (edited["method"], edited["message_id"]) == ("editMessageReplyMarkup", 5)
    assert telegram.picks(edited["reply_markup"]) == {"AAPL": False, "KO": True, "TSLA": True, "general": False}
    saved = press("/save")
    assert asked == ["/save AAPL general"]
    assert (saved["method"], saved["text"], saved["message_id"]) == ("editMessageText", "new headlines", 5)

    press("/pick AAPL")
    press("/pick KO")
    assert press("/save") is None and alerts[-1] == telegram.CHOOSE_ONE  # and what was unticked stays unticked
    assert telegram.picks(press("/pick TSLA")["reply_markup"])["AAPL"] is False
    assert press("/cancel")["reply_markup"] == telegram.news_buttons()
    assert len(asked) == 1 and bot.drafts == {}


def test_a_download_stops_just_past_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []
    monkeypatch.setattr(telegram, "call", lambda token, method, **params: {"file_path": f"docs/{params['file_id']}.pdf"})
    monkeypatch.setattr(telegram, "urlopen", lambda url, timeout: asked.append(url) or BytesIO(b"123456789"))
    assert telegram.download("t", {"file_id": "f"}, 4) == b"12345"
    assert asked == ["https://api.telegram.org/file/bott/docs/f.pdf"]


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
    telegram.Bot("t", lambda chat, text, file: f"{chat} said {text}")._poll()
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
    telegram.Bot("t", lambda chat, text, file: "")._run("https://site.example", "secret")
    assert done == ["setMyCommands", "setWebhook"]
