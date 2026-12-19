"""Run from the project root with python3 -m unittest discover -s tests."""

import json
import unittest
from decimal import Decimal as D, localcontext

from dashboard.demo import make_demo
from dashboard.engine import SpotEngine


class SpotEngineTests(unittest.TestCase):
    def test_buy_reserves_fees_and_releases_only_the_remainder(self):
        engine = SpotEngine("101", fee_rate="0.01")
        with self.assertRaises(ValueError):
            engine.place("bid", "buy", 10, "10.0001")
        engine.place("bid", "buy", 10, 10)
        self.assertEqual(engine.snapshot(10)["free_cash"], 0)
        with self.assertRaises(ValueError):
            engine.place("extra", "buy", 1, 1)

        fill, = engine.on_trade("p1", "sell", "9.90", 3)
        self.assertEqual((fill.price, fill.fee, fill.pnl), (10, D("0.3"), 0))
        state = engine.snapshot(10)
        self.assertEqual(state["cash"], D("70.70"))
        self.assertEqual(state["reserved_cash"], state["cash"])
        self.assertEqual(engine.cancel("bid").remaining, 7)
        self.assertEqual(engine.snapshot(10)["free_cash"], D("70.70"))
        self.assertEqual(engine.on_trade("p2", "sell", 9, 8), [])
        with self.assertRaises(KeyError):
            engine.cancel("bid")
        with self.assertRaises(ValueError):
            engine.place("bid", "buy", 10, 1)

    def test_sell_reservation_and_weighted_average_after_partial_exit(self):
        engine = SpotEngine("100", fee_rate="0.01")
        engine.place("a", "buy", 10, 2)
        engine.place("b", "buy", 14, 2)
        engine.on_trade("p1", "sell", 9, 4)
        engine.place("ask", "sell", 13, 3)
        with self.assertRaises(ValueError):
            engine.place("extra", "sell", 16, "1.01")

        fill, = engine.on_trade("p2", "buy", 15, "1.5")
        self.assertEqual(fill.pnl, D("1.125"))  # 19.5 - 0.195 - 48.48 * 1.5/4
        state = engine.snapshot(12)
        self.assertEqual(state["position"], D("2.5"))
        self.assertEqual(state["reserved_position"], D("1.5"))
        self.assertEqual(state["free_position"], 1)
        self.assertEqual(state["fees"], D("0.675"))
        self.assertEqual(state["cost"], D("30.30"))
        self.assertEqual(state["realized"], fill.pnl)
        self.assertEqual(state["unrealized"], D("-0.30"))
        self.assertEqual(state["cash"], D("70.825"))
        self.assertEqual(state["equity"], D("100.825"))
        self.assertEqual(state["net"], D("0.825"))
        engine.cancel("ask")
        self.assertEqual(engine.snapshot(12)["free_position"], D("2.5"))

    def test_strict_cross_price_time_priority_and_shared_volume(self):
        engine = SpotEngine(100, fee_rate=0)
        for name, price in (("low", 9), ("z", 10), ("a", 10), ("top", 11)):
            engine.place(name, "buy", price, 1)
        self.assertEqual(engine.on_trade("touch", "sell", 11, 4), [])
        self.assertEqual(engine.on_trade("wrong-side", "buy", 8, 4), [])
        fills = engine.on_trade("p1", "sell", "9.5", "2.5")
        self.assertEqual([f.order_id for f in fills], ["top", "z", "a"])
        self.assertEqual([f.size for f in fills], [1, 1, D("0.5")])
        self.assertEqual([o.id for o in engine.orders], ["low", "a"])
        with self.assertRaises(ValueError):
            engine.place("cross", "sell", 10, 1)
        engine.place("high", "sell", 13, 1)
        engine.place("best", "sell", 12, 1)
        self.assertEqual(engine.on_trade("touch2", "buy", 12, 2), [])
        fills = engine.on_trade("p2", "buy", 14, "1.25")
        self.assertEqual([f.order_id for f in fills], ["best", "high"])
        self.assertEqual([f.size for f in fills], [1, D("0.25")])

    def test_replayed_print_cannot_fill_new_orders_or_double_book(self):
        engine = SpotEngine(100, fee_rate=0)
        self.assertEqual(engine.on_trade("old", "sell", 8, 2), [])
        engine.place("bid", "buy", 10, 3)
        self.assertEqual(engine.on_trade("old", "sell", 8, 2), [])
        engine.on_trade("first", "sell", 9, 1)
        engine.on_trade("next", "sell", 7, 1)
        before = engine.snapshot(10)
        self.assertEqual(engine.on_trade("first", "sell", "9.00", "1.0"), [])
        with self.assertRaises(ValueError):
            engine.on_trade("first", "sell", 8, 1)
        self.assertEqual(engine.snapshot(10), before)
        self.assertEqual(engine.orders[0].remaining, 1)

    def test_full_exit_consumes_fractional_cost_without_dust(self):
        with localcontext() as context:
            context.prec = 3  # The caller's context must not alter settlement.
            engine = SpotEngine(1000, fee_rate=0)
            engine.place("a", "buy", 10, 1)
            engine.place("b", "buy", 11, 2)
            engine.on_trade("p1", "sell", 9, 3)
            engine.place("c", "sell", 11, 3)
            for i in range(3):
                engine.on_trade(f"exit-{i}", "buy", 12, 1)
            state = engine.snapshot(12)
        self.assertEqual((state["cost"], state["position"], state["unrealized"]), (0, 0, 0))
        self.assertEqual((state["cash"], state["realized"], state["net"]), (1001, 1, 1))
        self.assertEqual(engine.orders, ())

    def test_invalid_inputs_leave_state_and_ids_intact(self):
        for rate in ("-0.001", "1", "NaN", True):
            with self.assertRaises(ValueError):
                SpotEngine(100, fee_rate=rate)
        engine = SpotEngine(100, fee_rate=0)
        for bad in (0, -1, "NaN", "Infinity", "", None, True, 0.1, "1e-13", "1e18"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    engine.place("bid", "buy", bad, 1)
                with self.assertRaises(ValueError):
                    engine.on_trade("p1", "sell", 9, bad)
                with self.assertRaises(ValueError):
                    engine.snapshot(bad)
        with self.assertRaises(ValueError):
            engine.place("", "buy", 10, 1)
        with self.assertRaises(ValueError):
            engine.on_trade("p1", "unknown", 9, 1)
        with self.assertRaises(ValueError):
            engine.place("short", "sell", 10, 1)
        self.assertEqual(engine.orders, ())
        engine.place("bid", "buy", 10, 1)
        self.assertEqual(engine.on_trade("p1", "sell", 9, 1)[0].id, 1)


class DemoTests(unittest.TestCase):
    def test_replay_reconciles_every_frame_from_incremental_fills(self):
        demo = json.loads(json.dumps(make_demo()))
        self.assertEqual(demo, make_demo())
        initial = cash = D(demo["initial"])
        position = realized = D(0)
        last_at = count = wins = losses = 0
        for frame in demo["frames"]:
            self.assertGreater(frame["at"], last_at)
            last_at = frame["at"]
            for fill in frame["fills"]:
                count += 1
                self.assertEqual(fill["id"], count)
                size, price = D(fill["size"]), D(fill["price"])
                pnl, fee = D(fill["pnl"]), D(fill["fee"])
                self.assertEqual(fee, price * size * D("0.001"))
                if fill["side"] == "buy":
                    self.assertEqual(fill["pnl"], "0")
                    position += size
                    cash -= size * price + fee
                else:
                    self.assertEqual(fill["side"], "sell")
                    position -= size
                    cash += size * price - fee
                    wins += pnl > 0
                    losses += pnl < 0
                realized += pnl
            equity = cash + position * D(frame["price"])
            self.assertEqual(D(frame["cash"]), cash)
            self.assertEqual(D(frame["position"]), position)
            self.assertEqual(D(frame["equity"]), equity)
            self.assertEqual(D(frame["realized"]), realized)
            self.assertEqual(D(frame["net"]), equity - initial)
            self.assertEqual(realized + D(frame["unrealized"]), equity - initial)
        self.assertEqual((count, wins, losses), (39, 15, 4))
        last = demo["frames"][-1]
        self.assertGreater(position, 0)
        self.assertNotEqual(D(last["unrealized"]), 0)
        for side in ("buy", "sell"):
            self.assertGreaterEqual(sum(o["side"] == side for o in last["orders"]), 2)
