"""Offline checks for the public feed adapter and local HTTP service."""
from http.client import HTTPConnection, IncompleteRead
import json
from threading import Thread
import unittest
from unittest.mock import Mock, call, patch

from dashboard import market
from dashboard.__main__ import serve


END = 120_000_000
NOW = END + 12_000
STEP = 300_000
META = {
    "tokens": [{"index": 83, "name": "USDC"}, {"index": 15, "name": "HYPE"}],
    "universe": [{"index": 4, "tokens": [83, 15]}, {"index": 97, "tokens": [15, 83]}],
}


def candle(start):
    return dict(t=start, T=start + STEP - 1, s="@97", i="5m",
                o="9.9", h="11", l="9", c="10", v="0")


def levels(*prices):
    return [dict(px=price, sz="2") for price in prices]


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.book = dict(coin="@97", time=NOW,
                         levels=[levels("9.99", "9.98"), levels("10.01", "10.02")])
        self.rows = [candle(END - i * STEP) for i in range(1, 73)]

    def snapshot(self):
        self.fetch = Mock(side_effect=[META, self.rows, self.book])
        return market.public_snapshot(self.fetch, clock=lambda: NOW / 1000)

    def test_sparse_indices_and_closed_candles(self):
        self.rows.extend([candle(END), candle(END - 73 * STEP)])
        data = self.snapshot()
        self.assertEqual(self.fetch.call_args_list, [
            call({"type": "spotMeta"}),
            call({"type": "candleSnapshot", "req": {
                "coin": "@97", "interval": "5m", "startTime": END - 72 * STEP,
                "endTime": END - 1,
            }}),
            call({"type": "l2Book", "coin": "@97"}),
        ])
        self.assertEqual(data["source"], "hyperliquid")
        self.assertEqual(data["time"], NOW)
        self.assertEqual(data["bids"], [["9.99", "2"], ["9.98", "2"]])
        self.assertEqual(data["asks"], [["10.01", "2"], ["10.02", "2"]])
        self.assertEqual(data["candles"], [
            [t, "9.9", "11", "9", "10", "0"] for t in range(END - 72 * STEP, END, STEP)
        ])

    def test_missing_latest_or_intermediate_candle(self):
        original = self.rows
        for missing in [0, 27]:
            self.rows = original[:missing] + original[missing+1:]
            with self.assertRaises(ValueError):
                self.snapshot()

    def test_truncated_response(self):
        with patch.object(market, "public_snapshot", side_effect=IncompleteRead(b"partial")):
            self.assertIsNone(market.Market("hyperliquid").snapshot())

    def test_missing_or_ambiguous_pair(self):
        for pairs in (META["universe"][:1], META["universe"] + [{"index": 3, "tokens": [15, 83]}]):
            with self.subTest(pairs=pairs), self.assertRaises(ValueError):
                market.spot_coin(dict(META, universe=pairs))

    def test_reject_invalid_book(self):
        original = self.book
        for change in (
            dict(coin="@4"), dict(time=NOW - 60_001), dict(time=NOW + 5_001),
            dict(levels=[[], levels("11")]), dict(levels=[levels("11"), levels("10")]),
            dict(levels=[levels("8", "9"), levels("11")]),
            dict(levels=[levels("9"), levels("10", "10")]),
            dict(levels=[levels("9"), [dict(px="10", sz="0")]]),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.book = dict(original, **change)
                self.snapshot()

    def test_reject_invalid_candles(self):
        first, *rest = self.rows
        for change in (dict(s="@4"), dict(i="1m"), dict(T=END), dict(h="9.5"),
                       dict(o="NaN"), dict(v="-1"), rest[0]):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.rows = [dict(first, **change), *rest]
                self.snapshot()


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.opener = self.enterContext(patch.object(market, "build_opener",
                                                     side_effect=AssertionError("offline only")))

    def start(self, source="demo"):
        server = self.enterContext(serve(0, source))
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def request(self, path, status=200, method="GET", **headers):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            conn.request(method, path, headers=headers)
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, status)
            if method == "GET":
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                if path.startswith("/api/"):
                    self.assertEqual(response.headers.get_content_type(), "application/json")
                    return json.loads(body)
            return body
        finally:
            conn.close()

    def test_offline_routes(self):
        self.start()
        self.assertEqual(self.request("/"), self.request("/hype-grid"))
        for path in ("/flow", "/app.js", "/style.css", "/flow.js", "/flow.css"):
            with self.subTest(path=path):
                self.assertTrue(self.request(path))
        self.assertTrue(self.request("/api/demo")["frames"])
        data = self.request("/api/market", Host=f"localhost:{self.port}")
        self.assertEqual(data["source"], "demo")
        self.assertTrue(data["candles"])
        self.opener.assert_not_called()

    def test_read_only_and_local_only(self):
        self.start()
        self.request("/api/unknown", 404)
        self.request("/api/market", 403, Host=f"example.invalid:{self.port}")
        self.request("/api/demo", 501, method="POST")

    def test_cache_expiry_failure_and_recovery(self):
        snap = dict(source="hyperliquid", time=NOW)
        recovered = dict(snap, time=NOW + 20_000)
        unavailable = {"error": "public market unavailable"}
        with patch.object(market, "time") as clock, patch.object(
            market, "public_snapshot", side_effect=[snap, TimeoutError(), recovered]
        ) as fetch:
            self.start("hyperliquid")
            self.assertTrue(self.request("/api/demo")["frames"])
            fetch.assert_not_called()
            for tick, status, expected in (
                (0, 200, snap), (9, 200, snap), (10, 503, unavailable),
                (19, 503, unavailable), (20, 200, recovered),
            ):
                clock.monotonic.return_value = tick
                self.assertEqual(self.request("/api/market", status), expected)
            self.assertEqual(fetch.call_count, 3)
