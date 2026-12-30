"""Replay the six SymPy lookups against three identical, trusted checkouts."""

import ast
import json
import statistics
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

QUERIES = [
    "strlines",
    "permutation_matrix",
    "Poly.eval",
    "test_strlines",
    "test_permutation_matrix",
    "test_Poly_eval",
]
MODES = ["plain", "previous", "locate", "body"]


def grep(root):
    pattern = r"^\s*def (" + "|".join(q.split(".")[-1] for q in QUERIES) + r")\("
    globs = [
        prefix + base + ".py"
        for base in ("misc", "lineariz*", "polytools")
        for prefix in ("", "test_")
    ]
    return subprocess.check_output(
        ["rg", "-n", "--no-heading", pattern, *[arg for g in globs for arg in ["-g", g]], "sympy"],
        cwd=root,
        text=True,
    ).strip()


def ask(server, number, method, **params):
    request = {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
    server.stdin.write(json.dumps(request) + "\n")
    server.stdin.flush()
    response = json.loads(server.stdout.readline())
    assert "error" not in response, response
    return response["result"]


@contextmanager
def connect(cli, root, folder):
    start = time.perf_counter()
    with subprocess.Popen(
        [cli, "mcp", "--dynamic"],
        cwd=root,
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as server:
        try:
            ask(
                server,
                0,
                "initialize",
                protocolVersion="2025-11-25",
                capabilities={},
                clientInfo={"name": "replay", "version": "1"},
            )
            server.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            listing = ask(server, 1, "tools/list")
            startup = time.perf_counter() - start
            (folder / (root.name + ".schema")).write_text(
                json.dumps(listing["tools"], separators=(",", ":"))
            )
            print(root.name, "startup ms", 1000 * startup)
            yield server
        finally:
            server.stdin.close()


def fetch(server, op, trial):
    calls = [{"op": op, "query": q} for q in QUERIES]
    result = ask(server, 2 + trial, "tools/call", name="batch", arguments={"calls": calls})
    assert not result["isError"]
    return result["content"][0]["text"]


def read(mode, root, text):
    if mode == "plain":
        for match in text.splitlines():
            path, num, _ = match.split(":", 2)
            src = (root / path).read_text()
            node = next(
                n
                for n in ast.walk(ast.parse(src))
                if isinstance(n, ast.FunctionDef) and n.lineno == int(num)
            )
            yield (
                path,
                node.lineno,
                node.end_lineno,
                "\n".join(src.splitlines()[node.lineno - 1 : node.end_lineno]),
            )
        return
    groups = json.loads(text)["results"]
    assert [len(group) for group in groups] == [1, 1, 1, 1, 0, 1]
    for group in groups:
        for hit in group:
            if mode == "body":
                yield tuple(hit)
                continue
            path, start, end = (hit["path"], hit["line"], hit["end"]) if mode == "previous" else hit
            yield (
                path,
                start,
                end,
                "\n".join((root / path).read_text().splitlines()[start - 1 : end]),
            )


def code(src):
    # Compare Python statements, ignoring only an initial literal docstring.
    (function,) = ast.parse(src.lstrip()).body
    if ast.get_docstring(function) is not None:
        function.body.pop(0)
    return ast.dump(function)


def run(parent, old, new, output):
    if not __debug__:
        raise RuntimeError("Enable assertions")
    output.mkdir(exist_ok=True, mode=0o700)
    results = {m: [] for m in MODES}
    samples = {}
    with ExitStack() as stack:
        previous = stack.enter_context(connect(old, parent / "previous", output))
        current = stack.enter_context(connect(new, parent / "next", output))
        for trial in range(9):
            index = trial % len(MODES)
            for mode in MODES[index:] + MODES[:index]:
                root = parent / (mode if mode in ("plain", "previous") else "next")
                start = time.perf_counter()
                if mode == "plain":
                    text = grep(root)
                elif mode == "previous":
                    text = fetch(previous, "definition", trial)
                else:
                    text = fetch(current, mode, 2 * trial + int(mode == "body"))
                lookup = time.perf_counter()
                chunks = sorted(read(mode, root, text))
                end = time.perf_counter()
                results[mode].append([1000 * (lookup - start), 1000 * (end - start)])
                assert chunks == samples.setdefault(mode, chunks)
                if trial == 0:
                    (output / (mode + ".lookup")).write_text(text)
                    (output / (mode + ".source")).write_text(
                        "\n".join(f"{path}:{line}\n{body}" for path, line, _, body in chunks)
                    )
    assert samples["plain"] == samples["previous"] == samples["locate"]
    for old_row, new_row in zip(samples["plain"], samples["body"], strict=True):
        assert old_row[:3] == new_row[:3] and code(old_row[3]) == code(new_row[3])
    (output / "timings.json").write_text(json.dumps(results))
    for mode, rows in results.items():
        print(
            mode,
            "median lookup and total ms",
            *[round(statistics.median(x), 3) for x in zip(*rows)],
        )


if __name__ == "__main__":
    run(*(Path(p).resolve() for p in sys.argv[1:]))
