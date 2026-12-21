from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from portfolio_tracker.portfolio.models import Dividend, PortfolioError, Split, Trade

ZERO = Decimal(0)


@dataclass
class Lot:
    trade_id: str
    opened_at: datetime
    quantity: Decimal  # signed: + long, - short
    price: Decimal


@dataclass
class Position:
    account: str
    symbol: str
    currency: str
    lots: deque[Lot] = field(default_factory=deque)
    realised: Decimal = ZERO
    fees: Decimal = ZERO
    dividends: Decimal = ZERO

    @property
    def quantity(self) -> Decimal:
        return sum((lot.quantity for lot in self.lots), ZERO)

    @property
    def cost_basis(self) -> Decimal:
        return sum((lot.quantity * lot.price for lot in self.lots), ZERO)

    @property
    def average_cost(self) -> Decimal | None:
        if self.quantity == 0:
            return None
        return self.cost_basis / self.quantity

    def unrealised(self, mark: Decimal) -> Decimal:
        return sum((lot.quantity * (mark - lot.price) for lot in self.lots), ZERO)

    def net_pnl(self, mark: Decimal) -> Decimal:
        return self.realised + self.unrealised(mark) - self.fees + self.dividends


class PortfolioEngine:
    def __init__(self) -> None:
        self.positions: dict[tuple[str, str], Position] = {}

    @classmethod
    def replay(cls, events: list[Trade | Split | Dividend]) -> "PortfolioEngine":
        engine = cls()
        for e in sorted(events, key=lambda e: e.ts):
            engine.apply(e)
        return engine

    def apply(self, event: Trade | Split | Dividend) -> None:
        match event:
            case Trade():
                self._apply_trade(event)
            case Split():
                self._apply_split(event)
            case Dividend():
                self._apply_dividend(event)
            case _:
                raise TypeError(f"Unknown event type: {type(event).__name__}")

    def _apply_split(self, s: Split) -> None:
        # No account on a split: it hits every account holding the symbol. Cost basis is unchanged.
        for position in self.positions.values():
            if position.symbol == s.symbol:
                for lot in position.lots:
                    lot.quantity *= s.ratio
                    lot.price /= s.ratio

    def _apply_dividend(self, d: Dividend) -> None:
        position = self.positions.get((d.account, d.symbol))
        if position is None:
            raise PortfolioError(f"Dividend for {d.symbol} in {d.account} with no position")
        if position.currency != d.currency:
            raise PortfolioError(f"Currency mismatch: {position.currency} vs {d.currency}")
        position.dividends += d.amount

    def _apply_trade(self, t: Trade) -> None:
        key = (t.account, t.symbol)
        position = self.positions.setdefault(key, Position(account=t.account, symbol=t.symbol, currency=t.currency))
        if position.currency != t.currency:
            raise PortfolioError(f"Currency mismatch: {position.currency} vs {t.currency}")
        position.fees += t.fee
        remaining_qty = t.signed_quantity
        while remaining_qty != 0 and position.lots:
            lot = position.lots[0]
            if remaining_qty > 0:  # BUY
                if lot.quantity < 0:  # closing a short
                    close_qty = min(remaining_qty, -lot.quantity)
                    realised = close_qty * (lot.price - t.price)  # profit from closing short
                    position.realised += realised
                    lot.quantity += close_qty
                    remaining_qty -= close_qty
                    if lot.quantity == 0:
                        position.lots.popleft()
                else:
                    break  # no more shorts to close
            else:  # SELL
                if lot.quantity > 0:  # closing a long
                    close_qty = min(-remaining_qty, lot.quantity)
                    realised = close_qty * (t.price - lot.price)  # profit from closing long
                    position.realised += realised
                    lot.quantity -= close_qty
                    remaining_qty += close_qty
                    if lot.quantity == 0:
                        position.lots.popleft()
                else:
                    break  # no more longs to close

        if remaining_qty != 0:
            position.lots.append(Lot(trade_id=t.id, opened_at=t.ts, quantity=remaining_qty, price=t.price))
            # Average cost, as brokers show it: buying more blends the price, selling leaves it unchanged.
            if len(position.lots) > 1:
                first = position.lots[0]
                quantity = position.quantity
                position.lots = deque([Lot(first.trade_id, first.opened_at, quantity, position.cost_basis / quantity)])
