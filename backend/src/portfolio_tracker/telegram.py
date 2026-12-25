"""The Telegram bot: how it talks to Telegram, and how its answers read. It never changes trades. Its data comes from api.py."""

import json
import logging
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from portfolio_tracker.market_calendar import ZONES

logger = logging.getLogger(__name__)

COMMANDS = {
    "portfolio": "What you hold and how it is doing",
    "upload": "Log trades from a screenshot or PDF",
    "price": "The latest price, such as /price AAPL",
    "dividends": "Your next and latest dividends",
    "events": "Market holidays and important US economic news",
    "news": "Headlines about your companies. Press Filter to choose which",
    "disconnect": "Stop this chat from seeing your portfolio",
}
HELP = "\n".join(["What I can do:", *(f"/{name}: {what}" for name, what in COMMANDS.items())])
UPLOAD = (
    "Send me a screenshot or PDF of your filled orders or holdings. I'll have it read, and you check and save the trades on the"
    " website. Google's Gemini AI reads the whole file, including any personal details in it."
)
UPLOAD_FIRST = "To log trades from a file, send /upload first, then the file."
WELCOME = "Connected to TradeBook. Only this chat can see your portfolio, and I can't change your trades."
CONNECT = "This chat isn't connected to TradeBook. On the website, open Profile, then Settings, then Telegram."
MAX_LINES = 40  # Telegram refuses messages over 4096 characters
RETRY_SECONDS = 30
WAIT_SECONDS = 50  # how long Telegram holds a request open while there is nothing new

File = dict[str, Any]  # what Telegram says about a file: file_id, and maybe mime_type and file_size
Answer = str | tuple[str, dict[str, Any]]  # the text, and maybe buttons under it
Reply = Callable[[int, str, File | None], Answer]
UPDATES = ["message", "callback_query"]  # callback_query: a button was pressed
ASK = "Which company? Reply with its name or symbol."
GENERAL = "general"  # general market news, ticked and unticked like a company
TICK = "✅ "
CHOOSE = "Tick the companies whose news you want, then press Save."
CHOOSE_ONE = "Tick at least one first."
MAX_BUTTONS = 90  # Telegram takes 100
MAX_DRAFTS = 500


def call(token: str, method: str, _seconds: float = WAIT_SECONDS + 10, **params: Any) -> Any:
    request = Request(
        f"https://api.telegram.org/bot{token}/{method}", json.dumps(params).encode(), {"Content-Type": "application/json"}
    )
    with urlopen(request, timeout=_seconds) as answer:
        return json.load(answer)["result"]


def download(token: str, file: File, limit: int) -> bytes:
    """At most one byte over the limit, which is enough to see that a file is too large."""
    path = call(token, "getFile", file_id=file["file_id"])["file_path"]
    with urlopen(f"https://api.telegram.org/file/bot{token}/{path}", timeout=20) as answer:
        found: bytes = answer.read(limit + 1)
        return found


def read(update: dict[str, Any]) -> tuple[int, str, File | None] | None:
    """The chat, text and file of a message. Groups are ignored: everyone in one would see the portfolio."""
    pressed = update.get("callback_query") or {}
    message = pressed.get("message") or update.get("message") or {}
    chat, text = message.get("chat") or {}, message.get("text") or message.get("caption")
    if pressed:  # each button holds the command it stands for
        return (chat["id"], pressed["data"], None) if chat.get("type") == "private" and pressed.get("data") else None
    if text and not text.startswith("/") and (message.get("reply_to_message") or {}).get("text") == ASK:
        text = f"/find {text}"
    file = message.get("document")
    if photo := message.get("photo"):  # the same picture in several sizes, the largest last. Telegram makes them all JPEGs
        file = {**photo[-1], "mime_type": "image/jpeg"}
    return (chat["id"], text or "", file) if chat.get("type") == "private" and (text or file) else None


def message(chat_id: int, answer: Answer) -> dict[str, Any]:
    text, markup = (answer, None) if isinstance(answer, str) else answer
    sent = {"chat_id": chat_id, "text": text[:4000], "link_preview_options": {"is_disabled": True}}
    return {**sent, "reply_markup": markup} if markup else sent


