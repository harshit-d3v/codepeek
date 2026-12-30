"""Compare a trusted example application's execution with CodePeek's static results."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_cli import CLI

ROOT = Path(__file__).resolve().parents[1]


class CheckoutDemo(unittest.TestCase):
    def test_store(self):
        with tempfile.TemporaryDirectory() as temp:
            demo = Path(temp) / "store demo"
            shutil.copytree(
                ROOT / "fixtures/store-demo",
                demo,
                ignore=shutil.ignore_patterns(".codepeek", "__pycache__", "orders.sqlite*"),
            )

            def run(*args):
                return subprocess.check_output(args, cwd=demo, text=True, timeout=15)

            def peek(*args):
                return json.loads(run(*CLI, *args, "--json"))

            # Only this test runs the bundled application. The indexer never executes it.
            peek("index", ".")
            self.assertFalse((demo / "orders.sqlite").exists())
            self.assertEqual(run(sys.executable, "app.py").strip(), "Order saved for Sam. Total $8.00")
            self.assertTrue((demo / "orders.sqlite").is_file())
            run(sys.executable, "-m", "unittest", "discover", "-s", "tests")
            (definition,) = peek("definition", "checkout")
            self.assertEqual((definition["path"], definition["line"]), ("store/orders.py", 3))
            calls = peek("callers", "checkout")
            self.assertEqual(
                [(r["owner"], r["line"]) for r in calls],
                [("main", 8), ("Orders.test_checkout", 11), ("Orders.test_invalid_quantity", 16)],
            )
            self.assertTrue(all(r["candidates"] == "store/orders.py:3" for r in calls))
            impact = peek("impact", "store/pricing.py")
            self.assertEqual(
                {r["path"]: r["distance"] for r in impact},
                {"store/pricing.py": 0, "store/orders.py": 1, "app.py": 2, "tests/test_orders.py": 2},
            )
            self.assertEqual(
                {s["path"] for s in peek("context", "checkout")["snippets"]}, {r["path"] for r in impact}
            )
            self.assertEqual(peek("index", ".")["indexed"], 0)
