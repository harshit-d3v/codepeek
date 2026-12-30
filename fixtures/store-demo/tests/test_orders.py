import sqlite3
import unittest
from store.orders import checkout

class Orders(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

    def test_checkout(self):
        self.assertEqual(checkout(self.db, "Sam", [(350, 2), (100, 1)]), 800)
        self.assertEqual(self.db.execute("SELECT * FROM orders").fetchall(), [("Sam", 800)])

    def test_invalid_quantity(self):
        with self.assertRaises(ValueError):
            checkout(self.db, "Sam", [(100, 0)])
