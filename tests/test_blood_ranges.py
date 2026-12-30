import unittest

import test_cli


class BloodRanges(unittest.TestCase):
    setUp = test_cli.CLIIntegration.setUp
    cli = test_cli.CLIIntegration.cli

    def test_effectful_context(self):
        text = 'namespace app\npub fn load() needs { std.sys.Fs } fails { std.Malformed } {\n    fetch()\n}'
        (self.root / "load.blood").write_text(text + "\npub fn other() {}", newline="\n")
        self.cli("index")
        hit = self.cli("definition", "app.load")[0]
        self.assertEqual((hit["end"], hit["last"]), (4, len(text.encode())))
        self.assertEqual(self.cli("callers", "fetch")[0]["owner"], "app.load")
        self.assertEqual(self.cli("context", "load")["snippets"][0]["source"], text.split("\n", 1)[1])