def buttons(*groups: list[tuple[str, str]]) -> dict[str, Any]:
    """Pairs of label and command, two to a row. Each group starts a new row."""
    keys = [[{"text": label[:40], "callback_data": command} for label, command in group] for group in groups]
    return {"inline_keyboard": [group[i : i + 2] for group in keys for i in range(0, len(group), 2)]}


def news_buttons(new: list[str] | None = None) -> dict[str, Any]:
    """new: companies just shown that the user could add."""
    return buttons([(f"Add {symbol} to my watchlist", f"/watch {symbol}") for symbol in new or []], [("Filter", "/filter")])


def filter_buttons(tracked: list[dict[str, str]], hidden: set[str]) -> dict[str, Any]:
    names = {**{t["symbol"]: t["name"] for t in tracked[:MAX_BUTTONS]}, GENERAL: "General market"}
    panel = buttons(
        [(name, f"/pick {symbol}") for symbol, name in names.items()],
        [("Search a company", "/find")],
        [("Save", "/save"), ("Cancel", "/cancel")],
    )
    return tick(panel, set(names) - hidden)


def picks(panel: dict[str, Any]) -> dict[str, bool]:
    """Each symbol in the filter, and whether it is ticked."""
    keys = [key for row in panel.get("inline_keyboard", []) for key in row]
    return {
        key["callback_data"].removeprefix("/pick "): key["text"].startswith(TICK)
        for key in keys
        if key.get("callback_data", "").startswith("/pick ")
    }


def tick(panel: dict[str, Any], chosen: set[str]) -> dict[str, Any]:
    """The filter with exactly these ticked, and green."""

    def draw(key: dict[str, Any]) -> dict[str, Any]:
        command, _, symbol = key["callback_data"].partition(" ")
        if command != "/pick":
            return key
        plain = {"text": key["text"].removeprefix(TICK), "callback_data": key["callback_data"]}
        return {**plain, "text": TICK + plain["text"], "style": "success"} if symbol in chosen else plain

    return {"inline_keyboard": [[draw(key) for key in row] for row in panel.get("inline_keyboard", [])]}


def ask_company() -> Answer:
    return ASK, {"force_reply": True, "input_field_placeholder": "Tesla or TSLA"}


def matches(found: list[dict[str, str]]) -> Answer:
    if not found:
        return "I couldn't find that company. Try its symbol.", buttons([("Search again", "/find")])
    return "Which one?", buttons(*([(f"{m['name'][:28]} ({m['symbol']})", f"/news {m['symbol']}")] for m in found[:6]))


