from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from heapq import heappop, heappush
from itertools import count

from lob_sim.analytics import book_metrics
from lob_sim.models import BookLevel, Order, OrderResult, OrderType, Side, TimeInForce, Trade


class MatchingEngine:
    """Price-time-priority matching engine for a single symbol."""

    def __init__(self, symbol: str = "ACME", tick_size: float = 0.01) -> None:
        if tick_size <= 0:
            raise ValueError("tick_size must be positive")
        self.symbol = symbol
        self.tick_size = tick_size
        self._bid_levels: dict[float, deque[Order]] = {}
        self._ask_levels: dict[float, deque[Order]] = {}
        self._bid_heap: list[float] = []
        self._ask_heap: list[float] = []
        self._order_index: dict[str, Order] = {}
        self._order_seq = count(1)
        self._trade_seq = count(1)
        self._clock = count(1)
        self.last_trade: Trade | None = None

    def submit_limit(
        self,
        side: Side | str,
        quantity: int,
        price: float,
        trader_id: str = "anonymous",
        tif: TimeInForce | str = TimeInForce.GTC,
        order_id: str | None = None,
    ) -> OrderResult:
        side = Side.parse(side)
        tif = TimeInForce.parse(tif)
        quantity = self._validate_quantity(quantity)
        price = self._validate_price(price)
        order_id = order_id or self._next_order_id()
        order = Order(
            order_id=order_id,
            side=side,
            quantity=quantity,
            remaining=quantity,
            price=price,
            timestamp=next(self._clock),
            trader_id=trader_id,
            order_type=OrderType.LIMIT,
            tif=tif,
        )

        trades = self._match(order)
        if order.remaining > 0 and tif is TimeInForce.GTC:
            self._add_order(order)

        return self._result_for(order, trades)

    def submit_market(
        self,
        side: Side | str,
        quantity: int,
        trader_id: str = "anonymous",
        order_id: str | None = None,
    ) -> OrderResult:
        side = Side.parse(side)
        quantity = self._validate_quantity(quantity)
        order_id = order_id or self._next_order_id()
        order = Order(
            order_id=order_id,
            side=side,
            quantity=quantity,
            remaining=quantity,
            price=None,
            timestamp=next(self._clock),
            trader_id=trader_id,
            order_type=OrderType.MARKET,
            tif=TimeInForce.IOC,
        )

        trades = self._match(order)
        return self._result_for(order, trades)

    def cancel_order(self, order_id: str) -> bool:
        order = self._order_index.pop(order_id, None)
        if order is None:
            return False

        levels = self._levels_for(order.side)
        level = levels.get(order.price)
        if level is None:
            return False

        try:
            level.remove(order)
        except ValueError:
            return False
        order.remaining = 0
        if not level:
            del levels[order.price]
        return True

    def open_order_ids(self) -> list[str]:
        return list(self._order_index.keys())

    def open_orders(self) -> list[dict]:
        return [order.to_dict() for order in self._order_index.values()]

    def snapshot(self, depth: int = 10) -> dict:
        bids = self.depth(Side.BUY, depth)
        asks = self.depth(Side.SELL, depth)
        return {
            "symbol": self.symbol,
            "bids": [level.to_dict() for level in bids],
            "asks": [level.to_dict() for level in asks],
            "metrics": book_metrics(bids, asks, self.last_trade),
        }

    def depth(self, side: Side | str, depth: int = 10) -> list[BookLevel]:
        return self._book_side(Side.parse(side), depth)

    def top_of_book(self) -> tuple[float | None, float | None]:
        return self._best_bid_price(), self._best_ask_price()

    def clear(self) -> None:
        self._bid_levels.clear()
        self._ask_levels.clear()
        self._bid_heap.clear()
        self._ask_heap.clear()
        self._order_index.clear()
        self.last_trade = None

    def _match(self, incoming: Order) -> tuple[Trade, ...]:
        trades: list[Trade] = []
        while incoming.remaining > 0 and self._crosses(incoming):
            maker = self._best_opposite_order(incoming.side)
            if maker is None:
                break

            fill_qty = min(incoming.remaining, maker.remaining)
            maker.remaining -= fill_qty
            incoming.remaining -= fill_qty

            trade = Trade(
                trade_id=next(self._trade_seq),
                price=maker.price or 0.0,
                quantity=fill_qty,
                aggressor_side=incoming.side,
                maker_order_id=maker.order_id,
                taker_order_id=incoming.order_id,
                timestamp=next(self._clock),
            )
            trades.append(trade)
            self.last_trade = trade

            if maker.remaining == 0:
                self._remove_filled_head(maker)

        return tuple(trades)

    def _crosses(self, incoming: Order) -> bool:
        if incoming.side is Side.BUY:
            best_ask = self._best_ask_price()
            if best_ask is None:
                return False
            return incoming.price is None or incoming.price >= best_ask

        best_bid = self._best_bid_price()
        if best_bid is None:
            return False
        return incoming.price is None or incoming.price <= best_bid

    def _best_opposite_order(self, side: Side) -> Order | None:
        price = self._best_ask_price() if side is Side.BUY else self._best_bid_price()
        if price is None:
            return None
        levels = self._ask_levels if side is Side.BUY else self._bid_levels
        level = levels.get(price)
        return level[0] if level else None

    def _remove_filled_head(self, maker: Order) -> None:
        levels = self._levels_for(maker.side)
        level = levels.get(maker.price)
        if not level:
            return
        removed = level.popleft()
        self._order_index.pop(removed.order_id, None)
        if not level:
            del levels[maker.price]

    def _add_order(self, order: Order) -> None:
        levels = self._levels_for(order.side)
        heap = self._bid_heap if order.side is Side.BUY else self._ask_heap
        assert order.price is not None

        if order.price not in levels:
            levels[order.price] = deque()
            heappush(heap, -order.price if order.side is Side.BUY else order.price)
        levels[order.price].append(order)
        self._order_index[order.order_id] = order

    def _book_side(self, side: Side, depth: int) -> list[BookLevel]:
        levels = self._levels_for(side)
        prices: Iterable[float]
        if side is Side.BUY:
            prices = sorted(levels.keys(), reverse=True)
        else:
            prices = sorted(levels.keys())

        book_levels: list[BookLevel] = []
        for price in prices:
            queue = levels[price]
            if not queue:
                continue
            quantity = sum(order.remaining for order in queue)
            if quantity <= 0:
                continue
            book_levels.append(BookLevel(price=price, quantity=quantity, orders=len(queue)))
            if len(book_levels) == depth:
                break
        return book_levels

    def _levels_for(self, side: Side) -> dict[float, deque[Order]]:
        return self._bid_levels if side is Side.BUY else self._ask_levels

    def _best_bid_price(self) -> float | None:
        while self._bid_heap and -self._bid_heap[0] not in self._bid_levels:
            heappop(self._bid_heap)
        return -self._bid_heap[0] if self._bid_heap else None

    def _best_ask_price(self) -> float | None:
        while self._ask_heap and self._ask_heap[0] not in self._ask_levels:
            heappop(self._ask_heap)
        return self._ask_heap[0] if self._ask_heap else None

    def _result_for(self, order: Order, trades: tuple[Trade, ...]) -> OrderResult:
        if order.remaining == 0:
            status = "filled"
        elif trades and order.order_type is OrderType.LIMIT and order.tif is TimeInForce.GTC:
            status = "partial_resting"
        elif trades:
            status = "partial_cancelled"
        elif order.order_type is OrderType.MARKET or order.tif is TimeInForce.IOC:
            status = "cancelled"
        else:
            status = "resting"

        return OrderResult(
            order_id=order.order_id,
            status=status,
            trades=trades,
            resting_quantity=order.remaining if status in {"resting", "partial_resting"} else 0,
        )

    def _validate_price(self, price: float) -> float:
        value = float(price)
        if value <= 0:
            raise ValueError("price must be positive")
        ticks = round(value / self.tick_size)
        normalized = round(ticks * self.tick_size, 8)
        return normalized

    @staticmethod
    def _validate_quantity(quantity: int) -> int:
        value = int(quantity)
        if value <= 0:
            raise ValueError("quantity must be positive")
        return value

    def _next_order_id(self) -> str:
        return f"O{next(self._order_seq):08d}"
