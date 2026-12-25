import dataclasses
from datetime import UTC, date, datetime
from decimal import Decimal as D

from portfolio_tracker.portfolio.models import Side, Trade
from portfolio_tracker.portfolio.performance import History, Holding, intraday, measure, net, on_day, timeline


def trade(when: str, side: Side, qty: str, price: str, account: str = "main", fee: str = "0") -> Trade:
    ts = datetime.fromisoformat(when).replace(tzinfo=UTC)
    return Trade(f"{when}{side}{account}", ts, account, "X", side, D(qty), D(price), "USD", D(fee))


def history(**kw: object) -> History:
    base = dict(
        timezone="America/New_York",
        last_day=date(2026, 12, 18),
        previous_close=D(50),
        year=2026,
        year_end_close=D(40),
        dividends=(),
        splits=(),
        ex_date=None,
        pay_date=None,
    )
    return History(**{**base, **kw})  # type: ignore[arg-type]


def day(h: Holding, mark: str) -> D:
    now = net(h.position, D(mark))
    assert now is not None and h.day_start is not None
    return now - h.day_start


def test_day_counts_shares_bought_and_sold_today_from_their_own_price() -> None:
    events = [
        trade("2026-12-01T15:00", Side.BUY, "10", "45"),
        trade("2026-12-18T15:00", Side.SELL, "10", "53"),  # +3 each since the close of 50
        trade("2026-12-18T16:00", Side.BUY, "5", "52", fee="1"),  # -1 each by a price of 51
    ]
    [h] = measure(events, {"X": history()})
    assert day(h, "51") == 30 - 5 - 1
    assert h.day_base == 10 * 50 + 5 * 52


def test_year_starts_from_last_years_close_or_from_zero() -> None:
    old = trade("2025-06-01T15:00", Side.BUY, "10", "30")
    new = trade("2026-06-01T15:00", Side.BUY, "10", "45", "other")
    [a, b] = measure([old, new], {"X": history()})
    assert (a.year_start, b.year_start) == (100, 0)
    [unknown] = measure([old], {"X": history(year_end_close=None)})
    assert unknown.year_start is None


def test_trades_before_a_split_are_counted_in_todays_shares() -> None:
    events = [trade("2026-01-05T15:00", Side.BUY, "10", "400"), trade("2026-08-01T15:00", Side.BUY, "10", "110")]
    split = history(splits=((date(2026, 6, 1), D(4)),), dividends=((date(2026, 3, 2), D("0.25")),))
    [h] = measure(events, {"X": split})
    assert h.position.quantity == 50
    assert h.position.cost_basis == 5100  # the money paid is unchanged
    assert h.position.dividends == 10  # 40 of today's shares


def test_dividend_needs_shares_bought_before_the_ex_date() -> None:
    paid = history(
        dividends=((date(2026, 5, 1), D(1)), (date(2026, 9, 1), D(2))), ex_date=date(2026, 9, 1), pay_date=date(2026, 9, 15)
    )
    events = [
        trade("2026-04-30T15:00", Side.BUY, "3", "40"),
        trade("2026-05-01T15:00", Side.BUY, "4", "40"),  # on the ex-date: too late for the first
        trade("2026-09-01T15:00", Side.SELL, "7", "40"),  # on the ex-date: still gets the second
    ]
    [h] = measure(events, {"X": paid})
    assert [(p.amount, p.pay_date, p.upcoming) for p in h.payments] == [(3, None, False), (14, date(2026, 9, 15), False)]
    assert h.position.dividends == 17
    assert day(h, "0") == 0  # closed long ago, so nothing moves


def test_dividend_on_the_latest_day_offsets_the_price_drop() -> None:
    today = history(dividends=((date(2026, 12, 18), D(1)),))
    [h] = measure([trade("2026-01-05T15:00", Side.BUY, "10", "40")], {"X": today})
    assert day(h, "49") == 0


def test_no_history_still_gives_the_position() -> None:
    [h] = measure([trade("2026-01-05T15:00", Side.BUY, "10", "40")], {"X": None})
    assert (h.position.quantity, h.day_start, h.year_start, h.payments) == (10, None, None, [])


def test_the_next_dividend_is_guessed_from_the_same_time_last_year() -> None:
    buy = [trade("2026-12-18T15:00", Side.BUY, "10", "40")]
    twice = (
        (date(2025, 2, 12), D("0.09")),
        (date(2025, 8, 12), D("0.09")),
        (date(2026, 2, 11), D("0.08")),
        (date(2026, 8, 13), D("0.1")),
    )
    [h] = measure(buy, {"X": history(dividends=twice)})
    assert [(p.ex_date, p.amount, p.upcoming, p.guessed) for p in h.payments] == [(date(2027, 2, 10), 1, True, True)]
    assert (h.last_ex_date, h.position.dividends) == (date(2026, 8, 13), 0)  # a guess is never counted as profit
    [h] = measure(buy, {"X": history(dividends=twice, ex_date=date(2027, 2, 15))})
    assert [(p.ex_date, p.guessed) for p in h.payments] == [(date(2027, 2, 15), False)]  # an announced date wins
    for one_off in (((date(2026, 5, 4), D(3)),), ((date(2023, 2, 1), D(1)), (date(2024, 2, 1), D(1)))):  # or long stopped
        [h] = measure(buy, {"X": history(dividends=one_off)})
        assert h.payments == []


