"""Bridge bounded SQLite results and live source bytes to the Blood context selector."""

import json
import os
import re
from pathlib import Path

from adapter import TEST_PATH, WINDOWS, core, lookup, read, relationship


def live(root, path, digest):
    parts = Path(path).parts
    if not parts or path.startswith("/") or ".." in parts:
        raise ValueError("invalid source path")
    if WINDOWS:
        from windows import below, real

        # Excludes drives, network shares and alternate data streams.
        if "\\" in path or ":" in path:
            raise ValueError("invalid source path")
        data = read(below(real(root), parts[:-1]), parts[-1], 5242880)
    else:
        flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
        fd = os.open(root, flags)
        try:
            for name in parts[:-1]:
                child = os.open(name, flags, dir_fd=fd)
                os.close(fd)
                fd = child
            data = read(fd, parts[-1], 5242880)
        finally:
            os.close(fd)
    if data is None or core("hash", data) != digest:
        raise ValueError("stale source, run codepeek index")
    # Git for Windows checks out CRLF by default. Line numbers stay the same.
    return data.decode().replace("\r\n", "\n").split("\n")


def spelled(name):
    """Spell runAll and run_all the same, with an underscore around each word."""
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name)
    return f"_{words.strip('_').lower()}_"


def related_tests(db, q, terms):
    """Tests named after an indexed symbol, then its callers, ahead of text and import evidence."""
    rows = []
    names = {word.strip(".,;:?()`'\"").rpartition(".")[2] for word in q.split()}
    tests = [i for i, path in db.execute("select file_id,path from files") if TEST_PATH.search(path)]
    for name in sorted(n for n in names if n.casefold() in terms):
        # Ordinary words in a task must not select every test that contains them.
        if not db.execute("select 1 from symbols where name=? limit 1", (name,)).fetchone():
            continue
        args = dict(q=name, tests=json.dumps(tests))
        calls = {}
        # One row per calling test. Through the views SQLite would read every symbol for each name.
        for path, line, owner, first, last in db.execute(
            """select f.path,min(c.line),c.owner,s.line,s.end
            from occurrences c indexed by by_name join files f using(file_id)
            left join occurrences s indexed by qualified_names on s.file_id=c.file_id
                and s.qualified=c.owner and c.line between s.line and s.end
                and s.kind not in ('call','ref','import','binding','error')
            where c.kind='call' and c.file_id in (select value from json_each(:tests)) and c.name in (
                select :q union select alias from occurrences indexed by by_name
                where kind='binding' and name=:q)
            and (c.name=:q or c.alias='' and exists(select 1 from occurrences b
                where b.file_id=c.file_id and b.kind='binding' and b.name=:q and b.alias=c.name))
            group by f.path,coalesce(s.line,-c.line)
            order by s.line is null,f.path,min(c.line) limit 200""",
            args,
        ):
            # Stay inside the calling test so its neighbors keep their own snippets.
            start, end = (max(first, line - 3), min(last, line + 5)) if first else (line, line + 8)
            # Callbacks such as it("...", () => ...) have no owner. Keep each call.
            calls[path, first or line] = (75, path, start, end, f"{owner or path} calls {name}")
        named = []
        for path, line, end, qualified, test in db.execute(
            """select f.path,line,end,qualified,name
            from occurrences o indexed by symbol_path join files f using(file_id)
            where kind not in ('call','ref','import','binding','error') and kind in ('function','method')
            and o.file_id in (select value from json_each(:tests))
            and instr(lower(replace(name,'_','')),lower(replace(:q,'_','')))>0
            order by f.path,line""",
            args,
        ):
            # The query ignores underscores, so is_on also finds test_comparison.
            if name.lower() in test.lower() or spelled(name) in spelled(test):
                named.append((spelled(test) != "_test" + spelled(name), path, line, end, qualified))
        for other, path, line, end, qualified in sorted(named)[:200]:
            # Includes calls from helpers nested in the test.
            inside = [calls.pop(k) for k in list(calls) if k[0] == path and line <= k[1] <= end]
            score = 85 if other and inside else 65 if other else 90
            rows.append((score, path, line, end, "test " + qualified))
        rows.extend(calls.values())
    return rows