class Bot:
    def __init__(self, token: str, reply: Reply) -> None:
        self.token, self.reply = token, reply
        self._name: str | None = None
        # What is ticked in each open filter: quick presses arrive before the message shows the one before.
        # In memory: after a restart it is read from the message again.
        self.drafts: dict[tuple[int, int], set[str]] = {}
        self.lock = threading.Lock()

    def name(self) -> str | None:
        if self._name is None:
            try:
                self._name = call(self.token, "getMe")["username"]
            except Exception as e:  # never log the address: it holds the token
                logger.error("Telegram can't be reached, or TELEGRAM_KEY is wrong: %s", type(e).__name__)
        return self._name

    def answer(self, update: dict[str, Any]) -> dict[str, Any] | None:
        """The Telegram method to call back, if any, with what it needs."""
        found = read(update)
        if not found:
            return None
        pressed = update.get("callback_query")
        if not pressed:
            return {"method": "sendMessage", **message(found[0], self.reply(*found))}
        chat_id, text, _ = found
        shown = pressed["message"]
        edit = {"chat_id": chat_id, "message_id": shown.get("message_id")}
        command, _, symbol = text.partition(" ")
        note = {}
        if command in ("/filter", "/pick", "/save", "/cancel"):
            panel = shown.get("reply_markup") or {}
            chosen = self._draft((chat_id, shown.get("message_id", 0)), command, symbol, panel)
            if command == "/save":
                text = " ".join(["/save", *(s for s in picks(panel) if s not in chosen)])
                note = {} if chosen else {"text": CHOOSE_ONE, "show_alert": True}
        with suppress(OSError):  # stops the button's spinner
            call(self.token, "answerCallbackQuery", _seconds=5, callback_query_id=pressed["id"], **note)
        if note:
            return None
        if command == "/pick":
            return {"method": "editMessageReplyMarkup", **edit, "reply_markup": tick(panel, chosen)}
        if command == "/cancel":
            return {"method": "editMessageReplyMarkup", **edit, "reply_markup": news_buttons()}
        answer = self.reply(chat_id, text, None)
        if command == "/filter" and not isinstance(answer, str):  # opens under the news, which stays
            return {"method": "editMessageReplyMarkup", **edit, "reply_markup": answer[1]}
        if command in ("/save", "/portfolio") and not isinstance(answer, str):
            return {"method": "editMessageText", **edit, **message(chat_id, answer)}
        return {"method": "sendMessage", **message(chat_id, answer)}

    def _draft(self, key: tuple[int, int], command: str, symbol: str, panel: dict[str, Any]) -> set[str]:
        with self.lock:
            if command == "/filter":
                self.drafts.pop(key, None)
                return set()
            chosen = self.drafts.pop(key, None)
            if chosen is None:
                chosen = {s for s, on in picks(panel).items() if on}
            if command == "/pick":
                chosen = chosen ^ {symbol}
            if command == "/pick" or (command == "/save" and not chosen):  # still open
                self.drafts[key] = chosen
                while len(self.drafts) > MAX_DRAFTS:
                    self.drafts.pop(next(iter(self.drafts)))
            return chosen

    def start(self, webhook: str | None, secret: str) -> None:
        """With a public address Telegram calls us, which also wakes a sleeping server. Without one, we ask Telegram."""
        threading.Thread(target=self._run, args=(webhook, secret), daemon=True).start()

    def _run(self, webhook: str | None, secret: str) -> None:
        while not self._set_up(webhook, secret):
            time.sleep(RETRY_SECONDS)
        if not webhook:
            self._poll()

    def _set_up(self, webhook: str | None, secret: str) -> bool:
        try:
            call(self.token, "setMyCommands", commands=[{"command": c, "description": what} for c, what in COMMANDS.items()])
            if webhook:
                call(self.token, "setWebhook", url=webhook, secret_token=secret, allowed_updates=UPDATES)
            return True
        except Exception as e:  # never log the address: it holds the token
            refused = f" {e.code}, so TELEGRAM_KEY may be wrong" if isinstance(e, HTTPError) else ""
            logger.error("Telegram set-up failed, will try again: %s%s", type(e).__name__, refused)
            return False

    def _poll(self) -> None:
        after = 0
        while True:
            try:
                for update in call(self.token, "getUpdates", offset=after, timeout=WAIT_SECONDS, allowed_updates=UPDATES):
                    after = update["update_id"] + 1
                    if answer := self.answer(update):
                        call(self.token, answer.pop("method"), **answer)
            except HTTPError as e:
                if e.code in (401, 404, 409):  # wrong token, or the live site already answers for this bot
                    logger.error("Telegram refused (%s), so the bot is off in this copy of TradeBook", e.code)
                    return
                time.sleep(5)
            except Exception as e:
                logger.warning("Telegram request failed: %s", type(e).__name__)
                time.sleep(5)


def _money(value: Decimal | None) -> str:
    return "unknown" if value is None else f"{value:,.2f}"


def _signed(value: Decimal | None) -> str:
    return "unknown" if value is None else f"{value:+,.2f}"


def _short(lines: list[str]) -> str:
    return "\n".join(lines if len(lines) <= MAX_LINES else [*lines[:MAX_LINES], "The rest is on the website."])


