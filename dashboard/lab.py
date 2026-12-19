"""Initialize a private workspace and replay one trusted Python strategy offline.

Only 'run' executes local/strategy.py. It has ordinary Python permissions.
Use one process at a time. The lab does not sandbox your code.
"""

import argparse
import csv
from contextlib import redirect_stdout
from decimal import localcontext
import hashlib
import io
import json
import os
from pathlib import Path
import random
import stat
import sys
import tempfile

from .demo import _fmt, _frame
from .engine import SpotEngine, _amount, _MATH


MAX_REPLAY_BYTES = 8 * 1024 * 1024
MAX_FRAMES = 10_000
MAX_ROWS = 100_000
PENDING = ".replay-pending"

TEMPLATE = '''def fit(history):
    """Training ticks only. Return your own in-memory model."""
    return None


def decide(model, tick, account, orders):
    """Return a list of place/cancel intents. See docs/lab.md for the format."""
    return []
'''


def _sample() -> str:
    """Deterministic, fictional prints independent of the dashboard demo."""
    rng = random.Random(7)
    cents = 3000
    lines = ["at,side,price,size"]
    for i in range(600):
        cents += rng.randint(-25, 25)
        side = rng.choice(("buy", "sell"))
        at = 978_307_200_000 + i * 60_000
        lines.append(f"{at},{side},{cents // 100}.{cents % 100:02d},{rng.randint(1, 8)}")
    return "\n".join(lines) + "\n"


