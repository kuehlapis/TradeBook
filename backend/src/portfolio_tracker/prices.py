"""Latest prices from Yahoo Finance (covers US and SGX tickers like D05.SI), cached briefly."""

import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import yfinance as yf

TTL_SECONDS = 60
_cache: dict[str, tuple[float, Decimal]] = {}


def _fetch(symbol: str) -> Decimal | None:
    try:
        price = yf.Ticker(symbol).fast_info["last_price"]  # not .get(): yfinance's .get skips the lookup and returns None
    except Exception:  # unknown symbol or Yahoo hiccup: show no price rather than fail the page
        return None
    # str() first: Decimal(float) would carry the float's binary noise into money maths.
    return Decimal(str(price)).quantize(Decimal("0.0001")) if price else None


# shortcut: in-process cache polled by the browser; upgrade to Redis + WebSocket push (spec week 2) for many users.
def get_prices(symbols: set[str]) -> dict[str, Decimal | None]:
    now = time.monotonic()
    stale = [s for s in symbols if s not in _cache or now - _cache[s][0] > TTL_SECONDS]
    if stale:
        with ThreadPoolExecutor(max_workers=8) as pool:
            for symbol, price in zip(stale, pool.map(_fetch, stale), strict=True):
                if price is not None:  # don't cache failures: a Yahoo hiccup is retried on the next request
                    _cache[symbol] = (now, price)
    return {s: _cache[s][1] if s in _cache else None for s in symbols}
