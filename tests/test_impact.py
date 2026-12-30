import sqlite3
import unittest
from contextlib import closing

import test_cli


class Impact(unittest.TestCase):
    setUp = test_cli.CLIIntegration.setUp
    cli = test_cli.CLIIntegration.cli

    def test_large_unrelated_graph(self):
        (self.root / "lib.py").write_text("def api(): pass")
        (self.root / "consumer.py").write_text("import lib")
        self.cli("index")
        with closing(sqlite3.connect(self.root / ".codepeek/index.db")) as db, db:
            db.executemany("insert into files(path) values(?)", ((str(i),) for i in range(225)))
            db.execute("""insert into imports(path,module,target)
                          select a.path,'x',b.path from files a cross join files b
                          where a.path not like '%.py' and b.path not like '%.py'""")
        self.assertEqual([x["path"] for x in self.cli("impact", "api")], ["lib.py", "consumer.py"])
        self.assertEqual(len(self.cli("graph", "--offset", "50000", "--limit", "2")), 2)

    def test_bfs_pagination(self):
        for name, source in {
            "a": "import d",
            "b": "import a",
            "c": "import a",
            "d": "import b\nimport c",
            "e": "import d",
        }.items():
            (self.root / (name + ".py")).write_text(source)
        self.cli("index")
        self.assertEqual(len(self.cli("impact", "a.py", "--depth", "0")), 1)
        self.assertEqual(len(self.cli("impact", "a.py", "--depth", "1")), 3)
        rows = self.cli("impact", "a.py")
        self.assertEqual([x["distance"] for x in rows], [0, 1, 1, 2, 3])
        self.assertEqual(rows[3]["via"], "b.py")
        self.assertEqual(self.cli("impact", "a.py", "--offset", "2", "--limit", "2"), rows[2:4])
        self.assertEqual(self.cli("impact", "missing"), [])
