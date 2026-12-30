import ctypes as c
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
from functools import lru_cache
from pathlib import Path, PurePosixPath
from posixpath import normpath

from pathspec import GitIgnoreSpec

WINDOWS = os.name == "nt"
if WINDOWS:
    import windows

lib = c.CDLL(str(Path(__file__).with_name("peek.dll" if WINDOWS else "libpeek.so")))
lib.cp_run.argtypes = [c.c_void_p, c.c_size_t] * 3
lib.cp_run.restype = c.c_uint64


def core(mode, data):
    op = mode.encode()
    buf = c.create_string_buffer(4096)
    while True:
        n = lib.cp_run(op, len(op), data, len(data), buf, len(buf))
        if lib.blood_last_trap_code() or n > 64000000:
            raise RuntimeError("Blood processing failed or output limit exceeded")
        if n <= len(buf):
            return buf[:n].decode()
        buf = c.create_string_buffer(n)


EXCLUDE = ".git .codepeek .blood node_modules vendor dist build target .venv __pycache__ .next coverage .cache .deps .ruff_cache".split()


def read(fd, name, cap):
    if WINDOWS:
        f = windows.open_file(fd, name)
    else:
        f = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(f, "rb") as stream:
        st = os.fstat(f)
        if not stat.S_ISREG(st.st_mode) or st.st_size > cap:
            return None
        data = stream.read(cap + 1)
        if len(data) > cap or b"\0" in data:
            return None
        return data


def entry(fd, name):
    if WINDOWS:
        return windows.entry(fd, name)
    return os.stat(name, dir_fd=fd, follow_symlinks=False)


def linked_worktree(fd):
    """Whether a folder is another checkout made by git worktree. Submodules also have a .git file."""
    # shortcut: a submodule at a/worktrees/b looks the same and is skipped too. If that happens, look
    # for the commondir file, which only a worktree's Git folder has.
    data = read(fd, ".git", 4096) if stat.S_ISREG(entry(fd, ".git").st_mode) else None
    parts = (data or b"").strip().replace(b"\\", b"/").split(b"/")
    return parts[0].startswith(b"gitdir:") and parts[-2:-1] == [b"worktrees"] and parts[-3] != b"modules"


@lru_cache(maxsize=256)
def ignore_rules(text):
    """Match with RE2, because one hostile rule such as *a*a*a*b keeps Python's re busy forever.

    The first result tells whether any rule matches. That settles most paths in one pass.
    """
    import re2

    options = re2.Options()
    options.log_errors = False
    options.max_mem = 64 << 20
    patterns = []
    for line in text.splitlines():
        try:
            for pattern in GitIgnoreSpec.from_lines([line]).patterns:
                if pattern.include is not None:
                    pattern.regex = re2.compile(pattern.regex.pattern, options=options)
                patterns.append(pattern)
        except (ValueError, re.error, re2.error):
            print(f"codepeek: skipped ignore rule {line[:200]!r}", file=sys.stderr)
    rules = "|".join(p.regex.pattern for p in patterns if p.include is not None)
    try:
        some = re2.compile(rules.replace("(?P<ps_d>/)", "/"), options=options)
    except re2.error as e:
        raise ValueError("ignore file has too many rules") from e
    return some, GitIgnoreSpec(patterns)


def is_text(name):
    """Linux allows any bytes in a name and Windows half a surrogate pair. SQLite takes neither."""
    try:
        name.encode()
    except UnicodeEncodeError:
        return False
    return True


