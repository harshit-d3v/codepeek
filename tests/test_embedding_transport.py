"""Exercise the CLI against an isolated Ollama protocol fixture."""

import json
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from test_cli import CLI


class Handler(BaseHTTPRequestHandler):
    def reply(self, data):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        if self.path != "/api/tags":
            return self.send_error(404)
        self.reply({"models": [self.server.model]})

    def do_POST(self):
        if self.path != "/api/embed":
            return self.send_error(404)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.inputs.append(body)
        vector = [1, 0] if any(x in body["input"] for x in ("login", "credentials")) else [0, 1]
        self.reply({"embeddings": [self.server.override or vector]})

    def log_message(self, *args):
        pass


class Transport(unittest.TestCase):
    def setUp(self):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        except PermissionError:
            self.skipTest("loopback sockets denied")
        self.server = server
        server.model = dict(name="local:test", digest="v1")
        server.inputs = []
        server.override = None
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "auth.py"
        self.source.write_text("def login(): return True")
        (self.root / "ping.py").write_text("def ping(): return False")
        self.cli("index")
        self.assertEqual(server.inputs, [])

    def cli(self, *args, fail=False):
        proc = subprocess.run(
            [
                *CLI,
                *args,
                "--model",
                "local:test",
                "--ollama-port",
                str(self.server.server_port),
                "--json",
            ],
            cwd=self.root,
            text=True,
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode != 0, fail, proc.stderr)
        self.err = proc.stderr
        if not fail:
            return json.loads(proc.stdout)

    def test_hybrid_cache(self):
        self.assertEqual(self.cli("embed", "--dimensions", "2")["embedded"], 2)
        self.assertEqual(self.cli("embed")["embedded"], 0)
        self.assertEqual(len(self.server.inputs), 2)
        result = self.cli("semantic", "credentials")
        self.assertEqual(result[0]["name"], "login")
        self.assertGreater(result[0]["score"], result[1]["score"])
        self.source.write_text("def login(): return False")
        self.cli("index")
        self.assertEqual(self.cli("embed")["embedded"], 1)
        self.server.model["digest"] = "v2"
        self.assertEqual(self.cli("embed")["embedded"], 2)

    def test_refusal_and_fallback(self):
        self.server.model["remote_host"] = "https://example.invalid"
        self.cli("embed", fail=True)
        self.assertEqual(self.server.inputs, [])
        del self.server.model["remote_host"]
        self.cli("embed", "--dimensions", "3", fail=True)
        self.assertEqual(self.cli("embed")["embedded"], 2)
        for invalid in ([True, False], [1, 2, 3]):
            self.server.override = invalid
            self.assertEqual(self.cli("semantic", "login")[0]["name"], "login")
            self.assertIn("using lexical", self.err)
