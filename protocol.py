"""Read-only stdio transport. Only the reader thread touches stdin."""

import json
import queue
import sqlite3
import sys
import threading
import time

from mcp_tools import TOOLS, call, load

LATEST = "2026-07-28"
LEGACY = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
INFO = {"name": "codepeek", "version": "0.1.1"}
PREFIX = "io.modelcontextprotocol/"


def serve(db, root, *, dynamic=False):
    if dynamic:
        from mcp_batch import BATCH, batch

    requests = queue.Queue(32)
    active = {}

    def reader():
        while True:
            line = sys.stdin.buffer.readline(1048577)
            if not line:
                break
            if len(line) > 1048576:
                break
            try:
                msg = json.loads(line)
            except (ValueError, RecursionError):
                requests.put((None, None))
                continue
            if (
                not isinstance(msg, dict)
                or msg.get("jsonrpc") != "2.0"
                or not isinstance(msg.get("method"), str)
            ):
                requests.put(({}, None))
                continue
            if "id" not in msg:
                p = msg.get("params")
                if msg["method"] == "notifications/cancelled" and isinstance(p, dict):
                    key = p.get("requestId")
                    if type(key) in (int, str) and (event := active.get(key)):
                        event.set()
                continue
            key = msg["id"]
            if type(key) not in (int, str):
                requests.put(({}, None))
                continue
            active[key] = event = threading.Event()
            requests.put((msg, event))
        requests.put(None)

    threading.Thread(target=reader, daemon=True).start()
    legacy = False
    while (item := requests.get()) is not None:
        msg, event = item
        key = (msg or {}).get("id")
        response = {"jsonrpc": "2.0", "id": key}

        def error(code, message, *, response=response, **data):
            response["error"] = dict(code=code, message=message, **data)

        try:
            if not msg:
                error(-32700, "Parse error") if msg is None else error(-32600, "Invalid request")
                continue
            method = msg["method"]
            params = msg.get("params", {})
            if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
                raise TypeError()
            version = params.get("_meta", {}).get(PREFIX + "protocolVersion")
            modern = version == LATEST
            if version and not modern:
                error(
                    -32022,
                    "Unsupported protocol version",
                    data={"supported": [LATEST] + LEGACY, "requested": version},
                )
                continue
            if method == "initialize":
                legacy = True
                v = params.get("protocolVersion")
                result = {
                    "protocolVersion": v if v in LEGACY else LEGACY[0],
                    "capabilities": {"tools": {}},
                    "serverInfo": INFO,
                }
            elif method == "server/discover":
                modern = True
                result = {"supportedVersions": [LATEST] + LEGACY, "capabilities": {"tools": {}}}
            elif method == "ping":
                result = {}
            elif not (legacy or modern):
                raise ValueError()
            elif method == "tools/list":
                result = {"tools": [BATCH] if dynamic else [load(k)[0] for k in TOOLS]}
            elif method == "tools/call":
                deadline = time.monotonic() + 5

                def expired(cancel=event, deadline=deadline):
                    return cancel.is_set() or time.monotonic() > deadline

                db.set_progress_handler(expired, 1000)
                name, args = params.get("name"), params.get("arguments", {})
                info = {}
                if dynamic:
                    if name != BATCH["name"]:
                        raise ValueError()
                    data = batch(db, root, args, expired, info)
                else:
                    data = call(db, root, name, args)
                    if name == "find_definition" and not data and not args.get("offset", 0):
                        from adapter import suggest

                        suggestions = suggest(db, args["query"], min(3, args.get("limit", 3)))
                        if suggestions:
                            info["suggestions"] = suggestions
                payload = {"results": data, **info}
                text = json.dumps(
                    payload, ensure_ascii=False, separators=(",", ":") if dynamic else None
                )
                if len(text) > 1000000:
                    raise ValueError()
                result = {
                    "content": [{"type": "text", "text": text}],
                    "structuredContent": payload,
                    "isError": False,
                }
            else:
                error(-32601, "Method not found")
                continue
            if modern:
                result.update(resultType="complete", _meta={PREFIX + "serverInfo": INFO})
            response["result"] = result
        except (ValueError, TypeError, OverflowError):
            error(-32602, "Invalid parameters or stale index")
        except (OSError, sqlite3.Error, RuntimeError):
            error(-32603, "Index unavailable or query interrupted")
        finally:
            db.set_progress_handler(None, 0)
            active.pop(key, None)
            if not event or not event.is_set():
                print(json.dumps(response), flush=True)
