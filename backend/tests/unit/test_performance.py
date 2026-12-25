import dataclasses
from datetime import UTC, date, datetime
from decimal import Decimal as D

from portfolio_tracker.portfolio.models import Side, Trade
from portfolio_tracker.portfolio.performance import History, Holding, measure, net, timeline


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
