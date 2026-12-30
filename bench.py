import os
import statistics
import tempfile
import time
from pathlib import Path

from adapter import connect, index, lookup
from retrieval import retrieve


def fixture(i, mixed):
    if not mixed:
        return "py", f"def login_{i}(user):\n    return verify(user)\n"
    ext = ("py", "js", "ts", "blood")[i % 4]
    if ext == "blood":
        return ext, f"namespace sample.mod{i}\npub fn login_{i}(user: str) -> str {{ user }}\n"
    first = i % 100 < 4
    call = "user" if first else f"login_{i - 4}(user)"
    if ext == "py":
        imp = "" if first else f"from module{i - 4} import login_{i - 4}\n"
        return ext, imp + f"def login_{i}(user):\n    # verify identity\n    return {call}\n"
    imp = "" if first else f'import {{ login_{i - 4} }} from "./module{i - 4}";\n'
    arg = "user: string" if ext == "ts" else "user"
    return ext, imp + f"// verify identity\nexport function login_{i}({arg}) {{ return {call}; }}\n"


def bench(n, mixed=False):
    def measure(fn, reps=1):
        samples = []
        for _ in range(reps):
            start = time.perf_counter_ns()
            fn()
            samples.append((time.perf_counter_ns() - start) / 1e6)
        return round(statistics.median(samples), 3)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for i in range(n):
            folder = root / str(i // 500)
            if i % 500 == 0:
                folder.mkdir()
            ext, source = fixture(i, mixed)
            (folder / f"module{i}.{ext}").write_text(source)
        db = connect(root, True)

        def scan():
            return index(db, root, quiet=True)

        start = time.perf_counter()
        cpu = time.process_time()
        initial = measure(scan)
        symbols = db.execute("select count(*) from symbols").fetchone()[0]
        if symbols < n or db.execute("select count(*) from diagnostics").fetchone()[0]:
            raise RuntimeError("benchmark fixture failed to parse")
        (root / "0/module0.py").write_text("def login_0(user): return user.strip()")
        change = measure(scan)
        metrics = {
            "files": n,
            "index_ms": initial,
            "change_ms": change,
            "files_s": round(n * 1000 / initial),
            "symbols": symbols,
            "symbols_s": round(symbols * 1000 / initial),
            "languages": dict(db.execute("select lang,count(*) from files group by lang")),
            "imports": db.execute("select count(*) from dependencies").fetchone()[0],
            "database_bytes": db.execute("pragma page_count").fetchone()[0]
            * db.execute("pragma page_size").fetchone()[0],
        }
        for mode, q in [("definition", "login_42"), ("text", "verify"), ("search", "lgn42")]:
            fn = lambda: lookup(db, mode, q, 10)
            if not fn():
                raise RuntimeError("empty benchmark result for " + mode)
            metrics[mode + "_ms"] = measure(fn, 5)
        metrics["context_ms"] = measure(
            lambda: retrieve(db, root, "authentication flow", 2000, "balanced", 10), 3
        )
        metrics["cpu_percent"] = round(
            (time.process_time() - cpu) / (time.perf_counter() - start) * 100, 1
        )
        if os.name != "nt":
            import resource

            metrics["peak_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        db.close()
        return metrics