def retrieve(db, root, q, tokens, mode, limit):
    terms = json.loads(core("terms", q.casefold().encode()))
    candidates = []
    for word in terms:
        for r in lookup(db, "prefix", word, min(limit, 10)):
            candidates.append((r["score"], r["path"], r["line"], r["end"], "symbol " + r["qualified"]))
        for r in lookup(db, "text", word, min(limit, 5)):
            candidates.append((35, r["path"], r["line"], r["line"] + 8, "text " + word))
    for path in sorted({r[1] for r in candidates})[:15]:
        for cmd in ("dependencies", "dependents"):
            for edge in relationship(db, cmd, path, 5, 0):
                p = edge["path"]
                candidates.append((45 if "test" in p else 25, p, 1, 30, cmd + " of " + path))
    related = set()
    if mode == "tests":
        caps = {"symbol": 60, "text": 35}
        candidates = [
            (min(c[0], caps.get(c[4].split()[0], 25) if TEST_PATH.search(c[1]) else 10), *c[1:])
            for c in candidates
        ]
        found = related_tests(db, q, terms)
        related = {r[1] for r in found}
        candidates += found
    items = []
    used = 0
    for score, path, start, end, reason in sorted(candidates, key=lambda x: (-x[0], x[1], x[2])):
        if mode == "tests" and "test" not in path.lower():
            continue
        if mode == "dependencies" and " of " not in reason:
            continue
        if mode == "signatures" and not reason.startswith("symbol"):
            continue
        if mode in ("minimal", "signatures"):
            end = start
        if mode == "deep":
            start, end = max(1, start - 5), end + 10
        if any(x["path"] == path and start <= x["end"] and end >= x["line"] for x in items):
            continue
        # A word or import adds little once the same test file has a related test.
        if score <= 35 and path in related:
            continue
        row = db.execute("select fingerprint from files where path=?", (path,)).fetchone()
        if not row:
            raise ValueError("index changed during context retrieval")
        lines = live(root, path, row[0])
        body = "\n".join(lines[start - 1 : end])[: tokens * 4].rstrip()
        items.append(dict(path=path, line=start, end=end, source=body, reason=reason))
        used += len(body)
        if len(items) >= limit or used >= tokens * 8:
            break
    return json.loads(core("context", json.dumps(dict(budget=tokens, snippets=items)).encode()))


def report(db, cmd, limit, offset):
    if cmd == "map":
        return [
            dict(r)
            for r in db.execute(
                """select f.path,f.lang,f.lines,
          (select group_concat(qualified,', ') from symbols s where s.path=f.path and s.kind!='variable') api,
          (select group_concat(target,', ') from dependencies d where d.path=f.path) imports
          from files f order by path limit ? offset ?""",
                (limit, offset),
            )
        ]
    result = dict(
        db.execute("""select count(*) files, coalesce(sum(lines),0) lines, max(indexed) last_indexed,
        (select count(*) from symbols) symbols,(select count(*) from diagnostics) diagnostics,
        (select count(*) from occurrences where kind='call') calls from files""").fetchone()
    )
    result["languages"] = dict(db.execute("select lang,count(*) from files group by lang"))
    result["largest"] = dict(db.execute("select path,lines from files order by lines desc,path limit 5"))
    if cmd == "stats":
        details(db, result)
    return result


def details(db, result):
    """Compute aggregate repository evidence only for stats, keeping status lightweight."""
    from syntax import SUPPORTED

    result["symbol_kinds"] = dict(db.execute("select kind,count(*) from symbols group by kind"))
    result["parse_coverage"] = {
        "supported_files": sum(
            n for lang, n in result["languages"].items() if lang == "blood" or lang in SUPPORTED
        ),
        "files_with_diagnostics": db.execute("select count(distinct path) from diagnostics").fetchone()[
            0
        ],
        "total_files": result["files"],
    }
    result["largest_functions"] = [
        dict(row)
        for row in db.execute(
            """select path,qualified,line,end-line+1 lines from symbols
            where kind in ('function','method','constructor')
            order by lines desc,path,line,col,id limit 5"""
        )
    ]
    result["most_referenced_names"] = [
        dict(row)
        for row in db.execute(
            """select name,count(*) occurrences from occurrences where kind in ('call','ref')
            and name in (select name from symbols)
            group by name order by occurrences desc,name limit 5"""
        )
    ]
    result["most_imported_files"] = [
        dict(row)
        for row in db.execute(
            """select target path,count(*) importers from dependencies
            group by target order by importers desc,target limit 5"""
        )
    ]
