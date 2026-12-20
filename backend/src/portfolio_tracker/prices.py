"""Latest prices from Yahoo Finance (covers US and SGX tickers like D05.SI), cached briefly."""

import logging
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import yfinance as yf

from portfolio_tracker import cache

logger = logging.getLogger(__name__)

TTL_SECONDS = 60


def _fetch(symbol: str) -> Decimal | None:
    try:
        price = yf.Ticker(symbol).fast_info["last_price"]  # not .get(): yfinance's .get skips the lookup and returns None
    except Exception as e:  # unknown symbol or Yahoo hiccup: show no price rather than fail the page
        logger.warning("Yahoo price failed for %s: %r", symbol, e)
        return None
    # str() first: Decimal(float) would carry the float's binary noise into money maths.
    return Decimal(str(price)).quantize(Decimal("0.0001")) if price else None


# shortcut: the browser polls for prices; upgrade to WebSocket push (spec week 2) for many users.
def get_prices(symbols: set[str]) -> dict[str, Decimal | None]:
    cached = cache.load([f"price:{s}" for s in symbols])
    found = {s: Decimal(e.value) for s in symbols if (e := cached.get(f"price:{s}"))}
    stale = [s for s in symbols if f"price:{s}" not in cached or not cached[f"price:{s}"].fresh]
    if stale:
        with ThreadPoolExecutor(max_workers=8) as pool:
            for symbol, price in zip(stale, pool.map(_fetch, stale), strict=True):
                if price is not None:  # don't cache failures: a Yahoo hiccup is retried on the next request
                    found[symbol] = price
                    cache.save(f"price:{symbol}", str(price), TTL_SECONDS)  # text, so no digit is lost
    return {s: found.get(s) for s in symbols}
