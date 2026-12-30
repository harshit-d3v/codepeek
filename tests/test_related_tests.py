"""Related tests should lead with tests named after a symbol, then tests that call it."""

import unittest

import test_cli

FILLER = "import jobs\n" + "x = 1\n" * 40


class RelatedTests(unittest.TestCase):
    setUp = test_cli.CLIIntegration.setUp
    cli = test_cli.CLIIntegration.cli

    def related(self, query, *args):
        return self.cli("context", query, "--mode", "tests", *args)["snippets"]

    def write(self, name, source):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(source)

    def test_named_tests_then_callers(self):
        self.write("jobs.py", "class Queue:\n    def run_all(self): pass\n\ndef run_all(): pass\n")
        self.write(
            "test_jobs.py",
            FILLER
            + "class QueueTests:\n"
            + "    def test_cancel(self):\n        a = 1\n        jobs.run_all()\n        assert a\n"
            + "    def test_run_all_twice(self):\n        jobs.run_all()\n        jobs.run_all()\n"
            + "    def test_run_all(self):\n        assert jobs.run_all() is None\n"
            + "    def test_run_all_name(self):\n        assert jobs\n",
        )
        self.write("tests/helper.py", "from jobs import run_all as go\n" + "y = 1\n" * 40 + "def test_alias(): go()\n")
        self.cli("index")
        for query in ("run_all", "Queue.run_all", "tests for run_all."):
            with self.subTest(query=query):
                rows = self.related(query)
                self.assertEqual(
                    [r["reason"] for r in rows[:5]],
                    [
                        "test QueueTests.test_run_all",
                        "test QueueTests.test_run_all_twice",
                        "QueueTests.test_cancel calls run_all",
                        "test_alias calls run_all",
                        "test QueueTests.test_run_all_name",
                    ],
                )
                self.assertEqual(
                    rows[0]["source"],
                    "    def test_run_all(self):\n        assert jobs.run_all() is None",
                )
                self.assertIn("def test_cancel", rows[2]["source"])
                self.assertNotIn("test_run_all_twice", rows[2]["source"])
                # Imports and headers only help when nothing better was found in that file.
                self.assertFalse([r for r in rows if r["line"] == 1])
        self.assertEqual(len(self.related("run_all", "--limit", "1")), 1)

    def test_long_test_shows_the_call(self):
        self.write("jobs.py", "def stop(): pass\n")
        self.write(
            "test_jobs.py",
            "import jobs\ndef test_flow():\n" + "    a = 1\n" * 60 + "    jobs.stop()\n" + "    b = 1\n" * 60,
        )
        self.cli("index")
        (row,) = self.related("stop")
        self.assertIn("jobs.stop()", row["source"])
        self.assertLess(row["end"] - row["line"], 12)

    def test_camel_case_and_module_level_calls(self):
        self.write("jobs.js", "export function runAll() {}\n")
        self.write("jobs.test.js", "import { runAll } from './jobs';\n" + "let a;\n" * 40 + "runAll();\n")
        self.write("other.test.js", "z;\n" * 40 + "function testRunAll() { return 1 }\n")
        self.cli("index")
        self.assertEqual(
            [(r["path"], r["line"]) for r in self.related("runAll")[:2]],
            [("other.test.js", 41), ("jobs.test.js", 42)],
        )

    def test_unknown_words_keep_the_previous_fallback(self):
        self.write("jobs.py", "def stop(): pass\n")
        self.write("test_jobs.py", "import jobs\n# halting behaviour\ndef test_halting(): jobs.stop()\n")
        self.cli("index")
        self.assertEqual(self.related("halting")[0]["reason"], "text halting")

    def test_weak_evidence_keeps_every_word(self):
        self.write("test_jobs.py", "# frobnicate\n" + "x = 1\n" * 40 + "# quuxify\n")
        self.cli("index")
        rows = self.related("frobnicate quuxify")
        self.assertEqual([r["reason"] for r in rows], ["text frobnicate", "text quuxify"])

    def test_every_anonymous_callback(self):
        self.write("cart.js", "export function saveCart() {}\n")
        case = "test('saves', () => {{\n  saveCart({});\n}});\n" + "let a;\n" * 20
        cases = "".join(case.format(i) for i in range(3))
        self.write("cart.test.js", "import { saveCart } from './cart';\n" + cases)
        self.cli("index")
        self.assertEqual([r["line"] for r in self.related("saveCart")], [3, 26, 49])

    def test_production_code_is_not_a_test(self):
        self.write("latest/pay.py", "def charge(): pass\ndef checkout():\n    charge()\n")
        self.write("unittests/check.py", "from latest.pay import charge\ndef check_it():\n    charge()\n")
        self.cli("index")
        self.assertEqual(self.related("charge")[0]["reason"], "check_it calls charge")

    def test_spelling_helpers_and_receivers(self):
        self.write("box.py", "def open_box(): pass\ndef sync(): pass\n")
        self.write(
            "test_box.py",
            "import box, subprocess\nfrom box import sync as run\n" + "x = 1\n" * 40
            + "def test_false(): subprocess.run([])\n"
            + "def test_open_box_slow():\n    def worker():\n        box.open_box()\n    worker()\n"
            + "def testOpenBox(): pass\n",
        )
        self.cli("index")
        self.assertEqual(
            [(r["reason"], r["line"], r["end"]) for r in self.related("open_box")[:2]],
            [("test testOpenBox", 48, 48), ("test test_open_box_slow", 44, 47)],
        )
        self.assertNotIn("test_false calls sync", [r["reason"] for r in self.related("sync")])

    def test_similar_names_do_not_hide_evidence(self):
        self.write("flags.py", "def is_on(): pass\ndef or_(): pass\n")
        self.write(
            "test_flags.py",
            "def test_comparison(): pass\ndef test_order(): pass\n" + "x = 1\n" * 40 + "# is_on, or_\n",
        )
        self.cli("index")
        for name in ("is_on", "or_"):
            self.assertEqual([r["line"] for r in self.related(f"`{name}()`")], [43], name)

    def test_production_calls_do_not_use_up_the_limit(self):
        self.write("log.py", "def log(): pass\n")
        self.write("contest/app.py", "".join(f"def log_{i}():\n    log()\n" for i in range(220)))
        self.write("e2etests/app.py", "def test_flow():\n    log()\n")
        self.cli("index")
        rows = self.related("log", "--limit", "2")
        self.assertEqual(
            [(r["path"], r["reason"]) for r in rows][0], ("e2etests/app.py", "test_flow calls log")
        )

    def test_busy_tests_do_not_hide_others(self):
        self.write("jobs.py", "def ping(): pass\n")
        self.write("test_a.py", "import jobs\ndef test_loop():\n" + "    jobs.ping()\n" * 250)
        self.write("test_z.py", "import jobs\ndef test_ping_once(): jobs.ping()\ndef test_last():\n    jobs.ping()\n")
        self.cli("index")
        self.assertEqual(
            [r["reason"] for r in self.related("ping")],
            ["test test_ping_once", "test_loop calls ping", "test_last calls ping"],
        )
