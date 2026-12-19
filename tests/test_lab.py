"""Exercise the public CLI and local replay in disposable workspaces."""

import ast
from contextlib import chdir, redirect_stderr, redirect_stdout
from decimal import Decimal
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from dashboard import lab
from dashboard.replay import load_replay


class LabTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.local = self.root / "local"
        self.strategy = self.local / "strategy.py"
        self.trades = self.local / "trades.csv"
        self.replay = self.local / "replay.json"
        self.pending = self.local / lab.PENDING

    def invoke(self, *args, ok=True):
        output = io.StringIO()
        with chdir(self.root), redirect_stdout(output):
            code = lab.main(list(args))
        result = json.loads(output.getvalue())
        self.assertEqual(result["ok"], ok, result)
        self.assertEqual(code, 0 if ok else 1)
        return result

    def test_fresh_cli_and_idempotent_init(self):
        def cli(command):
            result = subprocess.run(
                [sys.executable, "-B", "-m", "dashboard.lab", command],
                cwd=self.root, capture_output=True, text=True, timeout=15,
                env={**os.environ, "PYTHONPATH": str(Path(lab.__file__).parent.parent)},
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)

        self.assertEqual(cli("init")["created"], ["strategy.py", "trades.csv"])
        template = ast.parse(self.strategy.read_text(encoding="utf-8"))
        self.assertEqual([node.name for node in template.body], ["fit", "decide"])
        result = cli("run")
        self.assertEqual((result["train_rows"], result["test_rows"]), (480, 120))
        self.assertEqual((result["fills"], result["open_orders"]), (0, 0))
        self.assertEqual(Decimal(result["equity"]), 1000)
        replay = load_replay(self.local)
        self.assertEqual(set(replay), {"source", "initial", "frames"})
        self.assertEqual(replay["source"], "local")
        self.assertEqual(len(replay["frames"]), 120)
        self.assertFalse(self.pending.exists())
        self.strategy.write_bytes(b"raise AssertionError('init executed strategy')")
        self.trades.write_bytes(b"custom csv")
        before = {f.name: f.read_bytes() for f in self.local.iterdir()}
        self.assertEqual(cli("init")["created"], [])
        self.assertEqual({f.name: f.read_bytes() for f in self.local.iterdir()}, before)

    def test_chronological_split_new_orders_wait_one_tick_and_labels_stay_private(self):
        self.invoke("init")
        self.trades.write_bytes(
            b"at,side,price,size\n1,buy,8,1\n2,sell,9,1\n3,buy,10,1\n"
            b"4,sell,9,2\n5,sell,9.5,1\n6,buy,12,1\n"
        )
        # Explicit test events. No price selection, historical data or model files.
        self.strategy.write_text('''
from decimal import Decimal

def fit(history):
    assert [t["at"] for t in history] == [1, 2, 3]
    assert isinstance(history[0]["size"], Decimal)
    print("test diagnostics")
    return {"private-model": 3}

def decide(model, tick, account, orders):
    model["private-model"] += 1
    assert tick["at"] == model["private-model"]
    assert isinstance(tick["price"], Decimal)
    if tick["at"] == 4:
        assert not orders and account["cash"] == 100
        return [{"action":"place", "id":"private-entry", "side":"buy", "price":"10", "size":2}]
    if tick["at"] == 5:
        assert account["cash"] == Decimal("89.9")
        assert orders[0].id == "private-entry" and orders[0].remaining == 1
        return [{"action":"cancel", "id":"private-entry"},
                {"action":"place", "id":"private-exit", "side":"sell", "price":11, "size":1}]
    assert not orders and account["position"] == 0
    return []
''', encoding="utf-8")
        with redirect_stderr(io.StringIO()) as diagnostics:
            result = self.invoke("run", "--initial", "100", "--fee-rate", "0.01",
                                 "--train-ratio", "0.5")
        self.assertIn("test diagnostics", diagnostics.getvalue())
        self.assertEqual((result["train_rows"], result["test_rows"], result["fills"]), (3, 3, 2))
        self.assertEqual(Decimal(result["fees"]), Decimal("0.21"))
        self.assertEqual(Decimal(result["net"]), Decimal("0.79"))
        data = self.replay.read_bytes()
        self.assertNotIn(b"private-", data)
        self.assertNotIn(b"diagnostics", data)
        frames = load_replay(self.local)["frames"]
        self.assertEqual([f["at"] for f in frames], [4, 5, 6])
        self.assertEqual([len(f["fills"]) for f in frames], [0, 1, 1])
        self.assertEqual([o["id"] for f in frames for o in f["orders"]], ["1", "2"])
        self.assertEqual({f.name for f in self.local.iterdir()},
                         {"strategy.py", "trades.csv", "replay.json"})

    def test_invalid_training_or_replay_data_rejected_before_executing_code(self):
        self.invoke("init")
        self.strategy.write_bytes(b"raise AssertionError('script should not run')")
        for rows in ("2,buy,8,1\n1,sell,7,2", "1,buy,8,1\n1,sell,8,2",
                     "1,buy,NaN,2\n2,buy,7,2", "1,sell,8,1\n2,buy,4,0",
                     "1,unknown,8,1", "1.5,sell,8,2", "1,sell,8"):
            with self.subTest(rows=rows):
                self.trades.write_text("at,side,price,size\n" + rows, encoding="utf-8")
                error = self.invoke("run", ok=False)["error"]
                self.assertIn("trades.csv line", error)
        self.assertTrue(self.pending.is_dir())
        self.assertFalse(self.replay.exists())

    def test_failed_run_and_write_preserve_previous_bytes_until_successful_retry(self):
        self.invoke("init")
        self.invoke("run")
        previous = self.replay.read_bytes()
        for option in (("--train-ratio", "0"), ("--train-ratio", "1"),
                       ("--fee-rate", "NaN"), ("--initial", "-5")):
            self.invoke("run", *option, ok=False)
            self.assertTrue(self.pending.is_dir())
            self.assertEqual(self.replay.read_bytes(), previous)
        self.strategy.write_text(lab.TEMPLATE.replace("return []", "return [{}]"), encoding="utf-8")
        self.assertIn("decide", self.invoke("run", ok=False)["error"])
        self.strategy.write_text(lab.TEMPLATE, encoding="utf-8")
        with patch.object(os, "replace", side_effect=OSError("write interrupted")):
            self.assertIn("write interrupted", self.invoke("run", "--initial", "50", ok=False)["error"])
        self.assertTrue(self.pending.is_dir())
        self.assertEqual(self.replay.read_bytes(), previous)
        with self.assertRaises(ValueError):
            load_replay(self.local)
        self.invoke("run", "--initial", "50")
        self.assertEqual(load_replay(self.local)["initial"], "50")
        self.assertFalse(self.pending.exists())
        self.assertEqual(len(list(self.local.iterdir())), 3)

    def test_size_limits_abort_without_partial_output(self):
        self.invoke("init")
        for name in ("MAX_ROWS", "MAX_FRAMES", "MAX_REPLAY_BYTES"):
            with self.subTest(name=name), patch.object(lab, name, 20):
                self.assertIn("exceeds", self.invoke("run", ok=False)["error"])
                self.assertFalse(self.replay.exists())
                self.assertTrue(self.pending.is_dir())

    def test_linked_paths_are_refused_including_dangling_links(self):
        other = self.root / "other"
        other.mkdir()
        try:
            self.local.symlink_to(other, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"symlink creation is unavailable: {exc}")
        self.invoke("init", ok=False)
        self.invoke("run", ok=False)
        self.assertEqual(list(other.iterdir()), [])
        self.local.unlink()
        self.local.mkdir()
        outside = other / "file"
        self.strategy.symlink_to(outside)
        self.invoke("init", ok=False)
        self.assertFalse(outside.exists())
        self.strategy.unlink()
        self.invoke("init")
        outside.write_bytes(b"private")
        for path in (self.strategy, self.trades, self.replay):
            with self.subTest(path=path.name):
                path.unlink(missing_ok=True)
                path.symlink_to(outside)
                self.assertIn("link", self.invoke("run", ok=False)["error"])
                self.assertEqual(outside.read_bytes(), b"private")
                path.unlink()
                self.invoke("init")
