"""Read one bounded snapshot of dependency evidence for the Blood graph routines."""

import json

from adapter import core


def forward_edges(db, source, target, depth, max_nodes):
    for name in (source, target):
        if not db.execute("select 1 from files where path=?", (name,)).fetchone():
            raise ValueError(f"unknown indexed path {name!r}")
    seen = {source}
    frontier = [source]
    edges = []
    for _ in range(depth):
        if not frontier or target in seen:
            break
        rows = db.execute(
            """select distinct i.path, i.target from json_each(?) j
               cross join imports i join files f on f.path=i.target
               where i.path=j.value order by i.path,i.target""",
            (json.dumps(frontier),),
        )
        frontier = []
        for parent, child in rows:
            if child in seen:
                continue
            if len(seen) >= max_nodes:
                raise ValueError("route exceeds --max-nodes")
            seen.add(child)
            frontier.append(child)
            edges.append(dict(source=parent, target=child))
            if child == target:
                break
    return edges


def query_routes(db, args):
    if not 1 <= args.max_nodes <= 150000:
        raise ValueError("choose --max-nodes between 1 and 150000")
    db.execute("savepoint graph_read")
    try:
        if args.command == "shortest":
            if not args.query or not args.to:
                raise ValueError("use shortest SOURCE --to TARGET")
            mode = "shortest"
            roots = [args.query, args.to]
            edges = forward_edges(db, *roots, args.depth, args.max_nodes)
        else:
            mode = "strong" if args.strong else "weak"
            roots = [
                r[0]
                for r in db.execute(
                    "select path from files order by path limit ?", (args.max_nodes + 1,)
                )
            ]
            if len(roots) > args.max_nodes:
                raise ValueError("component listing exceeds --max-nodes")
            edges = [
                dict(r)
                for r in db.execute(
                    "select path source,target from dependencies order by 1,2 limit 150001"
                )
            ]
            if len(edges) > 150000:
                raise ValueError("component listing exceeds 150000 edges")
    finally:
        db.execute("release graph_read")
    payload = dict(roots=roots, edges=edges, depth=args.depth, cycles=False)
    raw = json.dumps(payload, ensure_ascii=False).encode()
    if len(raw) > 32 * 1024 * 1024:
        raise ValueError("graph input exceeds 32 MiB")
    results = json.loads(core(mode, raw))
    if mode == "shortest":
        return results
    results.sort()
    return results[args.offset : args.offset + args.limit]
