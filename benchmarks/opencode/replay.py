"""Controlled OpenCode tool benchmark. The loopback server replays a known fix plan, without inference."""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import perf_counter

PROMPT = "Fix three regressions in Click. Choice.normalize_choice must match Straße with STRASSE in case-insensitive mode. _split_opt must split --name into -- and name. make_default_short_help must stop at the first blank line even with three paragraphs. Make minimal edits."
FIXES = [
    (
        "normalize_choice",
        "types.py",
        "normed_value = normed_value.lower()",
        "normed_value = normed_value.casefold()",
    ),
    ("_split_opt", "parser.py", "return opt[:2], opt[1:]", "return opt[:2], opt[2:]"),
    (
        "make_default_short_help",
        "utils.py",
        'paragraph_end = help.rfind("\\n\\n")',
        'paragraph_end = help.find("\\n\\n")',
    ),
]
MODES = ("off", "old", "raw", "sep", "new")
CHECKS = Path(__file__).with_name("checks.py").read_bytes()


def plan(mode, root, step, request):
    replies = [m["content"] for m in request["messages"] if m["role"] == "tool"]
    if step == 0:
        available = [
            x["function"]["name"]
            for x in request["tools"]
            if x["function"]["name"].startswith("codepeek_")
        ]
        if mode == "off":
            assert not available
            pattern = "def (" + "|".join(x[0] for x in FIXES) + ")\\("
            return [("grep", {"pattern": pattern, "include": "*.py"})]
        if mode == "old":
            assert len(available) == 18
            return [("codepeek_find_definition", {"query": name}) for name, *_ in FIXES]
        assert available == ["codepeek_batch"]
        calls = [{"op": "definition", "query": name} for name, *_ in FIXES]
        if mode == "new":
            return [("codepeek_batch", {"calls": calls})]
        return [
            ("codepeek_batch", dict(calls=[item], **({"full": True} if mode == "raw" else {})))
            for item in calls
        ]
    if step == 1:
        reads = []
        if mode == "off":
            for path, line in re.findall(r"/(click/\w+\.py):\s+Line (\d+):", replies[0]):
                reads.append((path, int(line), 50))
        else:
            for reply in replies:
                data = json.loads(reply)["results"]
                for group in [data] if mode == "old" else data:
                    (row,) = group
                    reads.append((row["path"], row["line"], row["end"] - row["line"] + 1))
        assert sorted(r[0] for r in reads) == sorted("click/" + fix[1] for fix in FIXES)
        return [
            ("read", {"filePath": str(root / path), "offset": line, "limit": limit})
            for path, line, limit in sorted(reads)
        ]
    if step == 2:
        edits = []
        for _, file, broken, good in FIXES:
            path = str(root / "click" / file)
            assert any(path in reply and broken in reply for reply in replies)
            edits.append(("edit", {"filePath": path, "oldString": broken, "newString": good}))
        return edits
    return []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        actions = []
        if req.get("tools"):
            step = self.server.step
            self.server.step += 1
            (self.server.folder / f"req{step}.json").write_text(json.dumps(req))
            actions = plan(self.server.mode, self.server.folder / "project", step, req)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def send(delta, finish=None):
            packet = {
                "id": "local",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "replay",
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            }
            self.wfile.write(("data: " + json.dumps(packet) + "\n\n").encode())

        send({"role": "assistant"})
        for k, (name, args) in enumerate(actions):
            item = {
                "index": k,
                "id": f"tool_{step}_{k}",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
            send({"tool_calls": [item]})
        if not actions:
            send({"content": "Replay finished."})
        send({}, "tool_calls" if actions else "stop")
        self.wfile.write(b"data: [DONE]\n\n")


def check(folder, stage):
    start = perf_counter()
    proc = subprocess.run(
        [sys.executable, "-B", "-", "-v"],
        check=False,
        input=CHECKS,
        cwd=folder / "project",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=15,
    )
    (folder / stage).write_bytes(proc.stdout)
    assert proc.stdout.count(b" ... ok") == (6 if stage == "after" else 3), proc.stdout
    assert (proc.returncode == 0) == (stage == "after")
    return perf_counter() - start


def run(server, seed, folder, mode):
    folder.mkdir()
    root = folder / "project"
    shutil.copytree(seed, root / "click", ignore=shutil.ignore_patterns("__pycache__"))
    for _, file, broken, good in FIXES:
        p = root / "click" / file
        s = p.read_text()
        assert s.count(good) == 1
        p.write_text(s.replace(good, broken))
    check(folder, "before")
    server.step, server.folder, server.mode = 0, folder, mode
    provider = {
        "npm": "@ai-sdk/openai-compatible",
        "name": "Local benchmark",
        "options": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1", "apiKey": "unused"},
        "models": {"replay": {"name": "replay", "limit": {"context": 128000, "output": 4096}}},
    }
    cfg = {
        "provider": {"localbench": provider},
        "model": "localbench/replay",
        "small_model": "localbench/replay",
        "permission": {"edit": "allow", "bash": "deny"},
    }
    index = 0
    if mode != "off":
        cli = os.environ["BASE_CODEPEEK" if mode == "old" else "CODEPEEK"]
        start = perf_counter()
        stats = json.loads(subprocess.check_output([cli, "index", "."], cwd=root, timeout=15))
        index = perf_counter() - start
        assert stats["indexed"] == 18
        command = [cli, "mcp"] + ([] if mode == "old" else ["--dynamic"]) + ["--repo", str(root)]
        cfg["mcp"] = {"servers": {"codepeek": {"type": "local", "command": command}}}
    (root / "opencode.json").write_text(json.dumps(cfg))
    env = {
        "HOME": str(folder.parent / "home"),
        "PATH": os.environ["PATH"],
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
        "OPENCODE_DISABLE_DEFAULT_PLUGINS": "1",
        "OPENCODE_DISABLE_MODELS_FETCH": "1",
        "NO_COLOR": "1",
    }
    start = perf_counter()
    with (folder / "events").open("w") as f:
        subprocess.run(
            [
                os.environ["OPENCODE"],
                "run",
                "--pure",
                "--format",
                "json",
                "-m",
                "localbench/replay",
                PROMPT,
            ],
            stdin=subprocess.DEVNULL,
            cwd=root,
            env=env,
            stdout=f,
            stderr=subprocess.STDOUT,
            timeout=45,
            check=True,
        )
    elapsed = perf_counter() - start
    tests = check(folder, "after")
    assert server.step == 4
    expected = {"off": ["grep"], "old": ["codepeek_find_definition"] * 3, "new": ["codepeek_batch"]}
    tools = [
        part["tool"]
        for part in (
            json.loads(x)["part"]
            for x in (folder / "events").read_text().splitlines()
            if x.startswith("{")
        )
        if part.get("type") == "tool" and part["state"]["status"] == "completed"
    ]
    assert sorted(tools) == sorted(
        expected.get(mode, ["codepeek_batch"] * 3) + ["read"] * 3 + ["edit"] * 3
    )
    for path in seed.glob("*.py"):
        assert path.read_bytes() == (root / "click" / path.name).read_bytes()
    result = {"tag": folder.name, "elapsed": elapsed, "index": index, "tests": tests}
    print(result, flush=True)
    (folder / "metrics.json").write_text(json.dumps(result))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions to verify each run")
    seed, output = map(Path, sys.argv[1:])
    output = output.resolve()
    output.mkdir(mode=0o700)
    (output / "home").mkdir()
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for i in range(len(MODES)):
                for mode in MODES[i:] + MODES[:i]:
                    run(server, seed, output / f"{mode}{i + 1:02}", mode)
        finally:
            server.shutdown()
