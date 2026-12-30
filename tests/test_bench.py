import unittest

import test_cli


class Benchmark(unittest.TestCase):
    setUp = test_cli.CLIIntegration.setUp
    cli = test_cli.CLIIntegration.cli

    def test_mixed(self):
        run = self.cli("benchmark", "100", "--mixed")
        self.assertEqual(run["languages"], dict(python=25, blood=25, javascript=25, typescript=25))
        self.assertEqual(run["imports"], 72)
        self.assertEqual(run["symbols"], 125)
        self.assertGreater(run["context_ms"], 0)

    def test_original(self):
        run = self.cli("benchmark", "100")
        self.assertEqual(run["languages"], {"python": 100})
        self.assertEqual(run["symbols"], 100)
