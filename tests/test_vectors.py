import sys
import tempfile
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / ".deps")]
import adapter
import vectors


class Provider:
    version = "fixture-v1"

    def vector(self, text):
        return [1.0, 0.0] if "login" in text else [0.0, 1.0]


class VectorTest(unittest.TestCase):
    def test_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            (r / "a.py").write_text("def login(): pass")
            (r / "b.py").write_text("def logout(): pass")
            db = adapter.connect(r, True)
            adapter.index(db, r)
            p = Provider()
            self.assertEqual(vectors.embed(db, r, p)["embedded"], 2)
            self.assertEqual(vectors.embed(db, r, p)["embedded"], 0)
            self.assertEqual(vectors.search(db, "login", p, 1, 0)[0]["name"], "login")
            (r / "a.py").unlink()
            adapter.index(db, r)
            self.assertEqual(db.execute("select count(*) from embeddings").fetchone()[0], 1)
            db.close()
