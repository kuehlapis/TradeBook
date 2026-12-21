import asyncio

from portfolio_tracker import live


def test_a_tick_reaches_only_the_browsers_watching_that_symbol(monkeypatch) -> None:
    saved: dict[str, str] = {}
    monkeypatch.setattr(live.cache, "save", lambda key, value, seconds: saved.__setitem__(key, value))
    hub = live.Hub()
    apple: asyncio.Queue = asyncio.Queue()
    dbs: asyncio.Queue = asyncio.Queue()
    hub.listeners = {apple: {"AAPL"}, dbs: {"D05.SI"}}
    hub.on_message({"id": "AAPL", "price": 201.5})
    hub.on_message({"id": "AAPL"})  # no price: ignored
    assert apple.get_nowait() == {"symbol": "AAPL", "price": 201.5}
    assert apple.empty() and dbs.empty()
    assert saved == {"price:AAPL": "201.5000"}


def test_only_ticker_shaped_symbols_are_accepted() -> None:
    assert all(live.SYMBOL.match(s) for s in ["AAPL", "D05.SI", "^GSPC", "BRK-B", "EURUSD=X"])
    assert not any(live.SYMBOL.match(s) for s in ["", "A B", "<script>", "X" * 16])
