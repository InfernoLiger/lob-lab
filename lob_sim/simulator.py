from __future__ import annotations

from collections import deque
from random import Random

from lob_sim.analytics import book_metrics, estimate_market_impact, vwap
from lob_sim.engine import MatchingEngine
from lob_sim.models import OrderResult, Side, TimeInForce, Trade


class MarketSimulator:
    """Generates plausible order flow around a matching engine."""

    def __init__(
        self,
        symbol: str = "ACME",
        seed: int = 7,
        start_price: float = 100.0,
        tick_size: float = 0.01,
    ) -> None:
        self.symbol = symbol
        self.seed = seed
        self.start_price = start_price
        self.tick_size = tick_size
        self.engine = MatchingEngine(symbol=symbol, tick_size=tick_size)
        self.rng = Random(seed)
        self.tick = 0
        self.running = True
        self.recent_trades: deque[Trade] = deque(maxlen=80)
        self.recent_events: deque[dict] = deque(maxlen=80)
        self.history: deque[dict] = deque(maxlen=240)
        self.reset(seed=seed)

    def reset(self, seed: int | None = None) -> dict:
        if seed is not None:
            self.seed = seed
        self.rng = Random(self.seed)
        self.engine.clear()
        self.tick = 0
        self.running = True
        self.recent_trades.clear()
        self.recent_events.clear()
        self.history.clear()
        self._seed_book()
        snapshot = self.snapshot()
        self._record_history(snapshot)
        return snapshot

    def step(self) -> dict:
        self.tick += 1
        if self.running:
            for _ in range(self.rng.randint(3, 8)):
                draw = self.rng.random()
                if draw < 0.20:
                    self._random_market_order()
                elif draw < 0.84:
                    self._random_limit_order()
                else:
                    self._random_cancel()

        snapshot = self.snapshot()
        self._record_history(snapshot)
        return snapshot

    def submit_limit(
        self,
        side: Side | str,
        quantity: int,
        price: float,
        trader_id: str = "manual",
        tif: TimeInForce | str = TimeInForce.GTC,
    ) -> OrderResult:
        result = self.engine.submit_limit(side, quantity, price, trader_id=trader_id, tif=tif)
        self._capture_result("limit", result)
        return result

    def submit_market(
        self,
        side: Side | str,
        quantity: int,
        trader_id: str = "manual",
    ) -> OrderResult:
        result = self.engine.submit_market(side, quantity, trader_id=trader_id)
        self._capture_result("market", result)
        return result

    def cancel(self, order_id: str) -> bool:
        cancelled = self.engine.cancel_order(order_id)
        self.recent_events.appendleft(
            {
                "type": "cancel",
                "tick": self.tick,
                "order_id": order_id,
                "status": "cancelled" if cancelled else "not_found",
            }
        )
        return cancelled

    def snapshot(self, depth: int = 12) -> dict:
        base = self.engine.snapshot(depth=depth)
        bids = self.engine.depth(Side.BUY, depth)
        asks = self.engine.depth(Side.SELL, depth)
        metrics = book_metrics(bids, asks, self.engine.last_trade)
        impact_qty = 500
        return {
            "type": "snapshot",
            "symbol": self.symbol,
            "tick": self.tick,
            "running": self.running,
            "book": {
                "bids": base["bids"],
                "asks": base["asks"],
            },
            "metrics": {
                **metrics,
                "vwap_recent": vwap(tuple(self.recent_trades)),
            },
            "impact": {
                "buy": estimate_market_impact(Side.BUY, impact_qty, bids, asks, metrics["mid"]),
                "sell": estimate_market_impact(Side.SELL, impact_qty, bids, asks, metrics["mid"]),
            },
            "trades": [trade.to_dict() for trade in list(self.recent_trades)[:40]],
            "events": list(self.recent_events)[:40],
            "history": list(self.history),
            "open_orders": len(self.engine.open_order_ids()),
        }

    def _seed_book(self, levels: int = 16) -> None:
        for i in range(1, levels + 1):
            bid_price = self._round_price(self.start_price - i * self.tick_size)
            ask_price = self._round_price(self.start_price + i * self.tick_size)
            width_multiplier = 1 + i / levels
            for _ in range(self.rng.randint(1, 3)):
                bid_qty = self._round_lot(self.rng.randint(60, 260) * width_multiplier)
                ask_qty = self._round_lot(self.rng.randint(60, 260) * width_multiplier)
                self.engine.submit_limit(Side.BUY, bid_qty, bid_price, trader_id="seed")
                self.engine.submit_limit(Side.SELL, ask_qty, ask_price, trader_id="seed")

    def _random_market_order(self) -> None:
        side = self._side_with_imbalance_pressure()
        quantity = self._sample_quantity(aggressive=True)
        result = self.engine.submit_market(side, quantity, trader_id="flow")
        self._capture_result("market", result)

    def _random_limit_order(self) -> None:
        side = self._side_with_imbalance_pressure(reverse=True)
        best_bid, best_ask = self.engine.top_of_book()
        mid = self._current_mid(best_bid, best_ask)
        offset = max(1, int(self.rng.expovariate(0.55)))
        aggressive = self.rng.random() < 0.10

        if side is Side.BUY:
            anchor = best_ask if aggressive and best_ask is not None else (best_bid or mid)
            price = anchor if aggressive else anchor - offset * self.tick_size
        else:
            anchor = best_bid if aggressive and best_bid is not None else (best_ask or mid)
            price = anchor if aggressive else anchor + offset * self.tick_size

        price = max(self.tick_size, self._round_price(price))
        quantity = self._sample_quantity(aggressive=False)
        result = self.engine.submit_limit(side, quantity, price, trader_id="flow")
        self._capture_result("limit", result)

    def _random_cancel(self) -> None:
        order_ids = self.engine.open_order_ids()
        if not order_ids:
            return
        order_id = self.rng.choice(order_ids)
        self.cancel(order_id)

    def _capture_result(self, event_type: str, result: OrderResult) -> None:
        for trade in result.trades:
            self.recent_trades.appendleft(trade)
            self.recent_events.appendleft(
                {
                    "type": "trade",
                    "tick": self.tick,
                    "price": trade.price,
                    "quantity": trade.quantity,
                    "aggressor_side": trade.aggressor_side.value,
                    "maker_order_id": trade.maker_order_id,
                    "taker_order_id": trade.taker_order_id,
                }
            )
        self.recent_events.appendleft(
            {
                "type": event_type,
                "tick": self.tick,
                "order_id": result.order_id,
                "status": result.status,
                "trades": len(result.trades),
                "resting_quantity": result.resting_quantity,
            }
        )

    def _record_history(self, snapshot: dict) -> None:
        metrics = snapshot["metrics"]
        if metrics["mid"] is None:
            return
        self.history.append(
            {
                "tick": self.tick,
                "mid": metrics["mid"],
                "spread": metrics["spread"],
                "imbalance": metrics["imbalance"],
            }
        )

    def _side_with_imbalance_pressure(self, reverse: bool = False) -> Side:
        snapshot = self.engine.snapshot(depth=8)
        imbalance = snapshot["metrics"]["imbalance"]
        buy_probability = 0.5 + max(-0.2, min(0.2, -imbalance * 0.25))
        if reverse:
            buy_probability = 1 - buy_probability
        return Side.BUY if self.rng.random() < buy_probability else Side.SELL

    def _sample_quantity(self, aggressive: bool) -> int:
        base = self.rng.lognormvariate(4.85 if aggressive else 4.65, 0.45)
        return self._round_lot(max(10, base))

    @staticmethod
    def _round_lot(quantity: float) -> int:
        return max(10, int(round(quantity / 10)) * 10)

    def _round_price(self, price: float) -> float:
        ticks = round(price / self.tick_size)
        return round(ticks * self.tick_size, 8)

    def _current_mid(self, best_bid: float | None, best_ask: float | None) -> float:
        if best_bid is not None and best_ask is not None:
            return (best_bid + best_ask) / 2
        return self.engine.last_trade.price if self.engine.last_trade else self.start_price
