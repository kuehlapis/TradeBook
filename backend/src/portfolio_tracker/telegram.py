"""The read-only Telegram bot: how it talks to Telegram, and how its answers read. Its data comes from api.py."""

import json
import logging
import threading
import time
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

COMMANDS = {
    "portfolio": "What you hold and how it is doing",
    "price": "The latest price, such as /price AAPL",
    "dividends": "Your next and latest dividends",
    "news": "Headlines about your stocks",
    "disconnect": "Stop this chat from seeing your portfolio",
}
HELP = "\n".join(["What I can show you:", *(f"/{name}: {what}" for name, what in COMMANDS.items())])
WELCOME = "Connected to TradeBook. Only this chat can see your portfolio, and I can't change anything."
CONNECT = "This chat isn't connected to TradeBook. On the website, open Profile, then Settings, then Telegram."
MAX_LINES = 40  # Telegram refuses messages over 4096 characters
RETRY_SECONDS = 30
WAIT_SECONDS = 50  # how long Telegram holds a request open while there is nothing new

Reply = Callable[[int, str], str]


def call(token: str, method: str, **params: Any) -> Any:
    request = Request(
        f"https://api.telegram.org/bot{token}/{method}", json.dumps(params).encode(), {"Content-Type": "application/json"}
    )
    with urlopen(request, timeout=WAIT_SECONDS + 10) as answer:
        return json.load(answer)["result"]


def read(update: dict[str, Any]) -> tuple[int, str] | None:
    """The chat and text of a message. Groups are ignored: everyone in one would see the portfolio."""
    message = update.get("message") or {}
    chat, text = message.get("chat") or {}, message.get("text")
    return (chat["id"], text) if chat.get("type") == "private" and text else None


def message(chat_id: int, text: str) -> dict[str, Any]:
    return {"chat_id": chat_id, "text": text[:4000], "link_preview_options": {"is_disabled": True}}


class Bot:
    def __init__(self, token: str, reply: Reply) -> None:
        self.token, self.reply = token, reply
        self._name: str | None = None

    def name(self) -> str | None:
        if self._name is None:
            try:
                self._name = call(self.token, "getMe")["username"]
            except Exception as e:  # never log the address: it holds the token
                logger.error("Telegram can't be reached, or TELEGRAM_KEY is wrong: %s", type(e).__name__)
        return self._name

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
                call(self.token, "setWebhook", url=webhook, secret_token=secret, allowed_updates=["message"])
            return True
        except Exception as e:  # never log the address: it holds the token
            refused = f" {e.code}, so TELEGRAM_KEY may be wrong" if isinstance(e, HTTPError) else ""
            logger.error("Telegram set-up failed, will try again: %s%s", type(e).__name__, refused)
            return False

    def _poll(self) -> None:
        after = 0
        while True:
            try:
                for update in call(self.token, "getUpdates", offset=after, timeout=WAIT_SECONDS, allowed_updates=["message"]):
                    after = update["update_id"] + 1
                    if found := read(update):
                        call(self.token, "sendMessage", **message(found[0], self.reply(*found)))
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


def portfolio(rows: list[dict[str, Any]]) -> str:
    """The same totals as the website: each currency by itself, with closed positions counted in the overall profit."""
    if not rows:
        return "You have no trades yet. Add them on the website."

    def total(own: list[dict[str, Any]], key: str) -> Decimal:
        return sum((r[key] for r in own if r[key] is not None), Decimal(0))

    lines: list[str] = []
    for currency in sorted({r["currency"] for r in rows}):
        own = [r for r in rows if r["currency"] == currency]
        lines += [f"{currency} {_money(total(own, 'market_value'))}"]
        lines += [f"Latest day {_signed(total(own, 'day'))}, overall {_signed(total(own, 'net_pnl'))}"]
        for r in own:
            if r["quantity"] != 0:
                price = "no price right now" if r["price"] is None else f"{_money(r['price'])}, overall {_signed(r['net_pnl'])}"
                lines.append(f"- {r['symbol']} ({r['account']}): {r['quantity'].normalize():f} at {price}")
        lines.append("")
    return _short(lines[:-1])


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


def news(stories: list[dict[str, Any]], own: set[str]) -> str:
    mine = [s for s in stories if own & set(s["symbols"])]
    if not stories:
        return "No headlines right now. Try again in a few minutes."
    return "\n\n".join(
        ["Your stocks in the news:" if mine else "Market news:", *(f"{s['title']}\n{s['url']}" for s in (mine or stories)[:5])]
    )
