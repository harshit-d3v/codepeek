"""Black-box release checks. Only the executable crosses the process boundary."""

import json
import os
import queue
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from test_cli import CLI, WINDOWS

ROOT = Path(__file__).resolve().parents[1]
VERSION = "2026-07-28"
PROTOCOL = "io.modelcontextprotocol/protocolVersion"


def read_line(stream, timeout=10):
    """Bounded readline. select() does not accept pipes on Windows."""
    lines = queue.Queue()
    threading.Thread(target=lambda: lines.put(stream.readline()), daemon=True).start()
    try:
        return lines.get(timeout=timeout)
    except queue.Empty:
        return None


class Release(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve() / "sample λ"
        shutil.copytree(ROOT / "fixtures/example/src", self.repo / "src")
        self.cli("init")
        self.assertEqual(self.cli("index", ".")["indexed"], 4)

    def cli(self, *args):
        return json.loads(subprocess.check_output([*CLI, *args, "--json"], cwd=self.repo, timeout=60))

    def server(self, *options):
        p = subprocess.Popen(
            [*CLI, "mcp", *options, "--repo", self.repo],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.repo.parent,
        )

        def close():
            p.stdin.close()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                raise
            finally:
                p.stdout.close()
                err = p.stderr.read().decode()
                p.stderr.close()
            self.assertEqual(p.returncode, 0, err)

        self.addCleanup(close)
        self.p = p
        self.seq = 0

    def rpc(self, method, **params):
        self.seq += 1
        params["_meta"] = {PROTOCOL: VERSION}
        req = dict(jsonrpc="2.0", method=method, id=self.seq, params=params)
        self.p.stdin.write(json.dumps(req).encode() + b"\n")
        self.p.stdin.flush()
        line = read_line(self.p.stdout)
        self.assertTrue(line, method)
        reply = json.loads(line)
        self.assertEqual((reply["id"], reply["jsonrpc"]), (self.seq, "2.0"))
        return reply

    def tool(self, name, **args):
        reply = self.rpc("tools/call", name=name, arguments=args)
        self.assertNotIn("error", reply)
        result = reply["result"]
        self.assertEqual(result["resultType"], "complete")
        self.assertFalse(result["isError"])
        self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
        return result["structuredContent"]["results"]

    def test_all_tools(self):
        (self.repo / "a.py").write_text("import b\ndef orphan(): pass")
        (self.repo / "b.py").write_text("import a")
        self.cli("index")
        self.server()
        self.assertIn(VERSION, self.rpc("server/discover")["result"]["supportedVersions"])
        specs = self.rpc("tools/list")["result"]["tools"]
        checks = {
            "search_code": ("authentication", lambda r: r[0]["path"] == "src/auth.py"),
            "search_symbols": ("login", lambda r: r[0]["name"] == "login"),
            "find_definition": (
                "login",
                lambda r: (r[0]["path"], r[0]["line"], r[0]["col"]) == ("src/auth.py", 3, 5),
            ),
            "find_references": ("login", lambda r: len(r) == 2),
            "get_callers": (
                "login",
                lambda r: {x["owner"] for x in r} == {"handle_request", "test_login"},
            ),
            "get_callees": ("login", lambda r: any(x["name"] == "normalize" for x in r)),
            "get_dependencies": ("src/auth.py", lambda r: r[0]["path"] == "src/identity.py"),
            "get_dependents": ("src/auth.py", lambda r: len(r) == 2),
            "get_file_symbols": ("src/auth.py", lambda r: r[0]["qualified"] == "login"),
            "get_file_outline": ("src/app.py", lambda r: r[0]["name"] == "handle_request"),
            "get_repository_map": (None, lambda r: len(r) == 6),
            "get_context": ("authentication flow", lambda r: "def login" in r["snippets"][0]["source"]),
            "get_related_tests": ("login", lambda r: r["snippets"][0]["path"] == "src/test_auth.py"),
            "analyze_impact": ("normalize", lambda r: any(x["distance"] == 2 for x in r)),
            "find_circular_dependencies": (None, lambda r: r == [["a.py", "b.py"]]),
            "find_unused_symbols": (None, lambda r: any(x["name"] == "orphan" for x in r)),
            "get_repository_stats": (None, lambda r: r["files"] == 6),
            "get_index_status": (None, lambda r: r["languages"] == {"python": 6}),
        }
        self.assertEqual({s["name"] for s in specs}, set(checks))
        for spec in specs:
            name = spec["name"]
            with self.subTest(tool=name):
                self.assertTrue(spec["annotations"]["readOnlyHint"])
                q, validate = checks[name]
                rows = self.tool(name, **({"query": q} if q else {}))
                self.assertTrue(validate(rows), rows)
        if WINDOWS:
            self.assertEqual(
                self.tool("get_file_symbols", query=".\\src\\auth.py"),
                self.tool("get_file_symbols", query="src/auth.py"),
            )
        for args in (
            {"query": "../outside"},
            {"query": "login", "limit": True},
            {"query": "login", "repo": "/"},
        ):
            self.assertEqual(
                self.rpc("tools/call", name="get_context", arguments=args)["error"]["code"], -32602
            )
        self.assertEqual(self.rpc("not-a-method")["error"]["code"], -32601)
        self.assertEqual(self.tool("get_index_status")["files"], 6)

    def test_live_reader_and_restarts(self):
        self.server()
        self.assertEqual(len(self.tool("find_definition", query="login")), 1)
        path = self.repo / "src/auth.py"
        path.write_text("def signin(): pass")
        self.assertIn("error", self.rpc("tools/call", name="get_context", arguments={"query": "login"}))
        self.assertEqual(self.cli("index")["modified"], 1)
        self.assertFalse(self.tool("find_definition", query="login"))
        renamed = path.rename(self.repo / "src/new name.py")
        self.cli("index")
        self.assertEqual(self.tool("find_definition", query="signin")[0]["path"], "src/new name.py")
        renamed.unlink()
        self.assertEqual(self.cli("index")["deleted"], 1)
        self.assertFalse(self.tool("find_definition", query="signin"))
        self.assertEqual(self.cli("index", "--rebuild")["indexed"], 3)
        self.assertEqual(self.tool("get_repository_stats")["files"], 3)

    def test_interrupted_rebuild(self):
        for i in range(1200):
            (self.repo / f"new{i}.py").write_text(f"def extra{i}(): pass")
        # Windows can only end another process abruptly, with exit status 1.
        signals = [(signal.SIGTERM, 1)] if WINDOWS else [(signal.SIGINT, 130), (signal.SIGKILL, -9)]
        for sig, expected in signals:
            with (
                self.subTest(signal=sig),
                subprocess.Popen(
                    [*CLI, "index", "--rebuild"],
                    cwd=self.repo,
                    stderr=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                ) as writer,
            ):
                try:
                    # Progress on stderr follows hundreds of writes inside the transaction.
                    self.assertIn("'discovered': 500", read_line(writer.stderr, 60) or "")
                    writer.send_signal(sig)
                    self.assertEqual(writer.wait(timeout=10), expected)
                finally:
                    if writer.poll() is None:
                        writer.kill()
                self.assertEqual(self.cli("stats")["files"], 4)
                self.assertEqual(self.cli("definition", "login")[0]["line"], 3)
                self.assertEqual(self.cli("definition", "extra1"), [])
        self.assertEqual(self.cli("index", "--quiet")["indexed"], 1200)
        self.assertEqual(self.cli("definition", "extra1")[0]["path"], "new1.py")

    def test_cli_contract(self):
        self.assertEqual(self.cli("stats")["files"], 4)
        self.assertEqual(self.cli("search", "login")[0]["name"], "login")
        self.assertEqual(self.cli("definition", "login")[0]["line"], 3)
        self.assertEqual(len(self.cli("references", "login")), 2)
        self.assertEqual(len(self.cli("callers", "login")), 2)
        self.assertEqual(self.cli("dependencies", "src/auth.py")[0]["path"], "src/identity.py")
        ctx = self.cli("context", "authentication flow", "--tokens", "2000")
        self.assertLessEqual(ctx["estimated_tokens"], 2000)
        self.assertTrue(any("def login" in x["source"] for x in ctx["snippets"]))
        self.assertEqual(self.cli("index")["unchanged"], 4)
        self.assertEqual(len(self.cli("graph")), 3)
        for fmt, prefix in [("dot", "digraph"), ("mermaid", "flowchart")]:
            out = subprocess.check_output([*CLI, "graph", "--format", fmt], cwd=self.repo, text=True)
            self.assertTrue(out.startswith(prefix))
            self.assertIn("src/auth.py", out)

    @unittest.skipUnless(os.environ.get("CODEPEEK_OPENCODE"), "optional OpenCode executable")
    def test_opencode(self):
        # No configuration or plugins from the host account or the indexed repository.
        home = self.repo.parent / "client"
        home.mkdir()
        cfg = json.loads((ROOT / "opencode.json.example").read_text())
        cmd = cfg["mcp"]["servers"]["codepeek"]["command"]
        cmd[:1], cmd[-1] = map(str, CLI), str(self.repo)
        (home / "opencode.json").write_text(json.dumps(cfg))
        env = dict(
            PATH=os.environ["PATH"],
            HOME=str(home),
            OPENCODE_DISABLE_AUTOUPDATE="1",
            OPENCODE_DISABLE_MODELS_FETCH="1",
            OPENCODE_DISABLE_DEFAULT_PLUGINS="1",
            NO_COLOR="1",
        )
        out = subprocess.check_output(
            [os.environ["CODEPEEK_OPENCODE"], "mcp", "list"],
            env=env,
            cwd=home,
            text=True,
            stderr=subprocess.STDOUT,
            timeout=35,
        )
        self.assertRegex(re.sub(r"\x1b\[[0-9;]*m", "", out), r"codepeek\s+connected")
