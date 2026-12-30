import unittest

import test_cli


class ReceiverTests(unittest.TestCase):
    setUp = test_cli.CLIIntegration.setUp
    cli = test_cli.CLIIntegration.cli

    def test_qualified_python_calls(self):
        r = self.root
        (r / "pkg").mkdir()
        (r / "pkg/auth.py").write_text("def login(): pass")
        (r / "app.py").write_text("import pkg.auth as api\ndef login(): pass\ndef run(): api.login()")
        (r / "pkg/test_auth.py").write_text("from . import auth as service\nservice.login()")
        self.cli("index")
        calls = self.cli("callers", "login")
        self.assertEqual([c["candidates"] for c in calls], ["pkg/auth.py:1"] * 2)
        (r / "pkg/auth.py").unlink()
        self.cli("index")
        self.assertEqual([c["status"] for c in self.cli("callers", "login")], ["unresolved"] * 2)

    def test_namespace_imports(self):
        (self.root / "auth.ts").write_text("export function login() {}")
        (self.root / "app.ts").write_text("import * as auth from './auth'; auth.login();")
        self.cli("index")
        self.assertEqual(self.cli("callers", "login")[0]["candidates"], "auth.ts:1")

    def test_self_and_unknown_receivers(self):
        (self.root / "models.py").write_text(
            "class A:\n    def save(self): pass\n    def run(self): self.save()\n"
            "class B:\n    def save(self): pass\n"
            "def other(obj): obj.save()"
        )
        self.cli("index")
        first, second = self.cli("callers", "save")
        self.assertEqual(first["candidates"], "models.py:2")
        self.assertEqual(second["status"], "unresolved")

    def test_nested_shadowing(self):
        (self.root / "scope.py").write_text(
            "def save(): pass\n"
            "def outer():\n    def save(): pass\n    def run(): save()\n    save()\n"
            "class Store:\n    def save(self): pass\n    def run(self): save()\n"
            "def other(): save()\n"
        )
        self.cli("index")
        calls = self.cli("callers", "save")
        self.assertEqual([r["candidates"] for r in calls], ["scope.py:3"] * 2 + ["scope.py:1"] * 2)

    def test_peer_functions_and_overloads(self):
        (self.root / "scope.py").write_text(
            "def outer():\n    def hidden(): pass\n"
            "def other(): hidden()\n"
            "def draw(x): pass\ndef draw(x,y): pass\ndraw(1)\n"
        )
        self.cli("index")
        self.assertEqual(self.cli("callers", "hidden")[0]["status"], "unresolved")
        self.assertEqual(self.cli("callers", "draw")[0]["status"], "ambiguous")
