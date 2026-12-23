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
    assert saved == {}  # not here: a slow Redis would hold up every other request
    hub.on_message({"id": "AAPL", "price": 202})
    asyncio.run(hub.tidy())
    assert saved == {"price:AAPL": "202.0000"}


def test_symbols_nobody_watches_are_dropped_and_the_total_is_limited(monkeypatch) -> None:
    class Stream:
        def __init__(self) -> None:
            self.dropped: list[str] = []

        async def unsubscribe(self, symbols: list[str]) -> None:
            self.dropped += symbols

    async def run() -> None:
        hub = live.Hub()
        monkeypatch.setattr(hub, "_run", lambda: asyncio.sleep(60))
        monkeypatch.setattr(live, "MAX_TOTAL", 2)
        first, second = await hub.join({"AAPL"}), await hub.join({"AAPL", "KO"})
        assert await hub.join({"TSLA"}) is None
        hub.stream = stream = Stream()
        hub.leave(second)
        await hub.tidy()
        assert (hub.wanted, stream.dropped) == ({"AAPL"}, ["KO"])  # the first browser still watches AAPL
        hub.leave(first)
        await hub.tidy()
        assert hub.wanted == set()
        assert await hub.join({"TSLA"}) is not None

    asyncio.run(run())


def test_only_ticker_shaped_symbols_are_accepted() -> None:
    assert all(live.SYMBOL.match(s) for s in ["AAPL", "D05.SI", "^GSPC", "BRK-B", "EURUSD=X"])
    assert not any(live.SYMBOL.match(s) for s in ["", "A B", "<script>", "X" * 16])
