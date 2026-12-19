"""Read only the completed output of the local lab, never execute its code."""
import json
from pathlib import Path
import re

from .lab import _exists, _input_digest, _read, MAX_FRAMES, MAX_REPLAY_BYTES, PENDING

NUM = re.compile(r"-?[0-9]{1,60}(?:\.[0-9]{1,40})?")
FIELDS = {"price", "cash", "position", "equity", "realized", "unrealized", "net"}


def _valid_numbers(row, keys):
    return all(isinstance(row[k], str) and NUM.fullmatch(row[k]) for k in keys)


def _validate(data):
    if (set(data) != {"source", "initial", "frames"} or data["source"] != "local"
            or not _valid_numbers(data, ["initial"]) or not isinstance(data["frames"], list)
            or not 1 <= len(data["frames"]) <= MAX_FRAMES):
        raise ValueError("invalid replay")
    last = -1
    for row in data["frames"]:
        if (set(row) != FIELDS | {"at", "orders", "fills"} or not _valid_numbers(row, FIELDS)
                or type(row["at"]) is not int or not last < row["at"] <= 8_640_000_000_000_000):
            raise ValueError("invalid frame")
        last = row["at"]
        for key, numbers in (("orders", {"price", "remaining"}), ("fills", {"price", "size", "pnl", "fee"})):
            if not isinstance(row[key], list):
                raise ValueError("invalid events")
            for item in row[key]:
                if (set(item) != numbers | {"id", "side"} or not _valid_numbers(item, numbers)
                        or item["side"] not in ("buy", "sell") or type(item["id"]) not in (int, str)
                        or not re.fullmatch(r"[0-9]{1,16}", str(item["id"]))):
                    raise ValueError("invalid event")
    return data


def load_replay(root=Path("local")):
    pending = root / PENDING
    file = root / "replay.json"
    inputs = [root / "strategy.py", root / "trades.csv"]
    try:
        if not _exists(root, folder=True) or pending.exists() or pending.is_symlink():
            raise ValueError("no completed local run")
        modified = file.stat().st_mtime_ns
        data = json.loads(_read(file, MAX_REPLAY_BYTES))
        expected = _input_digest(_read(inputs[0], 1024 * 1024), _read(inputs[1], 16 * 1024 * 1024))
        if not isinstance(data, dict) or data.pop("_input_digest", None) != expected:
            raise ValueError("input files do not match replay")
        _validate(data)
        if (pending.exists() or file.stat().st_mtime_ns != modified
                or any(p.stat().st_mtime_ns > modified for p in inputs)):
            raise ValueError("stale replay")
        return data
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as exc:
        raise ValueError("Local replay missing, stale or invalid. Check inputs and run dashboard.lab run again.") from exc
