"""Day, year-to-date and dividend figures, worked out from a user's events and each stock's price history."""

import dataclasses
from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from portfolio_tracker.portfolio.engine import ZERO, PortfolioEngine, Position
from portfolio_tracker.portfolio.models import Dividend, Side, Split, Trade

Event = Trade | Split | Dividend


@dataclass(frozen=True)
class History:
    """Prices and dividends are in today's shares, as Yahoo gives them: already adjusted for every later split."""

    timezone: str
    last_day: date  # the latest trading day
    previous_close: Decimal | None  # the close before last_day
    year: int
    year_end_close: Decimal | None  # the last close before `year` began
    dividends: tuple[tuple[date, Decimal], ...]  # ex-date, amount per share
    splits: tuple[tuple[date, Decimal], ...]
    ex_date: date | None  # the latest one announced: can be past or future
    pay_date: date | None  # for ex_date

    def midnight(self, day: date) -> datetime:
        return datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(self.timezone))


Closes = list[tuple[date, float]]  # oldest first, in today's shares. Floats: these are only drawn


@dataclass(frozen=True)
class Line:
    value: list[float]
    profit: list[float]


@dataclass(frozen=True)
class Payment:
    ex_date: date
    pay_date: date | None
    per_share: Decimal | None
    shares: Decimal
    upcoming: bool  # the amount is then a guess: the same as last time
    guessed: bool = False  # the date is a guess too

    @property
    def amount(self) -> Decimal | None:
        return None if self.per_share is None else self.per_share * self.shares


@dataclass(frozen=True)
class Holding:
    position: Position
    payments: list[Payment]
    day_start: Decimal | None = None  # net profit when the latest trading day began
    day_base: Decimal | None = None  # money at work that day: the value at its start plus anything bought since
    year_start: Decimal | None = None  # net profit when the year began
    last_ex_date: date | None = None  # the stock's latest dividend, whether or not they held it then


def measure(events: list[Event], histories: dict[str, History | None]) -> list[Holding]:
    by_symbol: dict[str, list[Event]] = {}
    for e in events:
        by_symbol.setdefault(e.symbol, []).append(e)
    return [h for symbol, own in by_symbol.items() for h in _measure_one(own, histories.get(symbol))]


def _measure_one(events: list[Event], history: History | None) -> list[Holding]:
    if history is None:
        return [Holding(p, []) for p in PortfolioEngine.replay(events).positions.values()]
    events, payments = _with_dividends(events, history)
    day = history.midnight(history.last_day)
    at_day = PortfolioEngine.replay([e for e in events if e.ts < day])
    at_year = PortfolioEngine.replay([e for e in events if e.ts < history.midnight(date(history.year, 1, 1))])
    out = []
    for key, position in PortfolioEngine.replay(events).positions.items():
        before = at_day.positions.get(key)
        held = abs(before.quantity) if before else ZERO
        bought = sum(
            (
                e.quantity * e.price
                for e in events
                if isinstance(e, Trade) and e.account == position.account and e.side == Side.BUY and e.ts >= day
            ),
            ZERO,
        )
        out.append(
            Holding(
                position,
                payments.get(position.account, []),
                day_start=net(before, history.previous_close),
                day_base=bought + held * (history.previous_close or ZERO),
                year_start=net(at_year.positions.get(key), history.year_end_close),
                last_ex_date=history.dividends[-1][0] if history.dividends else None,
            )
        )
    return out


def _with_dividends(events: list[Event], history: History) -> tuple[list[Event], dict[str, list[Payment]]]:
    """One stock's events in today's shares, with the dividends it paid added, and each account's payments."""
    events = [_in_todays_shares(e, history) if isinstance(e, Trade) else e for e in events]
    payments: dict[str, list[Payment]] = {}
    if not any(isinstance(e, Dividend) for e in events):  # dividends someone recorded beat the ones worked out here
        trades = [e for e in events if isinstance(e, Trade)]
        for account, currency in {t.account: t.currency for t in trades}.items():
            payments[account] = _payments([t for t in trades if t.account == account], history)
            events += [
                Dividend(f"{account}/{p.ex_date}", history.midnight(p.ex_date), account, trades[0].symbol, p.amount, currency)
                for p in payments[account]
                if not p.upcoming and p.amount is not None and p.amount > 0
            ]
    return events, payments


