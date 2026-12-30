"""OpenCode replay for the pinned SymPy worktrees. Only run with disposable trusted copies."""

import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from time import perf_counter

from compare import QUERIES as qs

here = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("replay", here.parent / "opencode/replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)
prompt = "Fix SymPy issues #31976, #31973 and #31860. strlines must wrap strings containing backslashes into valid Python literals. permutation_matrix must reject length mismatches and duplicate symbols with ValueError. Poly.eval must honor auto=False for dict, tuple and list inputs. Inspect these functions and their matching tests first. Make minimal implementation edits."
revision = "0e98924aa6e5aee612cbe94dcce0f2af10583a86"
edits = json.loads((here / "edits.json").read_text())


def changes(path):
    start, end, after = edits[path]
    before = (lab / "plain" / path).read_text().splitlines()
    return "\n".join(before[start - 1 : end]), "\n".join(after)


# Give ordinary grep the ideal read lengths for free, including methods.
def plan(mode, ignore, step, req):
    root = lab / mode
    replies = [m["content"] for m in req["messages"] if m["role"] == "tool"]
    if step == 0:
        names = [
            t["function"]["name"]
            for t in req["tools"]
            if t["function"]["name"].startswith("codepeek")
        ]
        if mode == "plain":
            assert not names
            pattern = r"^\s*def (" + "|".join(q.split(".")[-1] for q in qs) + r")\("
            return [
                (
                    "grep",
                    {
                        "pattern": pattern,
                        "include": "{misc,lineariz*,polytools,test_misc,test_lineariz*,test_polytools}.py",
                    },
                )
            ]
        assert names == ["codepeek_batch"], names
        return [
            (
                "codepeek_batch",
                {
                    "calls": [
                        {"op": "body" if mode == "next" else "definition", "query": q} for q in qs
                    ]
                },
            )
        ]
    if step == 1 and mode != "next":
        if mode == "plain":
            found = re.findall(r"/(sympy/[^:\n]+\.py):\s+Line (\d+):", replies[0])
            rows = {
                path: [int(line), int(line) + (targets[path][1] - targets[path][0])]
                for path, line in found
            }
        else:
            rows = {
                x["path"]: [x["line"], x["end"]]
                for group in json.loads(replies[0])["results"]
                for x in group
            }
        assert rows == targets, (rows, replies[0][:550])
        return [
            ("read", {"filePath": str(root / path), "offset": start, "limit": end - start + 1})
            for path, (start, end) in sorted(rows.items())
        ]
    if step == (1 if mode == "next" else 2):
        content = (
            {x[0]: x[3] for group in json.loads(replies[0])["results"] for x in group}
            if mode == "next"
            else None
        )
        if content:
            assert sorted(content) == sorted(targets)
        edits = []
        for path, (a, b) in fix.items():
            if mode == "next":
                assert a in content[path]
            else:
                assert any(
                    path in reply and all(line.strip() in reply for line in a.splitlines())
                    for reply in replies[1:]
                )
            edits.append(("edit", {"filePath": str(root / path), "oldString": a, "newString": b}))
        return edits
    return []


replay.plan = plan


def run(server, folder, mode):
    root = lab / mode
    folder.mkdir(parents=True)
    originals = {p: (root / p).read_bytes() for p in edits}
    for p, v in originals.items():
        assert v == subprocess.check_output(["git", "show", revision + ":" + p], cwd=root)
        assert v.count(fix[p][0].encode()) == 1
    expected = {p: v.replace(fix[p][0].encode(), fix[p][1].encode()) for p, v in originals.items()}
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
    if mode != "plain":
        cli = os.environ["BASE_CODEPEEK" if mode == "previous" else "CODEPEEK"]
        cfg["mcp"] = {
            "servers": {
                "codepeek": {
                    "type": "local",
                    "command": [cli, "mcp", "--dynamic", "--repo", str(root)],
                }
            }
        }
    config = root / "opencode.json"
    with config.open("x") as f:
        json.dump(cfg, f)
    env = {
        "HOME": str(folder.parent / "home"),
        "PATH": os.environ["PATH"],
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
        "OPENCODE_DISABLE_DEFAULT_PLUGINS": "1",
        "OPENCODE_DISABLE_MODELS_FETCH": "1",
        "NO_COLOR": "1",
    }
    try:
        start = perf_counter()
        with (folder / "events").open("w") as out:
            subprocess.run(
                [
                    os.environ["OPENCODE"],
                    "run",
                    "--pure",
                    "--format",
                    "json",
                    "-m",
                    "localbench/replay",
                    prompt,
                ],
                cwd=root,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                timeout=40,
                check=True,
            )
        elapsed = perf_counter() - start
        steps = server.step
        assert steps == (3 if mode == "next" else 4), steps
        for p in edits:
            assert (root / p).read_bytes() == expected[p], p
        test_start = perf_counter()
        report = subprocess.check_output(
            [sys.executable, "-B", "-"], input=(here / "checks.py").read_bytes(), cwd=root
        )
        tests = perf_counter() - test_start
        (folder / "post").write_bytes(report)
        assert report.count(b" PASS ") == 5
        result = {"mode": mode, "seconds": elapsed, "steps": steps, "tests": tests}
        (folder / "metrics.json").write_text(json.dumps(result))
        print(result, flush=True)
    finally:
        for p, data in originals.items():
            f = root / p
            if f.read_bytes() != data:
                assert f.read_bytes() == expected[p]
                f.write_bytes(data)
        config.unlink()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    lab, dest = (Path(p).resolve() for p in sys.argv[1:3])
    modes = ("plain", "previous", "next")
    for mode in modes:
        root = lab / mode
        assert (
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
            == revision
        )
        assert not subprocess.check_output(["git", "status", "--porcelain"], cwd=root)
    fix = {path: changes(path) for path in edits}
    targets = {
        x[0]: x[1:]
        for rows in json.loads((lab / "metrics/locate.lookup").read_text())["results"]
        for x in rows
    }
    dest.mkdir(mode=0o700)
    (dest / "home").mkdir()
    with ThreadingHTTPServer(("127.0.0.1", 0), replay.Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for i in range(int(sys.argv[3]) if len(sys.argv) > 3 else 3):
                for j, mode in enumerate(modes[i % 3 :] + modes[: i % 3]):
                    run(server, dest / f"{mode}-{3 * i + j:02}", mode)
        finally:
            server.shutdown()
