import unittest

import click
from click.parser import _split_opt
from click.utils import make_default_short_help as short


class Regression(unittest.TestCase):
    def test_unicode(self):
        self.assertEqual(
            click.Choice(["Straße"], case_sensitive=False).convert("STRASSE", None, None),
            "Straße",
        )

    def test_double_dash(self):
        self.assertEqual(_split_opt("--name"), ("--", "name"))

    def test_help(self):
        self.assertEqual(short("One\n\nTwo\n\nThree"), "One")

    def test_case(self):
        with self.assertRaises(click.BadParameter):
            click.Choice(["A"]).convert("a", None, None)

    def test_single(self):
        self.assertEqual(_split_opt("-n"), ("-", "n"))

    def test_sentence(self):
        self.assertEqual(short("One. Two."), "One.")


unittest.main()
