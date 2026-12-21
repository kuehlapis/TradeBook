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
RETRY_SECONDS = 5


class Hub:
    def __init__(self) -> None:
        self.listeners: dict[asyncio.Queue[dict[str, Any]], set[str]] = {}
        self.wanted: set[str] = (
            set()
        )  # shortcut: never shrinks, so Yahoo keeps sending symbols nobody watches; fine for a few hundred
        self.stream: yf.AsyncWebSocket | None = None
        self.task: asyncio.Task[None] | None = None

    async def join(self, symbols: set[str]) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)  # a slow browser misses ticks, never slows the rest
        self.listeners[queue] = symbols
        new = symbols - self.wanted
        self.wanted |= symbols
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._run())
        elif new and self.stream:
            try:
                await self.stream.subscribe(sorted(new))
            except Exception as e:  # the stream is reconnecting: it subscribes to everything wanted when it comes back
                logger.warning("Yahoo live subscribe failed: %s", type(e).__name__)
        return queue

    def leave(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self.listeners.pop(queue, None)

    async def _run(self) -> None:
        while True:
            try:
                self.stream = yf.AsyncWebSocket(verbose=False)
                await self.stream.subscribe(sorted(self.wanted))
                await self.stream.listen(self.on_message)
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
        cache.save(f"price:{symbol}", str(Decimal(str(price)).quantize(Decimal("0.0001"))), prices.TTL_SECONDS)
        tick = {"symbol": symbol, "price": price}
        for queue, symbols in self.listeners.items():
            if symbol in symbols and not queue.full():
                queue.put_nowait(tick)
