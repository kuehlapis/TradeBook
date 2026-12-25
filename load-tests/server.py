"""The real app. Only the two calls to Yahoo are replaced, so the cache, Redis and database work as they do live."""

import time
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from portfolio_tracker import history, prices
from portfolio_tracker.api import create_app

YAHOO_SECONDS = 0.3  # about what one real price took


def price(symbol: str) -> Decimal:
    time.sleep(YAHOO_SECONDS)
    return Decimal("102.5")


def past(symbol: str) -> dict[str, Any]:
    time.sleep(YAHOO_SECONDS)
    today = date.today()
    return {
        "timezone": "America/New_York",
        "last_day": today.isoformat(),
        "previous_close": "101",
        "year": today.year,
        "year_end_close": "90",
        "dividends": [(date(today.year - 1, 11, 10).isoformat(), "0.25")],
        "splits": [],
        "ex_date": None,
        "pay_date": None,
    }


def closes(symbol: str) -> list[tuple[str, float]]:
    time.sleep(YAHOO_SECONDS)
    return [((date.today() - timedelta(days=n)).isoformat(), 100.0) for n in range(365, -1, -1)]


prices._fetch = price
history._fetch_closes = closes
history._fetch = past
app = create_app()
