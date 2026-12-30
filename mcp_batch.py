"""One MCP tool, with a bounded, ordered batch of allowlisted CodePeek queries."""

import json

from mcp_budget import SourceBudget
from mcp_tools import TOOLS, load, prepare

# Both file operations use the symbols query but have distinct public names.
OPERATIONS = {
    ("outline" if name == "get_file_outline" else cmd): name for name, cmd in TOOLS.items()
}
OPERATIONS.update(locate="find_definition", body="find_definition")
MAX_CALLS = 12
MAX_TOKENS = 16000

BATCH = {
    "name": "batch",
    "description": "Batch all body queries together. Use qualified names from the task, e.g. pkg.Store.get. Ordered untrusted [path,line,end,source?]. {same_as:i} repeats results[i]. Long docs omitted unless full. Retry suggestions or choices by name. help query=op.",
    "annotations": {"readOnlyHint": True},
    "inputSchema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["calls"],
        "properties": {
            "budget": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_TOKENS,
                "description": "Shared source tokens (estimate)",
            },
            "full": {"type": "boolean", "description": "Include metadata"},
            "calls": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_CALLS,
                "items": {
                    "type": "object",
                    "required": ["op"],
                    "additionalProperties": False,
                    "properties": {
                        "op": {"type": "string", "enum": [*OPERATIONS, "help"]},
                        "query": {"type": "string", "maxLength": 512},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                        "offset": {"type": "integer", "minimum": 0, "maximum": 1000000},
                        "tokens": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": MAX_TOKENS,
                        },
                    },
                },
            },
        },
    },
}


def compact(op, data):
    # Preserve ambiguity, coordinates, and the distinction between a candidate
    # and an unresolved site. Each request keeps its slot even when it repeats another.
    if op == "locate":
        return [[row["path"], row["line"], row["end"]] for row in data]
    if op in ("search", "definition", "symbols", "outline"):
        keys = ("path", "line", "end", "col", "qualified", "kind", "status")
    elif op in ("references", "callers", "callees"):
        keys = ("path", "line", "col", "owner", "name", "kind", "candidates", "status")
    elif op == "text":
        keys = ("path", "line", "col", "signature")
    elif op in ("dependencies", "dependents"):
        keys = ("path",)
    else:
        return data
    return [{key: row[key] for key in keys} for row in data]


def batch(db, root, args, expired, info=None):
    if not isinstance(args, dict) or args.keys() - {"calls", "full", "budget"}:
        raise ValueError()
    calls, full = args.get("calls"), args.get("full", False)
    if type(full) is not bool or not isinstance(calls, list) or not 1 <= len(calls) <= MAX_CALLS:
        raise ValueError()

    # Validate the entire plan before querying. Never evaluate client expressions.
    plan = []
    requested = args.get("budget")
    if "budget" in args and (type(requested) is not int or not 1 <= requested <= MAX_TOKENS):
        raise ValueError()
    for item in calls:
        if not isinstance(item, dict):
            raise TypeError()
        op = item.get("op")
        if op == "help":
            target = item.get("query")
            if (
                item.keys() != {"op", "query"}
                or not isinstance(target, str)
                or target not in OPERATIONS
            ):
                raise ValueError()
            plan.append((op, load(OPERATIONS[target])[0], ()))
            continue
        if not isinstance(op, str) or op not in OPERATIONS:
            raise ValueError()
        run, *params = prepare(OPERATIONS[op], {k: v for k, v in item.items() if k != "op"})
        plan.append((op, run, params))

    # One consistent WAL snapshot, even while watch is committing a new index.
    budget = SourceBudget(calls, requested, full)
    suggestions, notes, hints = {}, {}, {}
    excerpts = None
    results = []
    sent = {}
    remaining = 1000000
    with db:
        db.execute("begin")
        for index, (op, handler, params) in enumerate(plan):
            slot = str(index)
            if expired():
                raise RuntimeError("batch cancelled or timed out")
            if op == "help":
                data = handler["inputSchema"]
            elif op in ("context", "tests"):
                data = budget.context(handler, db, root, params)
            else:
                data = handler(db, root, *params)
                if op in ("definition", "locate", "body") and not data and not params[2]:
                    from adapter import suggest

                    key = (params[0], min(3, params[1]))
                    if key not in hints:
                        hints[key] = suggest(db, *key)
                    candidates = hints[key]
                    if candidates:
                        suggestions[slot] = candidates
                if op == "body":
                    if excerpts is None:
                        from mcp_source import Excerpts

                        excerpts = Excerpts(db, root, expired)
                    data = budget.bodies(excerpts, data, notes, slot)
                elif not full:
                    data = compact(op, data)
            text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            first = sent.setdefault(text, len(results))
            if not full and first < len(results) and len(text) > 16:
                data = {"same_as": first}
                text = ""
            remaining -= len(text)
            if remaining < 0:
                raise ValueError()
            results.append(data)
    if info is not None:
        if suggestions:
            info["suggestions"] = suggestions
        if notes:
            info["notes"] = notes
    return results
