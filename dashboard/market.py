"""Public spot data only. No account identifiers or exchange actions."""
from decimal import Decimal
from http.client import HTTPException
import json
import math
import threading
import time
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

INFO = "https://api.hyperliquid.xyz/info"
STEP = 300_000
BARS = 72


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def post(payload):
    request = Request(INFO, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    with build_opener(NoRedirect).open(request, timeout=5) as response:
        raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("oversize response")
        return json.loads(raw)


def spot_coin(meta):
    symbols = {item["index"]: item["name"] for item in meta["tokens"]}
    matches = [
        pair["index"] for pair in meta["universe"]
        if [symbols.get(i) for i in pair["tokens"]] == ["HYPE", "USDC"]
    ]
    if len(matches) != 1 or type(matches[0]) is not int or matches[0] < 0:
        raise ValueError("expected a unique HYPE/USDC spot pair")
    return f"@{matches[0]}"


def _number(raw, *, zero=False):
    if not isinstance(raw, str) or not 0 < len(raw) <= 48:
        raise ValueError("expected a decimal string")
    x = Decimal(raw)
    if not x.is_finite() or x < 0 or x > 10**18 or (not x and not zero) or x.as_tuple().exponent < -18:
        raise ValueError("invalid market value")
    return format(x, "f")


def _bars(rows, coin, end):
    bars = []
    for row in rows:
        start = row["t"]
        if type(start) is not int or start % STEP or row["s"] != coin or row["i"] != "5m":
            raise ValueError("wrong instrument or interval")
        if not end - BARS * STEP <= start < end:
            continue
        if row["T"] != start + STEP - 1:
            raise ValueError("unexpected candle boundary")
        fields = [_number(row[key]) for key in "ohlc"]
        op, high, low, close = map(Decimal, fields)
        if not low <= min(op, close) <= max(op, close) <= high:
            raise ValueError("invalid OHLC")
        bars.append([start, *fields, _number(row["v"], zero=True)])
    bars.sort()
    if len(bars) != BARS or len({row[0] for row in bars}) != BARS:
        raise ValueError("missing or duplicate candles")
    return bars


def _levels(rows, descending):
    parsed = [[_number(row["px"]), _number(row["sz"])] for row in rows[:20]]
    prices = [Decimal(pair[0]) for pair in parsed]
    if not prices or sorted(set(prices), reverse=descending) != prices:
        raise ValueError("invalid price levels")
    return parsed


def public_snapshot(fetch=post, clock=time.time):
    coin = spot_coin(fetch({"type": "spotMeta"}))
    end = int(clock() * 1000) // STEP * STEP
    rows = fetch({"type": "candleSnapshot", "req": {
        "coin": coin, "interval": "5m", "startTime": end - BARS * STEP, "endTime": end - 1,
    }})
    bars = _bars(rows, coin, end)
    book = fetch({"type": "l2Book", "coin": coin})
    if book["coin"] != coin or type(book["time"]) is not int:
        raise ValueError("wrong order book")
    if not -5_000 <= clock() * 1000 - book["time"] <= 60_000:
        raise ValueError("stale order book")
    bids, asks = book["levels"]
    bids, asks = _levels(bids, True), _levels(asks, False)
    if Decimal(bids[0][0]) >= Decimal(asks[0][0]):
        raise ValueError("crossed order book")
    return dict(source="hyperliquid", time=book["time"], bids=bids, asks=asks, candles=bars)


def synthetic_snapshot():
    """An invented static chart and book for offline use."""
    end = 1_704_088_800_000
    bars = []
    price = 24.0
    for i in range(BARS):
        op = price
        price = 24 + math.sin(i / 6) * .38 + math.sin(i * 1.76) * .11 + i * .01
        margin = .04 + .08 * math.cos(i) ** 2
        values = op, max(op, price) + margin, min(op, price) - margin, price, 37 + i * 41 % 123
        bars.append([end - (BARS - i) * STEP, *(f"{v:.3f}" for v in values)])

    def levels(sign):
        return [[f"{price + sign * i * .005:.3f}", f"{2 + (i * 17 + sign * 9) % 37:.2f}"]
                for i in range(1, 21)]

    return dict(source="demo", time=end, bids=levels(-1), asks=levels(1), candles=bars)


class Market:
    """Coalesce requests from nearby page refreshes, including failures."""
    def __init__(self, source):
        if source not in ("demo", "hyperliquid"):
            raise ValueError("unknown source")
        self.source = source
        self.lock = threading.Lock()
        self.value = None
        self.expires = 0

    def snapshot(self):
        with self.lock:
            if time.monotonic() >= self.expires:
                self.value = None
                try:
                    if self.source == "demo":
                        self.value = synthetic_snapshot()
                    else:
                        self.value = public_snapshot()
                except (HTTPException, URLError, OSError, ValueError, ArithmeticError, KeyError, TypeError, IndexError):
                    pass
                self.expires = time.monotonic() + 10
            return self.value
