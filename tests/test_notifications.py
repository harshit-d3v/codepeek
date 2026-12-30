import select
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

import test_vectors

from notifications import Notifications


class Watches(unittest.TestCase):
    def test_poll_fallback(self):
        events = Notifications(enabled=False)
        stop = Mock()
        events.wait(stop, 0.1, 60)
        stop.wait.assert_called_once_with(0.1)

    @unittest.skipUnless(sys.platform == "linux", "inotify")
    def test_real_notifications_and_backend_failure(self):
        events = Notifications()
        self.addCleanup(events.close)
        self.assertGreaterEqual(events.fd, 0)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sub = root / "src"
            sub.mkdir()
            db = test_vectors.adapter.connect(root, True)
            self.addCleanup(db.close)
            test_vectors.adapter.index(db, root, subscribe=events.subscribe)
            self.assertFalse(select.select([events.fd], [], [], 0.05)[0])
            (sub / "renamed.py").write_text("def example(): pass")
            self.assertTrue(select.select([events.fd], [], [], 1)[0])
            events.wait(threading.Event(), 0.01, 1)
            events.add = Mock(return_value=-1)
            events.subscribe(0)
            self.assertEqual(events.fd, -1)