def scan(root, cap=5242880, include_sensitive=False, subscribe=None):
    def sensitive(name):
        key = name.casefold()
        return not include_sensitive and (
            key in (".env", "credentials.json")
            or key.startswith(".env.")
            or key.endswith((".pem", ".key"))
        )

    # Git for Windows ignores case in paths and rules. casefold() would also merge ß with ss, and
    # lower() alone picks the Greek sigma by its neighbors.
    fold = (lambda s: s.lower().replace("ς", "σ")) if WINDOWS else str
    rules = [("", *ignore_rules("\n".join(EXCLUDE)))]

    def error(e):
        raise e

    if WINDOWS:
        root, walk = windows.real(root), windows.walk
    else:
        walk = os.fwalk
    for base, dirs, files, fd in walk(root, onerror=error):
        rel = Path(base).relative_to(root).as_posix()
        if rel != "." and ".git" in files and linked_worktree(fd):
            dirs.clear()
            continue
        if subscribe is not None:
            subscribe(fd)
        dirs[:], files = filter(is_text, dirs), list(filter(is_text, files))
        prefix = "" if rel == "." else rel + "/"
        rules[:] = [r for r in rules if fold(prefix).startswith(r[0])]
        ignores = [n for want in (".gitignore", ".codepeekignore") for n in files if fold(n) == want]
        for name in ignores:
            if stat.S_ISREG(entry(fd, name).st_mode):
                data = read(fd, name, 1048576)
                if data is None:
                    raise ValueError("invalid ignore file")
                # Like Git, skip a byte order mark so it does not hide the first rule.
                rules.append((fold(prefix), *ignore_rules(fold(data.decode("utf-8-sig")))))

        def ignored(path):
            path = fold(path)
            for k, some, spec in reversed(rules):
                if some.match(path[len(k) :]):
                    flag = spec.check_file(path[len(k) :]).include
                    if flag is not None:
                        return flag
            return False

        dirs[:] = sorted(
            d
            for d in dirs
            if fold(d) not in (".git", ".codepeek") and not sensitive(d) and not ignored(prefix + d + "/")
        )
        for name in sorted(files):
            path = prefix + name
            if sensitive(name) or ignored(path):
                continue
            st = entry(fd, name)
            if stat.S_ISREG(st.st_mode) and st.st_size <= cap:
                yield path, st, fd, name


def symbol_id(root, path, qualified, kind, ordinal):
    parts = (str(root), path, qualified, kind, ordinal)
    payload = json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()
    return "sym:" + hashlib.sha256(payload).hexdigest()


def symbol_ids(root, path, rows):
    counts = {}
    for row in rows:
        key = (row["qualified"], row["kind"])
        if row["kind"] in ("call", "ref", "binding", "import", "error"):
            yield None
            continue
        counts[key] = counts.get(key, 0) + 1
        yield symbol_id(root, path, *key, counts[key])


def connect(root, write, cache=None):
    if not root.is_dir():
        raise ValueError("expected a repository directory")
    folder = root / ".codepeek"
    if cache:
        base = Path(cache).resolve()
        if base.is_relative_to(root):
            raise ValueError("use a cache outside the repository")
        if write:
            base.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder = base / hashlib.sha256(os.fsencode(root)).hexdigest()
    file = folder / "index.db"
    if folder.is_symlink() or file.is_symlink():
        raise ValueError("unsafe index path")
    if write:
        folder.mkdir(mode=0o700, exist_ok=True)
    if folder.exists():
        if WINDOWS:
            private = windows.private(folder)
        else:
            st = folder.stat()
            private = st.st_uid == os.getuid() and not st.st_mode & 0o077
        if not private:
            raise ValueError("index directory must be private (0700), or use --cache")
    for suffix in ("", "-wal", "-shm", "-journal"):
        entry = folder / ("index.db" + suffix)
        if entry.is_symlink() or (
            entry.exists() and (entry.stat().st_nlink != 1 or not entry.is_file())
        ):
            raise ValueError("unsafe SQLite file")
    if write:
        try:
            with (folder / ".gitignore").open("x") as f:
                f.write("*\n")
        except FileExistsError:
            pass
    if not write and not file.is_file():
        raise ValueError("run codepeek index first")
    db = sqlite3.connect(file.as_uri() + ("?mode=rwc" if write else "?mode=ro"), uri=True)
    db.row_factory = sqlite3.Row
    db.execute("pragma foreign_keys=on")
    db.execute("pragma trusted_schema=off")
    version = db.execute("pragma user_version").fetchone()[0]
    if version not in range(6):
        raise ValueError("unsupported index version")
    if version >= 1:
        record = db.execute("select root from repositories").fetchone()
        if record and record[0] != str(root):
            raise ValueError("index belongs to a different root")
    if write:
        db.create_function("stable_symbol", 4, lambda *args: symbol_id(root, *args), deterministic=True)
        if version == 0:
            db.executescript(core("migration", b"0"))
        for v in range(version + 1, 6):
            db.executescript(core("migration", str(v).encode()))
        if 0 < version < 5:
            # Reclaim pages left behind by the old indexes after the atomic upgrade.
            db.execute("vacuum")
    if db.execute("pragma user_version").fetchone()[0] != 5:
        raise ValueError("run codepeek index to upgrade this index")
    db.create_function("rank_name", 2, rank, deterministic=True)
    db.create_function("module_match", 3, module_match, deterministic=True)
    db.create_function("test_path", 1, lambda p: bool(TEST_PATH.search(p)), deterministic=True)
    return db


