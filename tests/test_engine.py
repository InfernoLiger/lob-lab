from __future__ import annotations

import unittest

from lob_sim.analytics import estimate_market_impact
from lob_sim.engine import MatchingEngine
from lob_sim.models import Side, TimeInForce
from lob_sim.simulator import MarketSimulator


class MatchingEngineTest(unittest.TestCase):
    def test_price_time_priority_at_same_price(self) -> None:
        engine = MatchingEngine()
        first = engine.submit_limit(Side.SELL, 50, 101.00, order_id="ASK_A")
        second = engine.submit_limit(Side.SELL, 70, 101.00, order_id="ASK_B")

        self.assertEqual(first.status, "resting")
        self.assertEqual(second.status, "resting")

        result = engine.submit_market(Side.BUY, 80, order_id="TAKER")

        self.assertEqual(result.status, "filled")
        self.assertEqual([trade.maker_order_id for trade in result.trades], ["ASK_A", "ASK_B"])
        self.assertEqual([trade.quantity for trade in result.trades], [50, 30])

        snapshot = engine.snapshot(depth=3)
        self.assertEqual(snapshot["asks"][0]["price"], 101.00)
        self.assertEqual(snapshot["asks"][0]["quantity"], 40)

    def test_crossing_limit_order_fills_then_rests_remaining(self) -> None:
        engine = MatchingEngine()
        engine.submit_limit(Side.SELL, 100, 101.00)

        result = engine.submit_limit(Side.BUY, 150, 102.00, order_id="BID_A")

        self.assertEqual(result.status, "partial_resting")
        self.assertEqual(result.resting_quantity, 50)
        self.assertEqual(result.trades[0].price, 101.00)

        snapshot = engine.snapshot(depth=3)
        self.assertEqual(snapshot["bids"][0]["price"], 102.00)
        self.assertEqual(snapshot["bids"][0]["quantity"], 50)
        self.assertEqual(snapshot["asks"], [])

    def test_ioc_limit_does_not_rest_unfilled_quantity(self) -> None:
        engine = MatchingEngine()
        result = engine.submit_limit(Side.BUY, 100, 99.00, tif=TimeInForce.IOC)

        self.assertEqual(result.status, "cancelled")
        self.assertEqual(result.resting_quantity, 0)
        self.assertEqual(engine.snapshot()["bids"], [])

    def test_market_order_never_rests(self) -> None:
        engine = MatchingEngine()
        engine.submit_limit(Side.SELL, 25, 100.10)

        result = engine.submit_market(Side.BUY, 50)

        self.assertEqual(result.status, "partial_cancelled")
        self.assertEqual(sum(trade.quantity for trade in result.trades), 25)
        self.assertEqual(engine.snapshot()["bids"], [])
        self.assertEqual(engine.snapshot()["asks"], [])

    def test_cancel_removes_order_from_depth(self) -> None:
        engine = MatchingEngine()
        result = engine.submit_limit(Side.BUY, 100, 99.95, order_id="BID_A")

        self.assertEqual(result.status, "resting")
        self.assertTrue(engine.cancel_order("BID_A"))
        self.assertFalse(engine.cancel_order("BID_A"))
        self.assertEqual(engine.snapshot()["bids"], [])

    def test_market_impact_walks_multiple_levels(self) -> None:
        engine = MatchingEngine()
        engine.submit_limit(Side.SELL, 100, 100.01)
        engine.submit_limit(Side.SELL, 150, 100.03)
        snapshot = engine.snapshot(depth=5)
        asks = engine.depth(Side.SELL, 5)

        impact = estimate_market_impact(Side.BUY, 180, [], asks, snapshot["metrics"]["mid"])

        self.assertEqual(impact["filled_quantity"], 180)
        self.assertEqual(impact["levels_touched"], 2)
        self.assertAlmostEqual(impact["average_price"], 100.0189)


class MarketSimulatorTest(unittest.TestCase):
    def test_seeded_simulation_is_deterministic(self) -> None:
        first = MarketSimulator(seed=42)
        second = MarketSimulator(seed=42)

        first_ticks = [first.step()["metrics"]["mid"] for _ in range(8)]
        second_ticks = [second.step()["metrics"]["mid"] for _ in range(8)]

        self.assertEqual(first_ticks, second_ticks)


if __name__ == "__main__":
    unittest.main()
