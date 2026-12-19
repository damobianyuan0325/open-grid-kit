"""A fictional tape for exercising the dashboard, with no historical inputs.

Orders, market prints and the fee are invented for UI testing. The tape
deliberately contains both profitable and losing exits. Do not use its P&L
to evaluate performance.
"""

from decimal import Decimal

from .engine import Fill, SpotEngine


# Each row places ONE explicit limit, then replays three market prints.
# Columns: resting side, size, limit, aggressor, print prices in time order.
# Each print has the indicated size. Nothing is priced from previous frames.
_TAPE = (
    ("buy",  2, "20.15", "sell", "20.61 20.43 20.08"),
    ("sell", 2, "21.10", "buy",  "20.28 20.91 21.18"),
    ("buy",  3, "20.45", "sell", "21.39 20.94 20.37"),
    ("sell", 3, "21.75", "buy",  "20.76 21.48 21.89"),
    ("buy",  2, "20.90", "sell", "21.19 21.47 20.39"),
    ("sell", 2, "20.55", "buy",  "20.06 20.27 20.67"),
    ("buy",  3, "19.72", "sell", "20.19 19.88 19.63"),
    ("sell", 3, "20.85", "buy",  "20.42 20.17 21.03"),
    ("buy",  2, "19.82", "sell", "20.64 20.07 19.74"),
    ("sell", 2, "20.58", "buy",  "19.83 20.23 20.68"),
    ("buy",  2, "18.60", "sell", "19.85 19.12 18.21"),
    ("sell", 2, "18.28", "buy",  "17.67 17.94 18.39"),
    ("buy",  4, "16.80", "sell", "17.62 17.35 16.47"),
    ("sell", 4, "18.35", "buy",  "16.92 17.68 18.49"),
    ("buy",  3, "17.88", "sell", "18.82 18.36 17.69"),
    ("sell", 3, "19.04", "buy",  "18.65 18.26 19.23"),
    ("buy",  2, "18.62", "sell", "18.95 18.76 18.34"),
    ("sell", 2, "20.38", "buy",  "19.59 20.12 20.48"),
    ("buy",  3, "19.26", "sell", "20.07 19.48 19.18"),
    ("sell", 3, "20.82", "buy",  "19.87 20.63 21.07"),
    ("buy",  2, "20.09", "sell", "20.78 20.31 19.76"),
    ("sell", 2, "19.83", "buy",  "19.24 19.58 19.94"),
    ("buy",  2, "19.32", "sell", "19.71 19.43 19.08"),
    ("sell", 2, "20.26", "buy",  "19.57 19.98 20.37"),
    ("buy",  3, "19.85", "sell", "20.82 20.61 19.79"),
    ("sell", 3, "21.50", "buy",  "20.49 21.12 21.67"),
    ("buy",  2, "21.02", "sell", "21.34 21.49 20.86"),
    ("sell", 2, "22.43", "buy",  "21.25 22.31 22.72"),
    ("buy",  2, "22.26", "sell", "22.96 22.68 22.14"),
    ("sell", 2, "23.11", "buy",  "22.63 22.94 23.32"),
    ("buy",  3, "22.62", "sell", "23.71 23.42 22.41"),
    ("sell", 3, "24.16", "buy",  "23.68 23.24 24.41"),
    ("buy",  2, "23.78", "sell", "24.83 24.29 23.62"),
    ("sell", 2, "25.14", "buy",  "24.02 24.77 25.63"),
    ("buy",  2, "24.60", "sell", "25.04 25.28 24.11"),
    ("sell", 2, "24.22", "buy",  "23.54 23.93 24.39"),
    ("buy",  3, "22.30", "sell", "23.51 22.79 22.14"),
    ("sell", 3, "23.56", "buy",  "22.82 23.29 23.78"),
    ("buy",  8, "21.25", "sell", "22.69 21.84 21.13"),
)


def _fmt(amount: Decimal) -> str:
    return format(amount, "f")


def _frame(engine: SpotEngine, at: int, price: str, fills: list[Fill]) -> dict:
    stats = engine.snapshot(price)
    fields = ("cash", "position", "equity", "realized", "unrealized", "net")
    return {
        "at": at,
        "price": price,
        **{key: _fmt(stats[key]) for key in fields},
        "orders": [
            {"id": o.id, "side": o.side, "price": _fmt(o.price),
             "remaining": _fmt(o.remaining)}
            for o in engine.orders
        ],
        "fills": [
            {"id": f.id, "side": f.side, "price": _fmt(f.price),
             "size": _fmt(f.size), "fee": _fmt(f.fee), "pnl": _fmt(f.pnl)}
            for f in fills
        ],
    }


def make_demo() -> dict:
    """Return JSON-ready snapshots with only the new fills in each frame."""
    initial = "1000"
    engine = SpotEngine(initial, fee_rate="0.001")
    start_ms = 946_684_800_000  # Fictional timeline starting at 2000-01-01 UTC.
    frames = []

    def tick(aggressor, price, size):
        step = len(frames)
        fills = engine.on_trade(f"print-{step}", aggressor, price, size)
        frames.append(_frame(engine, start_ms + step * 60_000, price, fills))

    for index, (side, size, limit, aggressor, prices) in enumerate(_TAPE, 1):
        engine.place(f"L{index:02d}", side, limit, size)
        for price in prices.split():
            tick(aggressor, price, size)

    # Leave both sides of the order table populated in the final view.
    engine.place("B1", "buy", "20.55", 3)
    engine.place("B2", "buy", "19.75", 2)
    engine.place("S1", "sell", "22.70", 4)
    engine.place("S2", "sell", "23.20", 2)
    tick("buy", "21.63", 1)
    tick("sell", "21.47", 3)
    tick("buy", "22.06", 2)
    return {"initial": initial, "frames": frames}