def _exists(path: Path, *, folder=False) -> bool:
    """Reject links, including dangling symlinks and Windows junctions."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    expected = stat.S_ISDIR if folder else stat.S_ISREG
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    if reparse or not expected(info.st_mode):
        raise ValueError(f"unexpected file type or link: {path.name}")
    return True


def _read(path: Path, limit: int) -> bytes:
    if not _exists(path):
        raise ValueError(f"missing local/{path.name}. Run 'python3 -B -m dashboard.lab init'")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path.name} exceeds {limit} bytes")
    return data


def _init(root: Path) -> dict:
    if not _exists(root, folder=True):
        root.mkdir(mode=0o700)
    sources = {"strategy.py": TEMPLATE, "trades.csv": _sample()}
    missing = [name for name in sources if not _exists(root / name)]
    for name in missing:
        with (root / name).open("x", encoding="utf-8", newline="") as stream:
            stream.write(sources[name])
    return {"ok": True, "created": missing, "kept": [n for n in sources if n not in missing]}


def _ticks(data: bytes) -> list[dict]:
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if next(rows, None) != ["at", "side", "price", "size"]:
        raise ValueError("expected CSV header: at,side,price,size")
    ticks = []
    previous = -1
    with localcontext(_MATH):
        for row in rows:
            if len(ticks) >= MAX_ROWS:
                raise ValueError(f"CSV exceeds {MAX_ROWS} data rows")
            try:
                if len(row) != 4:
                    raise ValueError("expected four columns")
                at, side, price, size = row
                if not at.isascii() or not at.isdecimal() or not previous < int(at) <= 8640000000000000:
                    raise ValueError("at must be strictly increasing UTC milliseconds")
                if side not in ("buy", "sell"):
                    raise ValueError("side must be buy or sell (aggressor)")
                previous = int(at)
                ticks.append({"at": previous, "side": side,
                              "price": _amount(price), "size": _amount(size)})
            except ValueError as exc:
                raise ValueError(f"trades.csv line {rows.line_num}: {exc}") from exc
    return ticks


def _apply(engine: SpotEngine, actions, labels: dict[str, str]) -> None:
    if not isinstance(actions, list):
        raise ValueError("decide must return a list of actions or []")
    for action in actions:
        if not isinstance(action, dict):
            raise ValueError("each action must be a dictionary")
        if action.get("action") == "place" and set(action) == {"action", "id", "side", "price", "size"}:
            order = engine.place(action["id"], action["side"], action["price"], action["size"])
            labels[order.id] = str(len(labels) + 1)
        elif action.get("action") == "cancel" and set(action) == {"action", "id"}:
            try:
                engine.cancel(action["id"])
            except KeyError as exc:
                raise ValueError("cancel requires an open order ID") from exc
        else:
            raise ValueError("expected place(action,id,side,price,size) or cancel(action,id)")


def _input_digest(script: bytes, trades: bytes) -> str:
    return hashlib.sha256(len(script).to_bytes(8, "big") + script + trades).hexdigest()


def _replay(root: Path, args) -> tuple[dict, bytearray]:
    engine = SpotEngine(args.initial, fee_rate=args.fee_rate)
    raw_csv = _read(root / "trades.csv", 16 * 1024 * 1024)
    ticks = _ticks(raw_csv)
    with localcontext(_MATH):
        ratio = _amount(args.train_ratio)
        split = int(len(ticks) * ratio)
    if not 0 < split < len(ticks):
        raise ValueError("choose --train-ratio in (0, 1) leaving at least one row in each set")
    if len(ticks) - split > MAX_FRAMES:
        raise ValueError(f"test set exceeds {MAX_FRAMES} frames. Use fewer rows or a larger train ratio")

    # Read the exact file without importing a cached or neighboring module.
    script = root / "strategy.py"
    scope = {"__name__": "local_strategy", "__file__": str(script)}
    raw_script = _read(script, 1024 * 1024)
    digest = _input_digest(raw_script, raw_csv)
    exec(compile(raw_script, str(script), "exec"), scope)
    if not all(callable(scope.get(name)) for name in ("fit", "decide")):
        raise ValueError("strategy.py must define fit(history) and decide(model, tick, account, orders)")
    model = scope["fit"](ticks[:split])
    labels = {}
    count = 0
    initial = _fmt(engine.snapshot(ticks[split]["price"])["initial"])
    header = {"source": "local", "initial": initial, "_input_digest": digest}
    output = bytearray(json.dumps(header).encode()[:-1] + b',"frames":[')
    for index, tick in enumerate(ticks[split:], split):
        # This print can only fill orders left open by earlier calls.
        price = tick["price"]
        fills = engine.on_trade(str(tick["at"]), tick["side"], price, tick["size"])
        count += len(fills)
        account = engine.snapshot(price)
        try:
            actions = scope["decide"](model, tick.copy(), account, engine.orders)
            _apply(engine, actions, labels)
        except Exception as exc:
            raise ValueError(f"decide at {tick['at']}: {exc}") from exc

        frame = _frame(engine, tick["at"], _fmt(price), fills)
        for order in frame["orders"]:
            order["id"] = labels[order["id"]]  # Keep private labels out of the UI.
        if index != split:
            output.extend(b",")
        output.extend(json.dumps(frame, separators=(",", ":")).encode())
        if len(output) + 2 > MAX_REPLAY_BYTES:
            raise ValueError("replay exceeds 8 MiB. Reduce test rows or open orders")
    output.extend(b"]}")
    if digest != _input_digest(_read(script, 1024 * 1024), _read(root / "trades.csv", 16 * 1024 * 1024)):
        raise ValueError("inputs changed during run, retry with stable files")
    stats = engine.snapshot(ticks[-1]["price"])
    fields = ("initial", "fees", "cash", "position", "equity", "realized", "unrealized", "net")
    return {
        "ok": True, "train_rows": split, "test_rows": len(ticks) - split,
        "fills": count, "open_orders": len(engine.orders),
        **{key: _fmt(stats[key]) for key in fields},
    }, output


def _run(root: Path, args) -> dict:
    if not _exists(root, folder=True):
        raise ValueError("run 'python3 -B -m dashboard.lab init' first")
    # Readers must ignore the previous replay during a run and after any error.
    # A successful retry atomically replaces it and clears the marker.
    pending = root / PENDING
    if not _exists(pending, folder=True):
        pending.mkdir()
    if any(pending.iterdir()):
        raise ValueError(f"expected an empty local/{PENDING} directory")
    target = root / "replay.json"
    if _exists(target):
        previous = json.loads(_read(target, MAX_REPLAY_BYTES))
        if not isinstance(previous, dict) or previous.get("source") != "local":
            raise ValueError("move unrelated local/replay.json aside before running")

    with redirect_stdout(sys.stderr):
        stats, output = _replay(root, args)
    temp = tempfile.NamedTemporaryFile(dir=root, delete=False)
    try:
        with temp:
            temp.write(output)
        os.replace(temp.name, target)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    pending.rmdir()
    return stats


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="create missing files in local/ without overwriting")
    run = commands.add_parser("run", help="execute trusted local/strategy.py, then save replay.json")
    run.add_argument("--initial", default="1000", help="starting quote balance (default: 1000)")
    run.add_argument("--fee-rate", default="0.001", help="fee fraction per fill (default: 0.001)")
    run.add_argument("--train-ratio", default="0.8", help="chronological training fraction (default: 0.8)")
    root = Path.cwd() / "local"
    args = parser.parse_args(argv)
    try:
        result = _init(root) if args.command == "init" else _run(root, args)
    except (Exception, SystemExit) as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
