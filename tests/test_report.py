import unittest

import test_cli


class Report(unittest.TestCase):
    setUp = test_cli.CLIIntegration.setUp
    cli = test_cli.CLIIntegration.cli

    def test_summary(self):
        (self.root / "orders.py").write_text("def checkout():\n    return True")
        (self.root / "one.py").write_text("from orders import checkout\ncheckout()\ncheckout()")
        (self.root / "two.py").write_text("import orders")
        (self.root / "bad.py").write_text("def broken(:")
        (self.root / "README.md").write_text("# Example")
        self.cli("index")
        stats = self.cli("stats")
        self.assertEqual(
            stats["parse_coverage"], dict(supported_files=4, files_with_diagnostics=1, total_files=5)
        )
        self.assertEqual(
            stats["largest_functions"][0], dict(path="orders.py", qualified="checkout", line=1, lines=2)
        )
        self.assertEqual(stats["most_referenced_names"][0], dict(name="checkout", occurrences=2))
        self.assertEqual(stats["most_imported_files"], [dict(path="orders.py", importers=2)])
        self.assertNotIn("largest_functions", self.cli("status"))

    def test_empty(self):
        self.cli("index")
        stats = self.cli("stats")
        self.assertEqual(stats["symbol_kinds"], {})
        self.assertEqual(stats["parse_coverage"]["total_files"], 0)
        self.assertEqual(stats["most_imported_files"], [])