import time

lib.cp_rank.argtypes = [c.c_void_p, c.c_size_t] * 2
lib.cp_rank.restype = c.c_uint64


@lru_cache(maxsize=2048)
def rank(name, q):
    a, b = name.casefold().encode(), q.casefold().encode()
    return lib.cp_rank(a, len(a), b, len(b))


PARSER = "tree-5-blood-ranges-2-scripts-1"
INTERPRETERS = dict(python="py", pypy="py", node="js", ruby="rb", php="php")
INTERPRETERS |= dict.fromkeys(("sh", "bash", "dash", "ksh", "zsh"), "sh")


def script_extension(line):
    """Usual extension for the interpreter that a script names on its first line."""
    words = line[2:].split() if line.startswith("#!") else []
    if words and words[0].endswith("/env"):
        words = [w for w in words[1:] if w[0] != "-" and "=" not in w]
    return INTERPRETERS.get(words[0].rpartition("/")[2].rstrip(".0123456789"), "") if words else ""


def targets(path, module, lang):
    # Indexed paths use forward slashes on every platform.
    parent = PurePosixPath(path).parent
    if lang == "python":
        dots = len(module) - len(module.lstrip("."))
        rel = module.lstrip(".").replace(".", "/")
        bases = [parent.joinpath(*([".."] * max(0, dots - 1)), rel)]
        if not dots:
            bases.append(PurePosixPath(rel))
        for base in bases:
            yield normpath(str(base) + ".py")
            yield normpath(base / "__init__.py")
    elif module.startswith("."):
        base = normpath(parent / module)
        for suffix in ("", ".js", ".jsx", ".ts", ".tsx", "/index.ts", "/index.js"):
            yield base + suffix


