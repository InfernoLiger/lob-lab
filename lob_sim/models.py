from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Side(str, Enum):
    BUY = "buy"
    SELL = "sell"

    @property
    def opposite(self) -> "Side":
        return Side.SELL if self is Side.BUY else Side.BUY

    @classmethod
    def parse(cls, value: str | "Side") -> "Side":
        if isinstance(value, Side):
            return value
        normalized = value.lower().strip()
        if normalized in {"b", "bid", "buy"}:
            return cls.BUY
        if normalized in {"s", "ask", "sell"}:
            return cls.SELL
        raise ValueError(f"Unknown side: {value!r}")


class OrderType(str, Enum):
    LIMIT = "limit"
    MARKET = "market"


class TimeInForce(str, Enum):
    GTC = "gtc"
    IOC = "ioc"

    @classmethod
    def parse(cls, value: str | "TimeInForce") -> "TimeInForce":
        if isinstance(value, TimeInForce):
            return value
        normalized = value.lower().strip()
        if normalized == "gtc":
            return cls.GTC
        if normalized == "ioc":
            return cls.IOC
        raise ValueError(f"Unknown time-in-force: {value!r}")


@dataclass(slots=True)
class Order:
    order_id: str
    side: Side
    quantity: int
    remaining: int
    price: float | None
    timestamp: int
    trader_id: str
    order_type: OrderType
    tif: TimeInForce

    def to_dict(self) -> dict:
        return {
            "order_id": self.order_id,
            "side": self.side.value,
            "quantity": self.quantity,
            "remaining": self.remaining,
            "price": self.price,
            "timestamp": self.timestamp,
            "trader_id": self.trader_id,
            "order_type": self.order_type.value,
            "tif": self.tif.value,
        }


@dataclass(frozen=True, slots=True)
class BookLevel:
    price: float
    quantity: int
    orders: int

    def to_dict(self) -> dict:
        return {
            "price": self.price,
            "quantity": self.quantity,
            "orders": self.orders,
        }


@dataclass(frozen=True, slots=True)
class Trade:
    trade_id: int
    price: float
    quantity: int
    aggressor_side: Side
    maker_order_id: str
    taker_order_id: str
    timestamp: int

    @property
    def notional(self) -> float:
        return self.price * self.quantity

    def to_dict(self) -> dict:
        return {
            "trade_id": self.trade_id,
            "price": self.price,
            "quantity": self.quantity,
            "notional": round(self.notional, 2),
            "aggressor_side": self.aggressor_side.value,
            "maker_order_id": self.maker_order_id,
            "taker_order_id": self.taker_order_id,
            "timestamp": self.timestamp,
        }


@dataclass(frozen=True, slots=True)
class OrderResult:
    order_id: str
    status: str
    trades: tuple[Trade, ...]
    resting_quantity: int
    message: str = ""

    def to_dict(self) -> dict:
        return {
            "order_id": self.order_id,
            "status": self.status,
            "trades": [trade.to_dict() for trade in self.trades],
            "resting_quantity": self.resting_quantity,
            "message": self.message,
        }

