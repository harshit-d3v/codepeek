import tempfile
import unittest
from pathlib import Path

import test_vectors


class CallSites(unittest.TestCase):
    def test_duplicate_names(self):
        try:
            from desktop import call_sites
        except ModuleNotFoundError as e:
            if e.name == "tkinter":
                self.skipTest("optional desktop unavailable")
            raise
        # A cleanup runs after db.close below. Windows cannot delete an open database.
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "a.py").write_text("def login(): return check()")
        (root / "b.py").write_text("def login(): return other()")
        (root / "app.py").write_text("from a import login as auth\ndef start(): auth()")
        db = test_vectors.adapter.connect(root, True)
        self.addCleanup(db.close)
        test_vectors.adapter.index(db, root)
        a, b = test_vectors.adapter.lookup(db, "definition", "login")
        self.assertEqual(
            [(d, n, r["status"]) for d, n, r in call_sites(db, a)],
            [("in", "start", "potential"), ("out", "check", "unresolved")],
        )
        self.assertEqual([(d, n) for d, n, _ in call_sites(db, b)], [("out", "other")])