def index(db, root, rebuild=False, cap=5242880, quiet=False, include_sensitive=False, subscribe=None):
    start = time.monotonic()
    counts = dict(discovered=0, indexed=0, modified=0, unchanged=0, deleted=0)
    with db:
        db.execute("begin immediate")
        from syntax import REVISION

        revision = f"{PARSER}/{REVISION}"
        version = db.execute("select parser from repositories").fetchone()
        rebuild = rebuild or not version or version[0] != revision
        db.execute("create temp table seen(path text primary key)")
        for path, st, fd, name in scan(root, cap, include_sensitive, subscribe):
            counts["discovered"] += 1
            if not quiet and counts["discovered"] % 500 == 0:
                print(counts, file=sys.stderr)
            old = db.execute("select file_id,* from files where path=?", (path,)).fetchone()
            meta = (st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            if old and not rebuild and old[4:7] == meta:
                db.execute("insert into seen values(?)", (path,))
                counts["unchanged"] += 1
                continue
            data = read(fd, name, cap)
            if data is None:
                continue
            try:
                source = data.decode()
            except UnicodeDecodeError:
                continue
            db.execute("insert into seen values(?)", (path,))
            digest = core("hash", data)
            if old and not rebuild and old["fingerprint"] == digest:
                db.execute("update files set size=?,mtime=?,ctime=? where path=?", (*meta, path))
                counts["unchanged"] += 1
                continue
            if old:
                counts["modified"] += 1
                db.execute("delete from chunks where rowid=?", (old[0],))
                db.execute("delete from files where path=?", (path,))
            lang = core("lang", Path(name).suffix.lower()[1:].encode())
            lines = source.split("\n")
            if lang == "unknown":
                lang = core("lang", script_extension(lines[0]).encode())
            loc = len(lines) - int(source.endswith("\n") or not source)
            key = db.execute(
                """insert into files values(?,?,?,?,?,?,?,unixepoch(),
                (select coalesce(max(file_id),0)+1 from files)) returning file_id""",
                (path, lang, loc, *meta, digest),
            ).fetchone()[0]
            db.execute("insert into chunks(rowid,source,path) values(?,?,?)", (key, source, path))
            from syntax import SUPPORTED, events

            if lang == "blood" or lang in SUPPORTED:
                try:
                    if lang == "blood":
                        rows = json.loads(core(lang, data))
                    else:
                        rows = json.loads(
                            core("ast", events("tsx" if name.endswith(".tsx") else lang, data))
                        )
                except (ValueError, RuntimeError) as e:
                    # One file beyond a parser limit must not stop the index. Its text stays searchable.
                    print(f"codepeek: no symbols for {path}: {e}", file=sys.stderr)
                    span = dict(line=1, col=1, end=loc, first=0, last=len(data))
                    rows = [dict(name=str(e), qualified=str(e), kind="error", owner="", alias="", **span)]
                for r in rows:
                    if r["kind"] == "import":
                        db.executemany(
                            "insert or ignore into imports values(?,?,?)",
                            ((path, r["name"], t) for t in targets(path, r["name"], lang)),
                        )
                db.executemany(
                    "insert into hit_lines values(?,?,?)",
                    ((key, line, lines[line - 1].strip()[:500]) for line in sorted({r["line"] for r in rows})),
                )
                db.executemany(
                    "insert into occurrences values(null,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        (
                            key,
                            r["name"],
                            r["kind"],
                            r["line"],
                            r["col"],
                            r["owner"],
                            "potential"
                            if r["kind"] in ("call", "ref")
                            else ("lexical" if lang == "blood" else "syntax"),
                            r["qualified"],
                            r["end"],
                            r["first"],
                            r["last"],
                            r["alias"],
                            identity,
                        )
                        for r, identity in zip(rows, symbol_ids(root, path, rows), strict=True)
                    ),
                )
            counts["indexed"] += 1
        db.execute("delete from chunks where rowid in (select file_id from files where path not in seen)")
        counts["deleted"] = db.execute("delete from files where path not in seen").rowcount
        db.execute("drop table seen")
        db.execute("insert or replace into repositories values(?,?)", (str(root), revision))
        if counts["indexed"] or counts["deleted"]:
            db.execute(
                "insert into indexing_runs values(unixepoch(),?,?)",
                (counts["indexed"], counts["deleted"]),
            )
        counts["elapsed_ms"] = round((time.monotonic() - start) * 1000, 2)
    return counts


# Code under latest/ or contest/ is not a test and must not outrank one.
TEST_PATH = re.compile(r"(?<![A-Za-z])(unit)?test|Test|(?<![A-Z])TEST|(?<!con)(?<!pro)tests(?![a-z])")


def module_match(path, qualified, query):
    """Require a complete module component boundary, even for partial package names."""
    if not qualified or not query.endswith("." + qualified):
        return False
    module = path.rsplit(".", 1)[0].replace("/", ".").removesuffix(".__init__")
    return ("." + module + "." + qualified).endswith("." + query)


