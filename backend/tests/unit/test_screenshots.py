from types import SimpleNamespace
from typing import Any

import pytest

from portfolio_tracker.screenshots import MODEL, ReadError, ReadTrade, ReadTrades, read_trades

FOUND = ReadTrade(
    symbol="AAPL", side="BUY", quantity="10", price="180.50", fee=None, currency="USD", date="2026-12-01", time=None
)
sent: dict[str, Any] = {}


def fake(answer: Any) -> Any:
    def create(**kw: Any) -> Any:
        sent.update(kw)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(output_text=answer)

    return SimpleNamespace(interactions=SimpleNamespace(create=create))


def test_returns_what_was_read_with_digits_untouched_and_nothing_stored() -> None:
    reply = ReadTrades(broker="moomoo", trades=[FOUND]).model_dump_json()
    assert read_trades(b"jpeg", fake(reply)) == {"broker": "moomoo", "trades": [FOUND.model_dump()]}
    assert (sent["model"], sent["store"], sent["input"][0]["data"]) == (MODEL, False, "anBlZw==")


class Busy(Exception):
    status_code = 429


@pytest.mark.parametrize(
    ("answer", "message"),
    [(None, "couldn't be read"), ('{"broker": nul', "too much"), (OSError(), "available"), (Busy(), "busy")],
)
def test_problems_become_plain_messages(answer: Any, message: str) -> None:
    with pytest.raises(ReadError, match=message):
        read_trades(b"jpeg", fake(answer))
