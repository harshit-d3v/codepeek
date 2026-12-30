"""Linux notifications are wakeups only. Never open a path from an event."""

import ctypes
import os
import select
import sys
import time

# linux/inotify.h: modify, attrib, close-write, moves, create, delete, self events.
CHANGES = 0x002 | 0x004 | 0x008 | 0x040 | 0x080 | 0x100 | 0x200 | 0x400 | 0x800
ONLY_DIR = 0x01000000


class Notifications:
    def __init__(self, enabled=True):
        self.fd = -1
        if enabled and sys.platform == "linux":
            libc = ctypes.CDLL(None)
            try:
                init = libc.inotify_init1
                init.argtypes = [ctypes.c_int]
                self.add = libc.inotify_add_watch
                self.add.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
            except AttributeError:
                return
            self.fd = init(os.O_CLOEXEC | os.O_NONBLOCK)

    def subscribe(self, directory):
        # Subscribe to the directory already opened by fwalk, avoiding a second
        # traversal through potentially changed path components.
        if self.fd >= 0:
            path = f"/proc/self/fd/{directory}".encode()
            if self.add(self.fd, path, CHANGES | ONLY_DIR) < 0:
                # A partial watch set cannot be relied on (e.g. ENOSPC).
                self.close()

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def wait(self, stop, delay, reconcile):
        if self.fd < 0:
            stop.wait(delay)
            return
        poll = select.poll()
        poll.register(self.fd, select.POLLIN)
        deadline = time.monotonic() + reconcile
        while not stop.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            if poll.poll(min(200, max(1, int(1000 * remaining)))):
                # Coalesce a bounded burst including overflow. Closing the entire
                # instance at the next scan discards stale and moved watches.
                stop.wait(delay)
                return