def symbol_query(q):
    return core("symbol_query", q.encode())


def suggest(db, q, limit=3, **filters):
    """Return labeled choices separately from exact hits. Never read live source."""
    name = symbol_query(q)
    if name.startswith("sym:"):
        return []
    owner, _, leaf = name.rpartition(".")
    if not leaf or len(leaf) > 128 or (len(leaf) < 3 and not owner) or not leaf.isidentifier():
        return []
    rows = lookup(db, "suggest", leaf, min(12, limit * 4), **filters)
    rows = [r for r in rows if r["score"] > 40 or len(r["name"]) <= 2 * len(leaf)]
    if owner:
        rows.sort(
            key=lambda r: (
                not (
                    r["owner"] == owner
                    or module_match(r["path"], r["qualified"], owner + "." + r["name"])
                )
            )
        )
    return [
        {
            "qualified": r["qualified"],
            "path": r["path"],
            "line": r["line"],
            "score": r["score"],
            "status": "suggested",
        }
        for r in rows[:limit]
    ]


def lookup(db, cmd, q, lim=50, off=0, lang="", kind="", path="", file=""):
    if cmd == "regex":
        return regex(db, q, lim, off, lang, path)
    args = dict(q=q, lim=lim, off=off, lang=lang, kind=kind, path=path, file=file)
    if cmd in ("definition", "prefix"):
        args["q"] = q = symbol_query(q)
        args["leaf"] = q.rsplit(".", 1)[1] if "." in q else ""
    if cmd == "suggest":
        args["minimum"] = 60 if len(q) < 4 else 40
    args["prefix"] = q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    if cmd == "search":
        words = []
        for word in q.split():
            key, sep, value = word.partition(":")
            if sep and key in ("lang", "kind", "file", "path"):
                args[key] = value
            else:
                words.append(word)
        args["q"] = symbol_query(" ".join(words))
    if cmd == "text":
        args["q"] = '"' + q.replace('"', '""') + '"'
        sql = """select f.file_id id,f.path,f.lang,'' signature,
            'text' kind,'' name,'indexed' status,source
            from chunks join files f on f.file_id=chunks.rowid where chunks match :q
            and (:lang='' or lang=:lang) and instr(f.path,:path)>0
            and (:file='' or f.path=:file or substr(f.path,-length(:file)-1)='/'||:file)
            order by rank,f.path limit :lim offset :off"""
        # FTS5 ignores punctuation, so run_all also matches "Run all". Prefer the spelling asked for.
        # Its tokens hold letters, digits and accents, so a match must not start or end inside one.
        # The start is checked after one character, which keeps scans of large files fast.
        token, gap = r"(?:[^\W_]|[\u0300-\u036f])", r"(?:[^\w\u0300-\u036f]|_)"
        text, words = q.strip(), re.findall(r"[^\W_]+", q)
        spellings = [
            re.compile(rf"{first}(?:(?<={gap})|(?<!{token}.)){rest}(?:(?<={gap})|(?!{token}))", re.I)
            for first, rest in (
                (re.escape(text[:1]), re.escape(text[1:])),
                ("".join(words)[:1], f"{gap}+".join(words)[1:]),
            )
        ]
        rows = []
        for row in db.execute(sql, args):
            r = dict(row)
            file_id, source = r.pop("id"), r.pop("source")
            if found := spellings[0].search(source) or spellings[1].search(source):
                start, end = found.span()
            else:
                # Accents differ. highlight() takes quadratic time in the matches, so it comes last.
                mark = os.urandom(8).hex()
                before, match, _ = db.execute(
                    "select highlight(chunks,0,?,?) from chunks where chunks match ? and rowid=?",
                    (mark, mark, args["q"], file_id),
                ).fetchone()[0].split(mark, 2)
                start, end = len(before), len(before) + len(match)
            head = source[source.rfind("\n", 0, start) + 1 : start]
            tail = source[end : end + 250].partition("\n")[0]
            r.update(line=source.count("\n", 0, start) + 1, col=len(head.encode()) + 1)
            r["signature"] = f"{head[-250:]}[{source[start:end][:500]}]{tail}".strip()
            rows.append(r)
        return rows
    else:
        sql = core("query", cmd.encode())
    return [dict(r) for r in db.execute(sql, args)]


