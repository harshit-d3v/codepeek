import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

LAUNCHER = Path(__file__).resolve().parents[1] / "codepeek"
WINDOWS = os.name == "nt"
# Windows has no shebang lines, so clients name the interpreter there.
CLI = [sys.executable, "-I", LAUNCHER] if WINDOWS else [LAUNCHER]


def link_directory(link, target):
    """Junctions need no privilege on Windows, and os.walk follows them."""
    if WINDOWS:
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target)


def unlink_directory(link):
    os.rmdir(link) if WINDOWS else os.unlink(link)


class CLIIntegration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def cli(self, *args):
        return json.loads(subprocess.check_output([*CLI, *args, "--json"], cwd=self.root))

    def test_vertical(self):
        r = self.root
        self.cli("init")
        (r / "hé llo.py").write_text("def login(): pass\ndef run(): login()")
        (r / "other.blood").write_text("pub fn login() {}")
        (r / ".gitignore").write_text("hide*")
        (r / ".codepeekignore").write_text("custom.py")
        for f in ["hide.py", "custom.py", ".env.py", "credentials.json"]:
            (r / f).write_text("def login(): pass")
        (r / "binary.py").write_bytes(b"a\0")
        link_directory(r / "loop", r)
        self.cli("index", ".")
        self.assertEqual(len(self.cli("search", "login")), 2)
        self.assertEqual(self.cli("definition", "login")[0]["col"], 5)
        self.assertEqual(self.cli("callers", "login")[0]["owner"], "run")
        self.assertEqual(self.cli("stats")["files"], 4)

    def test_incremental(self):
        f = self.root / "a.py"
        f.write_text("def login(): pass # authentication")
        self.assertEqual(self.cli("index")["indexed"], 1)
        self.assertEqual(self.cli("index")["unchanged"], 1)
        self.assertEqual(self.cli("text", "authentication")[0]["path"], "a.py")
        self.assertEqual(len(self.cli("search", "logni lang:python kind:function")), 1)
        f.write_text("def logout(): pass")
        self.assertEqual(self.cli("index")["modified"], 1)
        self.assertFalse(self.cli("text", "authentication"))
        f = f.rename(self.root / "b.py")
        self.assertEqual(self.cli("index")["deleted"], 1)
        self.assertEqual(self.cli("index", "--rebuild")["indexed"], 1)
        f.unlink()
        self.cli("index")
        self.assertFalse(self.cli("symbols"))

    def check_limit(self, name, source):
        (self.root / name).write_text(source)
        (self.root / "ok.py").write_text("def login(): pass")
        run = subprocess.run(
            [*CLI, "index", "--quiet"], cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(name, run.stderr)
        self.assertNotIn("ok.py", run.stderr)
        self.assertEqual(self.cli("definition", "login")[0]["path"], "ok.py")
        self.assertEqual([r["path"] for r in self.cli("text", "needle")], [name])
        self.assertEqual(self.cli("stats")["parse_coverage"]["files_with_diagnostics"], 1)
        self.assertEqual(self.cli("index")["unchanged"], 2)

    def test_event_limit(self):
        self.check_limit("bundle.js", "// needle\n" + "a;\n" * 100001)

    def test_output_limit(self):
        # Every row repeats its owner, so long nested names exceed the output limit of the engine.
        outer, inner = "A" * 500, "B" * 500
        self.check_limit("deep.py", f"# needle\nclass {outer}:\n class {inner}:\n" + "  a\n" * 40000)

    def test_grammars(self):
        import sqlite3

        r = self.root
        (r / "auth.py").write_text("class User:\n    def login(self): pass")
        (r / "use.py").write_text("from auth import User as U\ndef start(): return U()")
        (r / "bad.py").write_text("def broken(:")
        (r / "api.ts").write_text("export interface API {}\nexport const user = () => 42")
        (r / "web.js").write_text("function render(){return user()}")
        self.cli("index")
        self.assertEqual(self.cli("definition", "User.login")[0]["kind"], "method")
        self.assertEqual(self.cli("definition", "API")[0]["kind"], "interface")
        self.assertEqual(self.cli("definition", "user")[0]["kind"], "function")
        self.assertEqual(self.cli("callers", "user")[0]["owner"], "render")
        with closing(sqlite3.connect(r / ".codepeek/index.db")) as db:
            self.assertEqual(db.execute("select target from dependencies").fetchone()[0], "auth.py")
            self.assertEqual(
                db.execute("select original from symbol_references where name='U'").fetchone()[0], "User"
            )
            self.assertTrue(db.execute("select * from diagnostics").fetchone())

    def test_graph(self):
        r = self.root
        (r / "a.py").write_text("from b import login as auth\ndef run(): auth()")
        (r / "b.py").write_text("import a\ndef login(): pass")
        (r / "c.py").write_text("import a")
        self.cli("index")
        self.assertEqual(self.cli("cycles"), [["a.py", "b.py"]])
        self.assertEqual(self.cli("impact", "login")[-1]["distance"], 2)
        self.assertEqual(self.cli("callers", "login")[0]["candidates"], "b.py:2")
        self.assertEqual(self.cli("callees", "run")[0]["original"], "login")
        self.assertEqual(len(self.cli("dependents", "a.py")), 2)

    def test_context_mcp(self):
        f = self.root / "auth.py"
        f.write_text("def login(): return True")
        self.cli("index")
        ctx = self.cli("context", "How does authentication work?", "--tokens", "50")
        self.assertLessEqual(ctx["estimated_tokens"], 50)
        self.assertIn("login", ctx["snippets"][0]["source"])
        msgs = [
            ("initialize", {"protocolVersion": "2025-11-25"}),
            ("notifications/initialized", {}),
            ("tools/list", {}),
            ("tools/call", dict(name="find_definition", arguments={"query": "login"})),
            ("tools/call", dict(name="get_context", arguments={"query": "../secret"})),
            ("server/discover", {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}}),
        ]
        raw = "".join(
            json.dumps(dict(jsonrpc="2.0", method=m, params=p, **({} if i == 1 else {"id": i}))) + "\n"
            for i, (m, p) in enumerate(msgs)
        )
        out = subprocess.check_output([*CLI, "mcp"], cwd=self.root, input=raw, text=True)
        replies = list(map(json.loads, out.splitlines()))
        self.assertEqual(len(replies), 5)
        self.assertEqual(len(replies[1]["result"]["tools"]), 18)
        self.assertEqual(replies[2]["result"]["structuredContent"]["results"][0]["path"], "auth.py")
        self.assertEqual(replies[3]["error"]["code"], -32602)
        self.assertEqual(replies[4]["result"]["resultType"], "complete")
        f.write_text("changed")
        self.assertNotEqual(
            subprocess.run([*CLI, "context", "login"], cwd=self.root, capture_output=True).returncode, 0
        )

    def test_watch_config(self):
        import time

        r = self.root
        conf = r / "settings.toml"
        conf.write_text("[watch]\ndebounce_ms=10")
        self.assertNotEqual(
            subprocess.run([*CLI, "index", "--config", conf], cwd=r, capture_output=True).returncode, 0
        )
        conf.write_text("[watch]\ndebounce_ms=100")
        self.cli("index")
        group = subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0
        process = subprocess.Popen(
            [*CLI, "watch", "--config", conf, "--quiet"], cwd=r, creationflags=group
        )
        try:
            f = r / "new.py"
            f.write_text("def watched(): pass")
            for _ in range(15):
                time.sleep(0.1)
                if self.cli("definition", "watched"):
                    break
            self.assertTrue(self.cli("definition", "watched"))
            f.unlink()
            for _ in range(15):
                time.sleep(0.1)
                if not self.cli("definition", "watched"):
                    break
            self.assertFalse(self.cli("definition", "watched"))
        finally:
            process.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signal.SIGTERM)
            self.assertEqual(process.wait(5), 0)

    def test_other_grammars(self):
        for row in Path(__file__).with_name("languages.txt").read_text().splitlines():
            lang, ext, source = row.split("|")
            (self.root / ("sample." + ext)).write_text(source.replace("\\n", "\n"))
        self.cli("index")
        self.assertEqual(len(self.cli("definition", "login")), 11)

    def test_scripts_without_extension(self):
        r = self.root
        (r / "tool").write_text("#!/usr/bin/env -S python3 -I\ndef login(): pass\ndef run(): login()\n")
        (r / "serve.cgi").write_text("#! /opt/node/bin/node\nfunction serve() { listen() }\n")
        (r / "setup").write_text("#!/bin/sh\nlogin\n")
        (r / "legacy").write_text("#!/usr/bin/perl -w python\nlogin();\n")
        (r / "NOTES").write_text("Start with\n#!/usr/bin/env python3\ndef login(): pass\n")
        (r / "empty").write_text("#!")
        self.cli("index")
        hits = [(h["path"], h["line"], h["owner"]) for h in self.cli("callers", "login")]
        self.assertEqual(hits, [("tool", 3, "run")])
        self.assertEqual(self.cli("callers", "listen")[0]["owner"], "serve")
        languages = {"python": 1, "javascript": 1, "shell": 1, "unknown": 3}
        self.assertEqual(self.cli("stats")["languages"], languages)

    def test_index_from_before_script_detection(self):
        import sqlite3

        (self.root / "tool").write_text("#!/usr/bin/env python3\ndef login(): pass\n")
        self.cli("index")
        with closing(sqlite3.connect(self.root / ".codepeek" / "index.db")) as db, db:
            db.execute("update files set lang='unknown'")
            db.execute("delete from occurrences")
            db.execute("update repositories set parser='tree-5-blood-ranges-2/receiver-1'")
        self.cli("index")
        self.assertEqual(len(self.cli("definition", "login")), 1)

    def test_text_locations(self):
        (self.root / "docs.md").write_text("A\n  café Login now", encoding="utf-8")
        self.cli("index")
        for cmd, q in [("text", "login"), ("regex", "L.gin")]:
            hit = self.cli(cmd, q)[0]
            self.assertEqual((hit["line"], hit["col"]), (2, 9))

    def test_text_snippet_matches_location(self):
        # Prose and identifiers share FTS tokens. A distant line has more matches.
        (self.root / "jobs.py").write_text(
            '"""Run all jobs."""\n' + "x = 1\n" * 40 + "def run_all(): pass\n" + "y = 1\n" * 40
            + "run_all(run_all, run_all)\n"
        )
        (self.root / "notes.md").write_text("Please run all of them")
        (self.root / "wide.md").write_text("a " * 2000 + "RUN_ALL" + " b" * 2000)
        (self.root / "edge.md").write_text("overrun_all, run_all2, run_all.")
        self.cli("index")
        hits = {r["path"]: r for r in self.cli("text", "run_all")}
        self.assertEqual((hits["jobs.py"]["line"], hits["jobs.py"]["col"]), (42, 5))
        self.assertEqual(hits["jobs.py"]["signature"], "def [run_all](): pass")
        self.assertEqual(hits["notes.md"]["signature"], "Please [run all] of them")
        self.assertEqual(hits["edge.md"]["signature"], "overrun_all, run_all2, [run_all].")
        self.assertEqual(hits["wide.md"]["col"], 4001)
        self.assertIn("[RUN_ALL]", hits["wide.md"]["signature"])
        self.assertLess(len(hits["wide.md"]["signature"]), 600)
        # FTS5 leaves outer punctuation out of a match. Accents and spacing only match through it.
        for query, line, signature in [
            ("run_all(run", 83, "[run_all(run]_all, run_all)"),
            ("run_all():", 42, "def [run_all():] pass"),
            ("(run_all,", 83, "run_all[(run_all,] run_all)"),
            ("rún  all", 1, '\"\"\"[Run all] jobs.\"\"\"'),
        ]:
            hit = self.cli("text", query, "--file", "jobs.py")[0]
            self.assertEqual((hit["line"], hit["signature"]), (line, signature), query)

    def test_text_accent_is_part_of_the_word(self):
        (self.root / "menu.md").write_text("Two cafe\u0301s nearby\nOne cafe here", encoding="utf-8")
        self.cli("index")
        self.assertEqual(self.cli("text", "cafe")[0]["signature"], "One [cafe] here")

    def test_text_many_matches_in_one_file(self):
        # FTS5 highlight() takes about a minute here, because it is quadratic in the matches.
        (self.root / "dense.json").write_text('{"user_name": 1}\n' * 25000)
        self.cli("index")
        start = time.monotonic()
        self.assertEqual(self.cli("text", "name")[0]["signature"], '{"user_[name]": 1}')
        self.assertEqual(self.cli("text", "user name")[0]["signature"], '{"[user_name]": 1}')
        self.assertLess(time.monotonic() - start, 15)

    def test_atomic(self):
        r = self.root
        (r / "a.py").write_text("def stable(): pass")
        self.cli("index")
        (r / "a.py").write_text("def changed(): pass")
        (r / "z").mkdir()
        (r / "z/.gitignore").write_bytes(b"\x00")
        bad = subprocess.run([*CLI, "index"], cwd=r, capture_output=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertTrue(self.cli("definition", "stable"))
        self.assertFalse(self.cli("definition", "changed"))

    def test_cache_and_sensitive(self):
        with tempfile.TemporaryDirectory() as cache:
            (self.root / ".gitignore").write_text("!.env.*")
            (self.root / ".env.local").write_text("SECRET")
            self.cli("index", "--cache", cache)
            self.assertFalse(self.cli("text", "SECRET", "--cache", cache))
            self.assertFalse((self.root / ".codepeek").exists())
            self.cli("index", "--cache", cache, "--include-sensitive")
            self.assertTrue(self.cli("text", "SECRET", "--cache", cache))
            self.cli("index", "--cache", cache)
            self.assertFalse(self.cli("text", "SECRET", "--cache", cache))

    def test_links_never_leave_the_repository(self):
        with tempfile.TemporaryDirectory() as temp:
            outside = Path(temp).resolve()
            (outside / "auth.py").write_text("def secret(): pass")
            link_directory(self.root / "linked", outside)
            (self.root / "src").mkdir()
            (self.root / "src/auth.py").write_text("def secret(): pass")
            self.assertEqual(self.cli("index")["indexed"], 1)
            self.assertEqual([r["path"] for r in self.cli("definition", "secret")], ["src/auth.py"])
            # Same bytes, so only the link itself can cause the refusal.
            (self.root / "src/auth.py").unlink()
            (self.root / "src").rmdir()
            link_directory(self.root / "src", outside)
            ctx = subprocess.run([*CLI, "context", "secret"], cwd=self.root, capture_output=True)
            self.assertNotEqual(ctx.returncode, 0)
            self.assertNotIn(b"def secret", ctx.stdout)
            for name in ("linked", "src"):
                unlink_directory(self.root / name)

    def test_index_folder_cannot_be_a_link(self):
        with tempfile.TemporaryDirectory() as temp:
            link_directory(self.root / ".codepeek", Path(temp).resolve())
            result = subprocess.run([*CLI, "index"], cwd=self.root, capture_output=True, text=True)
            self.assertRegex(result.stderr, "unsafe index path|must be private")
            self.assertFalse((Path(temp) / "index.db").exists())
            unlink_directory(self.root / ".codepeek")

    def test_index_folder_must_be_private(self):
        # A folder that arrives with a clone is readable by others, or inherits its access on Windows.
        (self.root / ".codepeek").mkdir()
        os.chmod(self.root / ".codepeek", 0o755)
        result = subprocess.run([*CLI, "index"], cwd=self.root, capture_output=True, text=True)
        self.assertIn("must be private", result.stderr)

    def test_ignore_file_with_byte_order_mark(self):
        (self.root / ".gitignore").write_bytes("\ufeffsecret.py\nOther/\n".encode())
        for name in ("secret.py", "Other/a.py", "kept.py"):
            (self.root / name).parent.mkdir(exist_ok=True)
            (self.root / name).write_text("def run(): pass")
        self.cli("index")
        self.assertEqual([r["path"] for r in self.cli("definition", "run")], ["kept.py"])

    def index_within(self, seconds):
        """A hostile repository must not keep the index busy. Return the finished process."""
        return subprocess.run(
            [*CLI, "index", "--json"], cwd=self.root, capture_output=True, text=True, timeout=seconds, check=True
        )

    def test_ignore_rule_with_many_wildcards(self):
        (self.root / ".gitignore").write_text("*a" * 12 + "*b\n*.gen.py\n[[:alpha:]]x\n")
        for name in ("a" * 120 + ".py", "a" * 12 + "b", "b.gen.py"):
            (self.root / name).write_text("def run(): pass")
        result = self.index_within(30)
        self.assertEqual([r["path"] for r in self.cli("definition", "run")], ["a" * 120 + ".py"])
        self.assertIn("skipped ignore rule", result.stderr)

    def test_deeply_nested_code(self):
        (self.root / "deep.py").write_text("x = " + "f(a, " * 20000 + "a" + ")" * 20000)
        (self.root / "deep.js").write_text("x = " + "f(a.b, " * 20000 + "a" + ")" * 20000)
        self.index_within(30)
        self.assertEqual(self.cli("callers", "f", "--limit", "1")[0]["path"], "deep.js")
        self.assertEqual(len(self.cli("references", "b", "--limit", "5")), 5)

    def test_name_that_is_not_text(self):
        # Linux allows any bytes in a name. Windows allows half of a surrogate pair.
        for name in ("a.py", "\udcff.py", "\udcfe/b.py"):
            (self.root / name).parent.mkdir(exist_ok=True)
            (self.root / name).write_text("def run(): pass")
        self.index_within(30)
        self.assertEqual([r["path"] for r in self.cli("definition", "run")], ["a.py"])

    def test_linked_worktrees_are_skipped(self):
        for folder, git in (
            ("copy", "gitdir: /repo/.git/worktrees/copy"),
            ("copies/old", "gitdir: ../../.git/worktrees/old"),
            ("sub", "gitdir: ../.git/modules/sub"),
            ("worktrees/sub", "gitdir: ../../.git/modules/worktrees/sub"),
            ("notes", "see /repo/worktrees/notes"),
        ):
            (self.root / folder / "src").mkdir(parents=True)
            (self.root / folder / ".git").write_text(git + "\n")
            (self.root / folder / "src/a.py").write_text("def run(): pass")
        self.cli("index")
        paths = sorted(r["path"] for r in self.cli("definition", "run"))
        self.assertEqual(paths, ["notes/src/a.py", "sub/src/a.py", "worktrees/sub/src/a.py"])
        # A worktree is indexed like any repository when it is the one asked for.
        self.assertEqual(self.cli("index", str(self.root / "copy"))["indexed"], 1)

    @unittest.skipUnless(WINDOWS, "case-insensitive paths")
    def test_ignore_rules_match_any_case(self):
        (self.root / ".GitIgnore").write_text("Private/\n*.GEN.py\nΑΣ*\nSTRASSE/\n", encoding="utf-8")
        for name in (
            "private/a.py", "b.gen.py", ".GIT/c.py", "Build/d.py", "Kept/e.py", "ΑΣΒ.py", "strasse/f.py", "straße/g.py"
        ):
            (self.root / name).parent.mkdir(exist_ok=True)
            (self.root / name).write_text("def run(): pass")
        self.cli("index")
        self.assertEqual([r["path"] for r in self.cli("definition", "run")], ["Kept/e.py", "straße/g.py"])

    @unittest.skipUnless(WINDOWS, "listed as a regular file there")
    def test_socket_file_is_skipped(self):
        import ctypes

        socket.socket().close()  # Starts Winsock. Python has no AF_UNIX on Windows.
        winsock = ctypes.WinDLL("ws2_32")
        winsock.socket.restype = ctypes.c_size_t
        handle = ctypes.c_size_t(winsock.socket(1, socket.SOCK_STREAM, 0))
        self.addCleanup(winsock.closesocket, handle)
        address = b"\1\0" + os.fsencode(self.root / "app.sock").ljust(108, b"\0")
        self.assertEqual(winsock.bind(handle, address, len(address)), 0)
        (self.root / "a.py").write_text("def run(): pass")
        self.assertEqual(self.cli("index")["indexed"], 1)

    @unittest.skipUnless(WINDOWS, "path checks without descriptors")
    def test_walk_uses_the_listing(self):
        sys.path.insert(0, str(LAUNCHER.parent))
        self.addCleanup(sys.path.remove, str(LAUNCHER.parent))
        import windows

        (self.root / "a.py").write_text("")
        # A second look at each file would fail for one that has vanished, even if it is ignored.
        with mock.patch("windows.os.lstat", side_effect=FileNotFoundError):
            found = [files for _, _, files, _ in windows.walk(windows.real(self.root), None)]
        self.assertEqual(found, [["a.py"]])

    @unittest.skipUnless(WINDOWS, "path checks without descriptors")
    def test_open_file_checks_where_the_handle_is(self):
        sys.path.insert(0, str(LAUNCHER.parent))
        self.addCleanup(sys.path.remove, str(LAUNCHER.parent))
        import windows

        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "a.py").write_text("secret")
            link_directory(self.root / "swapped", Path(temp).resolve())
            root = windows.real(self.root)
            with self.assertRaisesRegex(OSError, "redirected"):
                windows.below(root, ["swapped"])
            # As if the folder was replaced after that check.
            with self.assertRaisesRegex(OSError, "redirected"):
                windows.open_file(os.path.join(root, "swapped"), "a.py")
            unlink_directory(self.root / "swapped")

    def test_windows_line_endings(self):
        (self.root / "a.py").write_bytes("def café():\r\n    return 'λ'\r\n".encode())
        self.cli("index")
        self.assertEqual(self.cli("definition", "café")[0]["end"], 2)
        self.assertEqual(
            self.cli("context", "café")["snippets"][0]["source"], "def café():\n    return 'λ'"
        )
        self.assertEqual(self.cli("regex", "'$")[0]["signature"], "    return 'λ'")

    @unittest.skipUnless(WINDOWS, "shell path completion")
    def test_backslash_paths(self):
        (self.root / "src").mkdir()
        (self.root / "src/a.py").write_text("from . import b")
        (self.root / "src/b.py").write_text("def run(): pass")
        self.cli("index")
        self.assertEqual(self.cli("symbols", ".\\src\\b.py")[0]["path"], "src/b.py")
        self.assertEqual(self.cli("search", "run", "--path", ".\\src")[0]["path"], "src/b.py")
        self.assertEqual(
            self.cli("shortest", "src\\a.py", "--to", "src\\b.py"), ["src/a.py", "src/b.py"]
        )

    def test_python_without_compiled_dependencies(self):
        here = LAUNCHER.parent
        library = here / ("peek.dll" if WINDOWS else "libpeek.so")
        for source in [LAUNCHER, library, *here.glob("*.py")]:
            shutil.copy(source, self.root)
        shutil.copytree(here / ".deps/pathspec", self.root / ".deps/pathspec")
        done = subprocess.run(
            [sys.executable, "-I", self.root / "codepeek", "doctor"], capture_output=True, text=True
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("use 3.12 to 3.14", done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def test_empty_and_symlink(self):
        self.assertEqual(self.cli("index")["indexed"], 0)
        r = self.root
        (r / "empty.py").touch()
        try:
            (r / "data.py").symlink_to(LAUNCHER)
        except OSError as e:
            # Creating a file symlink needs Developer Mode or an administrator.
            if getattr(e, "winerror", None) != 1314:
                raise
        (r / "large.py").write_bytes(b"a" * 5242881)
        self.assertEqual(self.cli("index")["indexed"], 1)
        self.assertFalse(self.cli("symbols"))
