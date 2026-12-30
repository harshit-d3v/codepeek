import sqlite3
import unittest

import test_cli
from test_vectors import adapter


class Storage(unittest.TestCase):
    setUp = test_cli.CLIIntegration.setUp
    cli = test_cli.CLIIntegration.cli

    def test_upgrade_preserves_sparse_ids_and_fts(self):
        folder = self.root / ".codepeek"
        folder.mkdir(mode=0o700)
        db = sqlite3.connect(folder / "index.db")
        self.addCleanup(db.close)
        db.create_function(
            "stable_symbol", 4, lambda *args: adapter.symbol_id(self.root, *args)
        )
        for v in range(5):
            db.executescript(adapter.core("migration", str(v).encode()))
        with db:
            db.execute(
                "insert into files(rowid,path,lang) values(42,'app.py','python')"
            )
            db.execute(
                "insert into chunks(rowid,source,path) values(42,'def run(): pass','app.py')"
            )
            db.execute("""insert into hits(rowid,path,name,kind,line,col,qualified,signature,symbol_id)
                values(99,'app.py','run','function',1,5,'run','def run(): pass','sym:existing')""")
            db.execute("create table embeddings(symbol integer)")
            db.execute("insert into embeddings values(99)")
        self.cli("init")
        self.assertEqual(db.execute("pragma user_version").fetchone()[0], 5)
        self.assertEqual(db.execute("select file_id from files").fetchone()[0], 42)
        self.assertEqual(
            db.execute(
                "select name from symbols join embeddings on id=symbol"
            ).fetchone()[0],
            "run",
        )
        self.assertEqual(self.cli("text", "run")[0]["path"], "app.py")
        self.assertEqual(
            self.cli("definition", "sym:existing")[0]["signature"], "def run(): pass"
        )
        (self.root / "app.py").write_text("def work(): pass")
        self.cli("index")
        self.assertFalse(self.cli("text", "run"))
        self.assertEqual(self.cli("text", "work")[0]["path"], "app.py")

    def test_shared_signatures_and_deletion(self):
        path = self.root / "app.py"
        source = "def run(): return f() + f()"
        path.write_text(source)
        self.cli("index")
        db = sqlite3.connect(self.root / ".codepeek/index.db")
        self.addCleanup(db.close)
        self.assertEqual(db.execute("select count(*) from hit_lines").fetchone()[0], 1)
        self.assertEqual(
            [h["signature"] for h in self.cli("callers", "f")], [source, source]
        )
        path.unlink()
        self.cli("index")
        for table in ("hit_lines", "occurrences", "chunks"):
            self.assertFalse(db.execute("select * from " + table).fetchall())
        self.assertFalse(db.execute("pragma foreign_key_check").fetchall())