def timeline(
    events: list[Event], histories: dict[str, History | None], closes: dict[str, Closes | None]
) -> tuple[list[date], dict[str, Line], list[str]]:
    """Each day's holdings value and net profit since the start, by currency, and the stocks left out for want of prices."""
    by_symbol: dict[str, list[Event]] = {}
    for e in events:
        by_symbol.setdefault(e.symbol, []).append(e)
    found: list[tuple[str, dict[date, tuple[float, float]]]] = []
    missing = []
    for symbol, own in by_symbol.items():
        history, prices = histories.get(symbol), closes.get(symbol)
        if history is None or not prices:
            missing.append(symbol)
        else:
            found.append(_timeline_one(own, history, prices))
    days = sorted({day for _, points in found for day in points})
    lines: dict[str, Line] = {}
    for currency, points in found:
        line = lines.setdefault(currency, Line([0.0] * len(days), [0.0] * len(days)))
        value = profit = 0.0
        for i, day in enumerate(days):
            value, profit = points.get(day, (value, profit))  # its exchange was closed: as on the day before
            line.value[i] += value
            line.profit[i] += profit
    return days, lines, sorted(missing)


def _timeline_one(events: list[Event], history: History, closes: Closes) -> tuple[str, dict[date, tuple[float, float]]]:
    todo = deque(sorted(_with_dividends(events, history)[0], key=lambda e: e.ts))
    currency = next(e.currency for e in todo if not isinstance(e, Split))
    engine = PortfolioEngine()
    out = {}
    shares = rest = 0.0
    for day, close in closes:
        end = history.midnight(day + timedelta(days=1))
        if todo and todo[0].ts < end:
            while todo and todo[0].ts < end:
                engine.apply(todo.popleft())
            held = engine.positions.values()
            shares = float(sum((p.quantity for p in held), ZERO))
            rest = float(sum((p.net_pnl(ZERO) for p in held), ZERO))  # the part of the profit that no price changes
        if engine.positions:
            out[day] = (shares * close, rest + shares * close)
    return currency, out


def net(position: Position | None, mark: Decimal | None) -> Decimal | None:
    """Net profit at this price, or None if the price is needed but unknown."""
    if position is None:
        return ZERO
    if position.quantity == 0:
        return position.net_pnl(ZERO)
    return None if mark is None else position.net_pnl(mark)


def _in_todays_shares(t: Trade, history: History) -> Trade:
    ratio = Decimal(1)
    for day, split in history.splits:
        if t.ts < history.midnight(day):
            ratio *= split
    return t if ratio == 1 else dataclasses.replace(t, quantity=t.quantity * ratio, price=t.price / ratio)


def _payments(trades: list[Trade], history: History) -> list[Payment]:
    out = []
    for ex_date, per_share in history.dividends:
        shares = sum((t.signed_quantity for t in trades if t.ts < history.midnight(ex_date)), ZERO)
        if shares > 0:
            out.append(Payment(ex_date, history.pay_date if ex_date == history.ex_date else None, per_share, shares, False))
    shares = sum((t.signed_quantity for t in trades), ZERO)
    if shares > 0:
        last = history.dividends[-1][1] if history.dividends else None
        if history.ex_date and history.ex_date > max([history.last_day, *(d for d, _ in history.dividends)]):
            out.append(Payment(history.ex_date, history.pay_date, last, shares, True))
        elif guess := _guess_ex_date(history):
            out.append(Payment(guess, None, last, shares, True, guessed=True))
    return out


def _guess_ex_date(history: History) -> date | None:
    """A year after a past one, if the stock also paid around then the year before: a one-off doesn't count."""
    days = [d for d, _ in history.dividends]
    year = timedelta(weeks=52)  # keeps the day of the week
    return min(
        (d + year for d in days if d + year > history.last_day and any(abs(d - year - e) <= timedelta(days=31) for e in days)),
        default=None,
    )
