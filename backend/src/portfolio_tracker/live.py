"""Live prices: one stream from Yahoo, pushed on to every browser that asked for those symbols."""

import asyncio
import logging
import re
from decimal import Decimal
from typing import Any

import yfinance as yf

from portfolio_tracker import cache, prices

logger = logging.getLogger(__name__)

SYMBOL = re.compile(r"^\^?[A-Z0-9.=-]{1,15}$")
MAX_SYMBOLS = 60  # per browser
MAX_TOTAL = 500  # for everyone together: anyone can connect, so this must not grow forever
RETRY_SECONDS = 5
TIDY_SECONDS = 1


class Hub:
    def __init__(self) -> None:
        self.listeners: dict[asyncio.Queue[dict[str, Any]], set[str]] = {}
        self.wanted: set[str] = set()
        self.unsaved: dict[str, str] = {}  # the newest price of each symbol since the last save
        self.stream: yf.AsyncWebSocket | None = None
        self.task: asyncio.Task[None] | None = None
        self.tidier: asyncio.Task[None] | None = None

    async def join(self, symbols: set[str]) -> asyncio.Queue[dict[str, Any]] | None:
        """None: too many symbols are being watched already."""
        if len(self.wanted | symbols) > MAX_TOTAL:
            return None
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)  # a slow browser misses ticks, never slows the rest
        self.listeners[queue] = symbols
        new = symbols - self.wanted
        self.wanted |= symbols
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._run())
            self.tidier = self.tidier or asyncio.create_task(self._keep_tidy())
        elif new and self.stream:
            try:
                await self.stream.subscribe(sorted(new))
            except Exception as e:  # the stream is reconnecting: it subscribes to everything wanted when it comes back
                logger.warning("Yahoo live subscribe failed: %s", type(e).__name__)
        return queue

    def leave(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self.listeners.pop(queue, None)

    async def _keep_tidy(self) -> None:
        while True:
            await asyncio.sleep(TIDY_SECONDS)
            try:
                await self.tidy()
            except Exception as e:  # must keep going: prices are saved here
                logger.warning("Live prices tidy-up failed: %s", type(e).__name__)

    async def tidy(self) -> None:
        """Saves the newest prices, and stops following symbols that nobody watches any more."""
        prices_now, self.unsaved = self.unsaved, {}
        if prices_now:
            await asyncio.to_thread(self._save, prices_now)  # a slow Redis must not hold up every other request
        gone = self.wanted - set().union(*self.listeners.values())
        self.wanted -= gone
        if gone and self.stream:
            await self.stream.unsubscribe(sorted(gone))

    @staticmethod
    def _save(found: dict[str, str]) -> None:
        for symbol, price in found.items():
            cache.save(f"price:{symbol}", price, prices.TTL_SECONDS)

    async def _run(self) -> None:
        while True:
            try:
                stream = yf.AsyncWebSocket(verbose=False)
                await stream.subscribe(sorted(self.wanted))
                self.stream = stream  # only once connected: join and tidy would each open a connection of their own
                await stream.subscribe(sorted(self.wanted))  # with any that joined while it was connecting
                await stream.listen(self.on_message)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning("Yahoo live prices dropped, reconnecting: %s", type(e).__name__)
            self.stream = None
            await asyncio.sleep(RETRY_SECONDS)

    def on_message(self, message: dict[str, Any]) -> None:
        symbol, price = message.get("id"), message.get("price")
        if not symbol or not price:
            return
        # Also the portfolio's price, so the next /api/positions is as fresh as the stream.
        self.unsaved[symbol] = str(Decimal(str(price)).quantize(Decimal("0.0001")))
        tick = {"symbol": symbol, "price": price}
        for queue, symbols in self.listeners.items():
            if symbol in symbols and not queue.full():
                queue.put_nowait(tick)