def test_timeline_follows_buys_sells_splits_dividends_and_closed_exchanges() -> None:
    d = [date(2026, 3, n) for n in (2, 3, 4, 5)]
    buy = trade("2026-03-02T15:00", Side.BUY, "10", "100", fee="1")  # before a 2-for-1 split: 20 of today's shares at 50
    sell = trade("2026-03-04T15:00", Side.SELL, "10", "60")
    other = dataclasses.replace(trade("2026-03-03T15:00", Side.BUY, "1", "5"), id="y", symbol="Y", currency="SGD")
    unknown = dataclasses.replace(buy, id="z", symbol="Z")
    x = history(splits=((d[1], D(2)),), dividends=((d[2], D("0.5")),))
    days, lines, missing = timeline(
        [sell, buy, other, unknown],
        {"X": x, "Y": history(), "Z": None},
        {
            "X": [(date(2026, 2, 27), 49.0), (d[0], 51.0), (d[1], 55.0), (d[3], 58.0)],
            "Y": [(d[1], 6.0), (d[2], 7.0), (d[3], 7.0)],
        },
    )
    assert (days, missing) == (d, ["Z"])
    assert lines["USD"].value == [1020, 1100, 1100, 580]  # no close on the 4th: as on the 3rd
    assert lines["USD"].profit == [19, 99, 99, 100 + 80 + 10 - 1]  # sold 10 at +10, 10 left at +8, 0.50 on 20 shares
    assert (lines["SGD"].value, lines["SGD"].profit) == ([0, 6, 7, 7], [0, 1, 2, 2])


def test_intraday_starts_from_the_day_before_and_ends_at_the_days_profit() -> None:
    def at(hour: int, minute: int = 0) -> datetime:
        return datetime(2026, 12, 18, hour, minute, tzinfo=UTC)

    held = trade("2026-12-01T15:00", Side.BUY, "10", "45", fee="1")
    more = trade("2026-12-18T15:00", Side.BUY, "5", "52")
    sold = [
        dataclasses.replace(trade(d, s, "1", p), symbol="OLD", id=p)
        for d, s, p in (("2026-01-05T15:00", Side.BUY, "10"), ("2026-02-05T15:00", Side.SELL, "17"))
    ]
    asia = dataclasses.replace(trade("2026-12-01T03:00", Side.BUY, "1", "4"), id="s", symbol="S.SI", currency="SGD")
    new = dataclasses.replace(trade("2026-12-18T14:50", Side.BUY, "1", "7"), id="n", symbol="NEW")
    unpriced = dataclasses.replace(held, id="u", symbol="U")
    asked: list[set[str]] = []

    def load(symbols: set[str]) -> dict[str, list[tuple[datetime, float]]]:
        asked.append(symbols)
        return {
            "X": [(datetime(2026, 12, 17, 20, tzinfo=UTC), 1.0), (at(14, 35), 51.0), (at(15, 5), 53.0)],  # first: the day before
            "S.SI": [(at(1, 5), 6.0)],
            "NEW": [(at(14, 35), 6.0), (at(15, 5), 9.0)],
        }

    histories = {
        "X": history(), "OLD": history(), "NEW": history(), "U": history(),
        "S.SI": history(timezone="Asia/Singapore", previous_close=D(5)),
    }  # fmt: skip
    days, lines, missing = intraday([held, more, *sold, asia, new, unpriced], histories, load)
    assert asked == [{"X", "S.SI", "NEW", "U"}]  # nothing left of OLD, so no prices needed
    assert (days, missing) == ([at(1), at(1, 5), at(14, 30), at(14, 35), at(15, 5)], ["U"])
    assert lines["USD"].value == [500, 500, 500, 510, 15 * 53 + 9]
    start = 10 * 5 - 1 + 7
    assert [p - start for p in lines["USD"].profit] == [0, 0, 0, 10, 10 * 3 + 5 * 1 + 2]
    assert (lines["SGD"].value, lines["SGD"].profit) == ([5, 6, 6, 6, 6], [1, 2, 2, 2, 2])
    assert intraday([], {}, lambda symbols: {}) == ([], {}, [])


def test_one_days_moves_add_up_to_that_days_step_in_the_timeline() -> None:
    d = [date(2026, 3, n) for n in (2, 3, 4)]
    events = [
        trade("2026-03-02T15:00", Side.BUY, "10", "50"),
        trade("2026-03-03T15:00", Side.BUY, "2", "53", fee="1"),
        dataclasses.replace(trade("2026-03-02T15:00", Side.BUY, "1", "5"), id="y", symbol="Y"),
        dataclasses.replace(trade("2026-03-03T15:00", Side.SELL, "1", "9"), id="y2", symbol="Y"),
    ]
    histories = {"X": history(dividends=((d[1], D("0.5")),)), "Y": history()}
    closes = {"X": [(d[0], 51.0), (d[1], 54.0), (d[2], 52.0)], "Y": [(d[0], 6.0), (d[1], 8.0), (d[2], 8.0)]}
    x, y = on_day(events, histories, closes, d[1])
    assert (x.value, x.profit, x.base) == (12 * 54, 30 + 5 + 2 - 1, 510 + 106)
    assert (y.value, y.profit, y.base) == (0, 3, 6)  # sold that day
    assert [m.symbol for m in on_day(events, histories, closes, d[2])] == ["X"]
    _, lines, _ = timeline(events, histories, closes)
    assert x.profit + y.profit == lines["USD"].profit[1] - lines["USD"].profit[0]
    assert on_day(events, histories, closes, date(2026, 3, 1)) == []