def impact_edges(db, q, depth, wanted):
    """Fetch one breadth-first layer at a time, stopping at the requested page."""
    cap = 50000
    if db.execute("select 1 from files where path=?", (q,)).fetchone():
        roots = [q]
    else:
        roots = [
            r[0] for r in db.execute(core("graph_sql", b"roots"), dict(q=q, budget=min(wanted, cap + 1)))
        ]
    if len(roots) > cap:
        raise ValueError("impact exceeds 50000 root budget")
    frontier, seen, edges = roots, set(roots), []
    sql = core("graph_sql", b"impact")
    for _ in range(depth):
        if not frontier or len(seen) >= wanted:
            break
        children = []
        params = dict(frontier=json.dumps(frontier), budget=cap - len(edges) + 1)
        for _, source, target in db.execute(sql, params):
            if len(edges) >= cap:
                raise ValueError("impact exceeds 50000 reachable edge budget")
            edges.append(dict(source=source, target=target))
            if target not in seen:
                seen.add(target)
                children.append(target)
                if len(seen) >= wanted:
                    break
        frontier = children
    return roots, edges


def relationship(db, cmd, q, limit, offset, depth=5):
    if cmd in ("callers", "references", "callees"):
        q = symbol_query(q)
    args = dict(q=q, lim=limit, off=offset)
    if cmd in ("callers", "references", "callees", "dependencies", "dependents", "unused"):
        return [dict(r) for r in db.execute(core("relation", cmd.encode()), args)]
    page = core("graph_sql", b"graph")
    if cmd == "graph":
        return [dict(row) for row in db.execute(page, args)]
    roots = []
    if cmd == "cycles":
        edges = [dict(row) for row in db.execute(page, dict(lim=50001, off=0))]
        if len(edges) > 50000:
            raise ValueError("cycle scan exceeds 50000 edge budget")
    else:
        # Keep one consistent snapshot while a background writer may be committing.
        db.execute("savepoint impact_snapshot")
        try:
            roots, edges = impact_edges(db, q, depth, offset + limit)
        finally:
            db.execute("release impact_snapshot")
    payload = dict(edges=edges, roots=roots, cycles=cmd == "cycles", depth=depth)
    rows = json.loads(core("graph", json.dumps(payload).encode()))
    return rows[offset : offset + limit]


def regex(db, q, lim, off, lang, path):
    import re2

    options = re2.Options()
    options.max_mem = 8 << 20
    options.log_errors = False
    try:
        pattern = re2.compile(q, options=options)
    except re2.error as exc:
        raise ValueError("invalid RE2 pattern") from exc
    rows = []
    remaining = 128 << 20
    for r in db.execute(
        """select f.path,f.lang,c.source from files f join chunks c on c.rowid=f.file_id
                        where (?='' or f.lang=?) and instr(f.path,?)>0 order by f.path""",
        (lang, lang, path),
    ):
        remaining -= len(r["source"].encode())
        if remaining < 0:
            raise ValueError("regex exceeds 128 MiB, restrict --path or --lang")
        for line, s in enumerate(r["source"].replace("\r\n", "\n").split("\n"), 1):
            match = pattern.search(s)
            if not match:
                continue
            if off:
                off -= 1
                continue
            rows.append(
                dict(
                    path=r["path"],
                    lang=r["lang"],
                    name=q,
                    kind="regex",
                    line=line,
                    col=1 + len(s[: match.start()].encode()),
                    signature=s[:500],
                    status="indexed",
                )
            )
            if len(rows) >= lim:
                break
        if len(rows) >= lim:
            break
    return rows
