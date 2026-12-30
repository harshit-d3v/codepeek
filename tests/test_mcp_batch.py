"""MCP gateway checks on both protocol versions and the SQLite snapshot boundary."""

import json
import sqlite3
import subprocess
import unittest
from unittest.mock import patch

import test_end_to_end
from test_vectors import adapter

from mcp_batch import BATCH, OPERATIONS, batch
from mcp_tools import TOOLS, load


class Gateway(unittest.TestCase):
    setUp = test_end_to_end.Release.setUp
    cli = test_end_to_end.Release.cli
    server = test_end_to_end.Release.server
    rpc = test_end_to_end.Release.rpc
    tool = test_end_to_end.Release.tool

    def test_compact_and_full(self):
        self.server("--dynamic")
        listing = self.rpc("tools/list")["result"]["tools"]
        self.assertEqual(listing, [BATCH])
        self.assertEqual(set(OPERATIONS.values()), set(TOOLS))
        self.assertTrue(BATCH["annotations"]["readOnlyHint"])
        calls = [
            {"op": "definition", "query": "login"},
            {"op": "definition", "query": "unknown"},
            {"op": "callers", "query": "login", "limit": 1, "offset": 1},
            {"op": "dependencies", "query": "src/auth.py"},
            {"op": "context", "query": "login", "tokens": 140},
            {"op": "definition", "query": "login"},
        ]
        results = self.tool("batch", calls=calls)
        original = self.tool("batch", calls=calls, full=True)
        self.assertEqual(results[5], {"same_as": 0})
        self.assertEqual(original[5], original[0])
        self.assertEqual(results[1], [])
        self.assertEqual(results[0][0]["end"], 5)
        self.assertNotIn("symbol_id", results[0][0])
        self.assertIn("symbol_id", original[0][0])
        self.assertLess(len(json.dumps(results[0])), len(json.dumps(original[0])) // 2)
        self.assertEqual(results[2][0]["owner"], "test_login")
        self.assertEqual(results[2][0]["status"], "potential")
        self.assertEqual(results[3], [{"path": "src/identity.py"}])
        self.assertLessEqual(results[4]["estimated_tokens"], 140)
        self.assertEqual(self.rpc("tools/list")["result"]["tools"], listing)
        self.assertIn(
            "error",
            self.rpc("tools/call", name="find_definition", arguments={"query": "login"}),
        )

    def test_complete_catalog(self):
        self.server("--dynamic")
        queries = {
            "text": "authentication",
            "search": "login",
            "definition": "login",
            "body": "login",
            "locate": "login",
            "references": "login",
            "callers": "login",
            "callees": "login",
            "dependencies": "src/auth.py",
            "dependents": "src/auth.py",
            "symbols": "src/auth.py",
            "outline": "src/auth.py",
            "impact": "login",
            "tests": "login",
            "context": "login",
        }
        for op in OPERATIONS:
            with self.subTest(op=op):
                args = {"query": queries[op]} if op in queries else {}
                schema, rows = self.tool(
                    "batch", calls=[{"op": "help", "query": op}, dict(op=op, **args)]
                )
                self.assertEqual(schema, load(OPERATIONS[op])[0]["inputSchema"])
                if op not in ("cycles", "unused"):
                    self.assertTrue(rows)

    def test_invalid_batches_and_stale_context(self):
        self.server("--dynamic")
        for calls in (
            None,
            {},
            [],
            [None],
            [{"op": "status"}] * 13,
            [{"op": "help", "query": "invalid"}],
            [{"op": "definition"}],
            [{"op": "search", "query": "login", "limit": True}],
            [{"op": "tests", "query": "login", "tokens": 9000}] * 2,
            [{"op": "status"}, {"op": "context", "query": "../outside"}],
            [{"op": "symbols", "query": "/etc/passwd"}],
            [{"op": "symbols", "query": r"..\outside"}],
            [{"op": "tests", "query": "login", "offset": 1}],
            [{"op": "shell", "query": "pwd"}],
            [{"op": "status", "repo": "/"}],
            [{"op": ["status"]}],
        ):
            self.assertEqual(
                self.rpc("tools/call", name="batch", arguments={"calls": calls})["error"]["code"],
                -32602,
            )
        (self.repo / "src/auth.py").write_text("def changed(): pass")
        calls = [{"op": "status"}, {"op": "context", "query": "login"}]
        self.assertIn("error", self.rpc("tools/call", name="batch", arguments={"calls": calls}))
        self.cli("index")
        self.assertEqual(self.tool("batch", calls=[{"op": "definition", "query": "login"}]), [[]])

    def test_legacy_transport(self):
        messages = [
            ("initialize", {"protocolVersion": "2025-11-25"}),
            ("tools/list", {}),
            (
                "tools/call",
                {
                    "name": "batch",
                    "arguments": {"calls": [{"op": "definition", "query": "login"}]},
                },
            ),
        ]
        wire = "".join(
            json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": p}) + "\n"
            for i, (method, p) in enumerate(messages)
        )
        response = subprocess.check_output(
            [*test_end_to_end.CLI, "mcp", "--dynamic"],
            cwd=self.repo,
            input=wire,
            text=True,
        )
        init, listing, call = [json.loads(line)["result"] for line in response.splitlines()]
        self.assertEqual(init["protocolVersion"], "2025-11-25")
        self.assertEqual(listing["tools"], [BATCH])
        self.assertEqual(call["structuredContent"]["results"][0][0]["line"], 3)

    def test_lazy_validation_and_snapshot(self):
        load.cache_clear()
        self.addCleanup(load.cache_clear)
        db = adapter.connect(self.repo, False)
        self.addCleanup(db.close)
        request = {"op": "definition", "query": "login"}
        with patch("adapter.lookup", wraps=adapter.lookup) as lookup:
            with self.assertRaises(ValueError):
                batch(db, self.repo, {"calls": [request, {"op": "bad"}]}, lambda: False)
            lookup.assert_not_called()
            self.assertEqual(load.cache_info().currsize, 1)
        load.cache_clear()
        with self.assertRaises(RuntimeError):
            batch(db, self.repo, {"calls": [request]}, lambda: True)
        self.assertFalse(db.in_transaction)
        with self.assertRaises(sqlite3.OperationalError):
            db.execute("delete from files")
        db.rollback()

        def during():
            nonlocal calls
            calls += 1
            if calls == 2:
                (self.repo / "src/auth.py").write_text("def changed(): pass")
                self.cli("index")
            return False

        calls = 0
        rows = batch(db, self.repo, {"calls": [request, request]}, during)
        self.assertTrue(rows[0])
        self.assertEqual(rows[1], {"same_as": 0})
        self.assertEqual(batch(db, self.repo, {"calls": [request]}, lambda: False), [[]])

    def test_ranges_and_implementations(self):
        other = self.repo / "other.py"
        text = (
            "class User:\n"
            "    def login(self):\n"
            '        r"""Long docstring\n'
            "        with examples\n"
            '        """\n'
            "        return 'λ'\n"
        )
        other.write_text(text, encoding="utf-8")
        self.cli("index")
        self.server("--dynamic")
        calls = [
            {"op": "locate", "query": "login"},
            {"op": "locate", "query": "missing"},
            {"op": "body", "query": "User.login"},
            {"op": "body", "query": "login", "limit": 1, "offset": 1},
        ]
        ranges, missing, first, second = self.tool("batch", calls=calls)
        self.assertEqual(ranges, [["other.py", 2, 6], ["src/auth.py", 3, 5]])
        self.assertEqual(missing, [])
        self.assertEqual(first[0][:3], ranges[0])
        self.assertIn("# docstring omitted through line 5", first[0][3])
        self.assertIn("return 'λ'", first[0][3])
        self.assertNotIn("examples", first[0][3])
        self.assertEqual(second[0][:3], ranges[1])
        self.assertIn("Delegate authentication", second[0][3])
        full = self.tool("batch", calls=calls, full=True)
        self.assertIn("symbol_id", full[0][0])
        self.assertEqual(full[2][0]["source"], text.split("\n", 1)[1].rstrip())
        other.write_text("def changed(): pass")
        self.assertIn("error", self.rpc("tools/call", name="batch", arguments={"calls": calls}))

    def test_identical_results_are_sent_once(self):
        self.server("--dynamic")
        calls = [
            {"op": "locate", "query": "missing"},
            {"op": "locate", "query": "unknown"},
            {"op": "references", "query": "login"},
            {"op": "callers", "query": "login"},
            {"op": "callers", "query": "login", "limit": 1},
            {"op": "callers", "query": "login"},
        ]
        results = self.tool("batch", calls=calls)
        # An empty result is shorter than a marker. Markers never point to markers.
        self.assertEqual(results[:2], [[], []])
        self.assertEqual(results[3], {"same_as": 2})
        self.assertEqual(results[4], results[2][:1])
        self.assertEqual(results[5], {"same_as": 2})
        full = self.tool("batch", calls=calls, full=True)
        self.assertEqual(full[3], full[2])

    def test_docstring_safety(self):
        from mcp_source import without_docstring

        for body in (
            'f"""one\n{f()}\nthree"""',
            'b"""one\ntwo\nthree"""',
            'x = """one\ntwo\nthree"""',
            '"""one\ntwo\nthree"""; execute()',
            '"""one\ntwo\nthree"""  # comment',
            '"""unfinished',
        ):
            src = "def run():\n    " + body + "\n    return True"
            self.assertEqual(without_docstring(src, 1), src)
        src = 'class Doc:\n    """only\nthis\ndocstring"""'
        self.assertEqual(without_docstring(src, 1), src)

    def test_bounded_body(self):
        (self.repo / "large.py").write_text("def heavy(): return '" + "λ" * 17000 + "'", encoding="utf-8")
        self.cli("index")
        self.server("--dynamic")
        call = {"op": "body", "query": "heavy"}
        self.assertIn(
            "error",
            self.rpc("tools/call", name="batch", arguments={"calls": [call, call]}),
        )
        self.assertEqual(len(self.tool("batch", calls=[call])[0]), 1)
