from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum


class Side(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class PortfolioError(ValueError):
    """An event is invalid."""


@dataclass(frozen=True, slots=True)
class Trade:
    id: str
    ts: datetime
    account: str
    symbol: str
    side: Side
    quantity: Decimal
    price: Decimal
    currency: str
    fee: Decimal = Decimal(0)
    tags: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise PortfolioError(f"Trade quantity must be positive: {self.quantity}")
        if self.price < 0:
            raise PortfolioError(f"Trade price must be non-negative: {self.price}")
        if self.fee < 0:
            raise PortfolioError(f"Trade fee must be non-negative: {self.fee}")

    @property
    def signed_quantity(self) -> Decimal:
        return self.quantity if self.side == Side.BUY else -self.quantity


@dataclass(frozen=True, slots=True)
class Split:
    id: str
    ts: datetime
    symbol: str
    ratio: Decimal

    def __post_init__(self) -> None:
        if self.ratio <= 0:
            raise PortfolioError(f"Split ratio must be positive: {self.ratio}")


@dataclass(frozen=True, slots=True)
class Dividend:
    id: str
    ts: datetime
    account: str
    symbol: str
    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        if self.amount < 0:
            raise PortfolioError(f"Dividend amount must be non-negative: {self.amount}")
