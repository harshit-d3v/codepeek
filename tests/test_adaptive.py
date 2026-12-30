"""Exact resolution, optional hints and shared context budgets over real MCP stdio."""

import json
import subprocess
import unittest

import test_end_to_end


class Adaptive(unittest.TestCase):
    setUp = test_end_to_end.Release.setUp
    cli = test_end_to_end.Release.cli
    server = test_end_to_end.Release.server
    rpc = test_end_to_end.Release.rpc

    def fetch(self, calls, **options):
        reply = self.rpc("tools/call", name="batch", arguments={"calls": calls, **options})
        self.assertNotIn("error", reply)
        result = reply["result"]
        self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
        return result["structuredContent"]

    def test_pasted_queries_and_qualified_names(self):
        for folder in ("a", "b"):
            (self.repo / folder).mkdir()
            (self.repo / folder / "user.py").write_text(
                "class Account:\n    def login(self): return 1"
            )
        self.cli("index")
        self.assertEqual(len(self.cli("definition", "def login(")), 3)
        self.assertEqual(len(self.cli("definition", "Account::login()")), 2)
        self.assertEqual(self.cli("definition", "a.user.Account.login")[0]["path"], "a/user.py")
        self.assertFalse(self.cli("definition", "notuser.Account.login"))
        self.assertFalse(self.cli("definition", "Missing.login"))
        self.assertTrue(self.cli("callers", "def login"))
        self.server("--dynamic")
        rows = self.fetch(
            [
                {"op": "body", "query": "def a.user.Account.login(self):"},
                {"op": "locate", "query": "async def src.auth.login()"},
            ]
        )
        self.assertEqual(rows["results"][0][0][0], "a/user.py")
        self.assertEqual(rows["results"][1], [["src/auth.py", 3, 5]])

    def test_fuzzy_is_not_a_definition(self):
        self.server("--dynamic")
        calls = [
            {"op": "body", "query": "def logni()"},
            {"op": "locate", "query": "login", "offset": 1},
            {"op": "definition", "query": "sym:unknown"},
            {"op": "definition", "query": "notarealmethodname"},
        ]
        out = self.fetch(calls)
        self.assertEqual(out["results"], [[], [], [], []])
        self.assertEqual(set(out["suggestions"]), {"0"})
        hit = out["suggestions"]["0"][0]
        self.assertEqual((hit["qualified"], hit["status"]), ("login", "suggested"))
        self.assertNotIn("source", hit)
        proc = subprocess.run(
            [*test_end_to_end.CLI, "definition", "logni"],
            cwd=self.repo,
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertIn("Suggested login", proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")
        self.assertEqual(self.cli("definition", "logni"), [])

    def test_repeats_keep_their_own_hints(self):
        self.server("--dynamic")
        out = self.fetch([{"op": "body", "query": q} for q in ("login", "login", "logni", "logni")])
        self.assertEqual(out["results"][1:], [{"same_as": 0}, [], []])
        self.assertEqual(set(out["suggestions"]), {"2", "3"})

    def test_legacy_hints(self):
        self.server()
        result = self.rpc("tools/call", name="find_definition", arguments={"query": "logni"})[
            "result"
        ]["structuredContent"]
        self.assertEqual(result["results"], [])
        self.assertEqual(result["suggestions"][0]["qualified"], "login")

    def test_ambiguous_body_and_pagination(self):
        for i in range(5):
            (self.repo / f"m{i}.py").write_text("def run(): return 0")
        self.cli("index")
        self.server("--dynamic")
        request = {"op": "body", "query": "def run", "limit": 50}
        result = self.fetch([request])
        self.assertEqual(result["results"], [[]])
        self.assertEqual(result["notes"]["0"]["reason"], "ambiguous")
        self.assertEqual(len(result["notes"]["0"]["choices"]), 5)
        rows = self.fetch([{**request, "limit": 2, "offset": 2}])["results"][0]
        self.assertEqual([r[0] for r in rows], ["m2.py", "m3.py"])

    def test_library_code_leads_test_doubles(self):
        (self.repo / "test").mkdir()
        for i in range(5):
            (self.repo / f"test/m{i}.py").write_text("def run(): return 0")
        (self.repo / "zone.py").write_text("def run(): return 1")
        self.cli("index")
        self.server("--dynamic")
        run = {"op": "body", "query": "run"}
        out = self.fetch([run, {**run, "limit": 1}, {**run, "limit": 1, "offset": 1}])
        self.assertEqual(out["notes"]["0"]["choices"][0], ["run", "zone.py", 1])
        self.assertEqual([r[0][0] for r in out["results"][1:]], ["zone.py", "test/m0.py"])

    def test_budget_rollover_validation_and_utf8(self):
        (self.repo / "data.py").write_text("def sample(): return '" + "é" * 60 + "'", encoding="utf-8")
        self.cli("index")
        self.server("--dynamic")
        big = {"op": "body", "query": "sample"}
        self.assertEqual(len(self.fetch([big], budget=25)["results"][0][0]), 3)
        result = self.fetch([{"op": "body", "query": "none_here"}, big], budget=45)
        self.assertEqual(len(result["results"][1][0]), 4)
        limited = self.fetch([big, {"op": "context", "query": "login"}], budget=60)
        self.assertEqual(limited["notes"]["0"]["reason"], "source budget")
        self.assertLessEqual(limited["results"][1]["estimated_tokens"], 60)
        for args in (
            {"budget": True},
            {"budget": 0},
            {"budget": 16001},
            {"budget": None},
            {"budget": 50, "full": True},
        ):
            self.assertIn(
                "error", self.rpc("tools/call", name="batch", arguments={"calls": [big], **args})
            )
