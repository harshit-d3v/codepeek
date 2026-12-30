"""Trusted caller-supplied settings. Never load settings from the scanned root implicitly."""

import signal
import sys
import threading
import tomllib

from adapter import index
from notifications import Notifications

BOUNDS = {
    "index.max_file_size_mb": (5, 1, 5),
    "watch.reconcile_seconds": (30, 1, 3600),
    "watch.debounce_ms": (500, 100, 60000),
    "search.max_results": (50, 1, 500),
    "graph.max_depth": (5, 0, 100),
    "context.default_token_budget": (4000, 1, 64000),
}


def settings(path):
    values = {key.split(".")[1]: v[0] for key, v in BOUNDS.items()}
    if path:
        with open(path, "rb") as f:
            data = tomllib.load(f)
        for section, params in data.items():
            if not isinstance(params, dict):
                raise ValueError("expected configuration section")
            for key, value in params.items():
                rule = BOUNDS.get(section + "." + key)
                if not rule or type(value) != int or not rule[1] <= value <= rule[2]:
                    raise ValueError("unsupported or invalid setting " + section + "." + key)
                values[key] = value
    return values


def watch(db, root, config, quiet, poll=False):
    stop = threading.Event()
    # Windows sends SIGBREAK for Ctrl+Break and when the console window closes.
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: stop.set())
    delay = config["debounce_ms"] / 1000
    previous = None
    while not stop.is_set():
        events = Notifications(enabled=not poll)
        try:
            result = index(
                db,
                root,
                cap=config["max_file_size_mb"] * 1048576,
                quiet=True,
                subscribe=events.subscribe,
            )
            backend = "inotify" if events.fd >= 0 else "poll"
            if not quiet and previous != backend:
                print("watch backend", backend, file=sys.stderr, flush=True)
            previous = backend
            if not quiet and (result["indexed"] or result["deleted"]):
                print(result, file=sys.stderr, flush=True)
            events.wait(stop, delay, config["reconcile_seconds"])
        except OSError as e:
            print("scan interrupted, retrying:", e, file=sys.stderr)
            stop.wait(delay)
        finally:
            events.close()
