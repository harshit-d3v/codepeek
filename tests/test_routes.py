import unittest
import subprocess

import test_cli


class Routes(unittest.TestCase):
    cli = test_cli.CLIIntegration.cli

    def setUp(self):
        test_cli.CLIIntegration.setUp(self)
        for name, source in {
            "a": "import c\nimport b",
            "b": "import a\nimport d",
            "c": "import d",
            "d": "",
            "e": "",
        }.items():
            (self.root / (name + ".py")).write_text(source)
        self.cli("index")

    def test_paths(self):
        query = ("shortest", "a.py", "--to", "d.py")
        self.assertEqual(self.cli(*query), ["a.py", "b.py", "d.py"])
        self.assertEqual(self.cli(*query, "--depth", "1"), [])
        self.assertEqual(self.cli("shortest", "d.py", "--to", "a.py"), [])
        self.assertEqual(self.cli("shortest", "e.py", "--to", "e.py"), ["e.py"])
        limited = subprocess.run(
            [*test_cli.CLI, *query, "--max-nodes", "2"], cwd=self.root, capture_output=True
        )
        self.assertNotEqual(limited.returncode, 0)
        self.assertIn(b"--max-nodes", limited.stderr)

    def test_components(self):
        self.assertEqual(self.cli("components"), [["a.py", "b.py", "c.py", "d.py"], ["e.py"]])
        self.assertEqual(
            self.cli("components", "--strong"), [["a.py", "b.py"], ["c.py"], ["d.py"], ["e.py"]]
        )
        self.assertEqual(self.cli("components", "--strong", "--offset", "2", "--limit", "1"), [["d.py"]])