def portfolio(rows: list[dict[str, Any]], rate: dict[str, Any] | None, currency: str = "USD") -> Answer:
    """The same totals as the website: everything in one currency, with closed positions counted in the overall profit."""
    if not rows:
        return "You have no trades yet. Add them on the website."
    traded = {r["currency"] for r in rows}
    if not rate and len(traded) == 1:
        currency = rows[0]["currency"]
    lines = []
    if rate or len(traded) == 1:
        sgd = Decimal(rate["usd_sgd"]) if rate else Decimal(1)

        def convert(r: dict[str, Any], key: str) -> Decimal | None:
            value: Decimal | None = r[key]
            if value is None or r["currency"] == currency:
                return value
            return value * sgd if currency == "SGD" else value / sgd

        def total(key: str) -> Decimal:
            return sum((v for r in rows if (v := convert(r, key)) is not None), Decimal(0))

        lines += [f"{currency} {_money(total('market_value'))}"]
        lines += [f"Latest day {_signed(total('day'))}, overall {_signed(total('net_pnl'))}"]
        if rate:
            lines.append(f"1 USD = {sgd:.4f} SGD{' on ' + rate['as_of'] if rate['as_of'] else ''}")
    else:

        def convert(r: dict[str, Any], key: str) -> Decimal | None:
            value: Decimal | None = r[key]
            return value

        lines.append("No total right now: the USD to SGD exchange rate couldn't be loaded.")
    lines.append("")
    for r in rows:
        if r["quantity"] != 0:
            known = f"{r['currency']} {_money(r['price'])}, overall {_signed(convert(r, 'net_pnl'))}"
            price = "no price right now" if r["price"] is None else known
            lines.append(f"- {r['symbol']} ({r['account']}): {r['quantity'].normalize():f} at {price}")
    text = _short(lines).rstrip()
    other = "USD" if currency == "SGD" else "SGD"
    return (text, buttons([(f"Show in {other}", f"/portfolio {other}")])) if rate else text


def events(closures: list[dict[str, Any]], news: list[dict[str, str]]) -> str:
    """Telegram doesn't say where someone is, so times are given for both markets."""

    def at(moment: str) -> str:
        times = [
            (datetime.fromisoformat(moment).astimezone(ZONES[m]), city)
            for m, city in (("Singapore", "Singapore"), ("US", "New York"))
        ]
        return " / ".join(f"{t:%a} {t.day} {t:%b %H:%M} {city}" for t, city in times)

    def closure(c: dict[str, Any]) -> str:
        when = f"{'today, ' if c['today'] else ''}{_day(c['date'])}"
        if c["early"]:
            return f"- {c['market']} closes early {when}, for {c['name']}: {at(c['early'])}"
        return f"- {c['market']} closed {when}, for {c['name']}. Opens again {_day(c['reopens'])}"

    def release(n: dict[str, str]) -> str:
        figures = [f"{name} {n[name]}" for name in ("forecast", "previous") if n[name]]
        return f"- {n['title']}: {at(n['at'])}{' (' + ', '.join(figures) + ')' if figures else ''}"

    return _short(
        [
            "Stock markets, next 3 days:",
            *([closure(c) for c in closures] or ["No holidays."]),
            "",
            "Important US news, next 24 hours, from ForexFactory:",
            *([release(n) for n in news] or ["None found."]),
        ]
    )


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%a} {d.day} {d:%b}"


def dividends(rows: list[dict[str, Any]]) -> str:
    """Rows come newest first."""

    def line(r: dict[str, Any]) -> str:
        when: date = r["ex_date"]
        shown = f"{when:%b %Y}" if r["guessed"] else f"{when.day} {when:%b %Y}"
        note = " (estimate)" if r["upcoming"] else ""
        return f"- {shown}: {r['symbol']} ({r['account']}), {r['currency']} {_money(r['amount'])}{note}"

    coming = [line(r) for r in reversed(rows) if r["upcoming"]]
    paid = [line(r) for r in rows if not r["upcoming"]][:5]
    if not coming and not paid:
        return "No dividends yet."
    return _short([*(["Coming up, by ex-date:", *coming, ""] if coming else []), "Latest:", *(paid or ["None so far."])])


def price(quote: dict[str, Any] | None) -> str:
    if not quote:
        return "I couldn't find a price for that. Try the symbol, such as /price AAPL or /price D05.SI"
    before, last = (p["close"] for p in quote["points"][-2:])
    change = f" ({(last / before - 1) * 100:+.2f}% on the latest trading day)" if before else ""
    return f"{quote['name']} {quote['symbol']}: {last:,.2f}{change}\nPrices can be 15 minutes old or more."


def news(stories: list[dict[str, Any]], title: str) -> str:
    """title: what the stories are about."""
    shown = [f"{s['title']}\n{s['url']}" for s in stories[:5]]
    return "\n\n".join([f"{title}:", *shown]) if shown else f"{title}: no headlines right now."
