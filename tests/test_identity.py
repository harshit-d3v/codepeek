import sqlite3
import unittest
from contextlib import closing

import test_cli
import test_vectors


class Identity(unittest.TestCase):
    setUp = test_cli.CLIIntegration.setUp
    cli = test_cli.CLIIntegration.cli

    def test_reindex(self):
        source = "class Store:\n    def get(self): return 1\n    def get(self): return 2\n"
        for file in ("a.py", "b.py"):
            (self.root / file).write_text(source)
        self.cli("index")
        keys = [row["symbol_id"] for row in self.cli("definition", "Store.get")]
        self.assertEqual(len(set(keys)), 4)
        (self.root / "a.py").write_text("# moved\n" + source.replace("return 1", "return 3"))
        self.cli("index")
        self.assertEqual(self.cli("definition", keys[0])[0]["line"], 3)
        self.cli("index", "--rebuild")
        self.assertEqual(keys, [r["symbol_id"] for r in self.cli("search", "get")])
        (self.root / "b.py").unlink()
        self.cli("index")
        self.assertFalse(self.cli("definition", keys[-1]))

    def test_version_three_backfill(self):
        folder = self.root / ".codepeek"
        folder.mkdir(mode=0o700)
        with closing(sqlite3.connect(folder / "index.db")) as db, db:
            for v in range(4):
                db.executescript(test_vectors.adapter.core("migration", str(v).encode()))
            db.execute("insert into files(path, lang) values('app.py','python')")
            for kind in ("function", "call", "function"):
                db.execute(
                    "insert into hits(path,name,kind,qualified) values('app.py','run',?,'run')", (kind,)
                )
        self.cli("init")
        keys = [r["symbol_id"] for r in self.cli("definition", "run")]
        self.assertEqual(
            keys,
            [test_vectors.adapter.symbol_id(self.root, "app.py", "run", "function", n) for n in (1, 2)],
        )
