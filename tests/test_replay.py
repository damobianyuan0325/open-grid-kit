"""Local results must be complete, current and restricted to display fields."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dashboard.demo import make_demo
from dashboard.lab import _input_digest
from dashboard.replay import load_replay


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        for name in ("trades.csv", "strategy.py"):
            (self.root / name).touch()
        self.data = dict(make_demo(), source="local")
        for frame in self.data["frames"]:
            for order in frame["orders"]:
                order["id"] = "1"
        self.path = self.root / "replay.json"

    def write(self):
        data = dict(self.data, _input_digest=_input_digest(b"", b""))
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def test_stale_or_pending_replay_does_not_load(self):
        self.write()
        self.assertEqual(load_replay(self.root), self.data)
        stamp = self.path.stat().st_mtime - 60
        os.utime(self.path, (stamp, stamp))
        with self.assertRaises(ValueError):
            load_replay(self.root)
        self.write()
        (self.root / ".replay-pending").mkdir()
        with self.assertRaises(ValueError):
            load_replay(self.root)

    def test_changed_inputs_with_old_mtime_are_refused(self):
        self.write()
        self.assertNotIn("_input_digest", load_replay(self.root))
        csv = self.root / "trades.csv"
        stamp = csv.stat().st_mtime - 60
        csv.write_bytes(b"new input")
        os.utime(csv, (stamp, stamp))
        with self.assertRaises(ValueError):
            load_replay(self.root)

    def test_unknown_fields_or_arbitrary_labels_are_not_served(self):
        first = self.data["frames"][0]
        for item, key, value in [(self.data, "extra", True), (first, "note", "text"),
                                  (first["orders"][0], "id", "internal"),
                                  (first, "cash", "NaN"), (first, "at", -1)]:
            with self.subTest(key=key):
                original = item.get(key)
                item[key] = value
                self.write()
                with self.assertRaises(ValueError):
                    load_replay(self.root)
                if original is None:
                    del item[key]
                else:
                    item[key] = original
