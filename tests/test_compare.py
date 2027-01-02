"""Unit tests for compare.py: failed turns, unusable timings, incomplete runs and grouping.

Every test writes result files to a temporary folder and reads the printed table.
Nothing here calls a live LLM server.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import compare


def make_turn(turn, total=2.0, **fields):
    """A completed Run 1 turn. Keyword arguments replace or add fields."""
    return {"turn": turn, "run": 1, "ttft": 0.5, "gen_time": 1.5, "gen_tps": 15.0, "total": total, **fields}


def make_run(label, *turns, scenario="ops-agent"):
    return {"meta": {"label": label, "scenario": scenario}, "results": list(turns)}


class CompareTestCase(unittest.TestCase):
    def compare(self, *runs, extra_files=()):
        """Write one result file per run, compare them, and return the printed text."""
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            files = list(extra_files)
            for number, run in enumerate(runs):
                files.append(os.path.join(tmp, f"{number}.json"))
                with open(files[-1], "w", encoding="utf-8") as handle:
                    json.dump(run, handle)
            with contextlib.redirect_stdout(out):
                compare.compare(files)
        return out.getvalue()

    def cells(self, out, title, occurrence=0):
        """The cells of the nth row that starts with `title`."""
        rows = [line.strip() for line in out.splitlines() if line.strip().startswith(title + " ")]
        return rows[occurrence][len(title):].split()


class GroupingTests(CompareTestCase):
    def test_each_scenario_gets_its_own_section_and_winner(self):
        out = self.compare(
            make_run("a", make_turn(1, 2.0)),
            make_run("b", make_turn(1, 9.0), scenario="doc-summary"),
            make_run("c", make_turn(1, 3.0)),
        )
        agent, doc = out.split("DOC-SUMMARY BENCHMARK COMPARISON")
        self.assertIn("OPS-AGENT BENCHMARK COMPARISON", agent)
        self.assertEqual(self.cells(agent, "Total Time"), ["2.0s", "3.0s"])
        self.assertIn("Winner (fastest total): a (2.0s)", agent)
        self.assertIn("c: +1.0s slower (50%)", agent)
        self.assertEqual(self.cells(doc, "Total Time"), ["9.0s"])
        self.assertIn("Winner (fastest total): b (9.0s)", doc)

    def test_later_runs_are_excluded(self):
        out = self.compare(make_run("a", make_turn(1, 2.0), make_turn(1, 99.0, run=2), make_turn(2, 99.0, run=3)))
        self.assertEqual(self.cells(out, "Total Time"), ["2.0s"])
        self.assertNotIn("99.0", out)
        self.assertNotIn("Turn 2", out)

    def test_later_runs_do_not_complete_a_run(self):
        out = self.compare(
            make_run("partial", make_turn(1, 1.0), make_turn(2, 1.0, run=2)),
            make_run("full", make_turn(1, 5.0), make_turn(2, 5.0)),
        )
        self.assertIn("Winner (fastest total): full (10.0s)", out)
        self.assertIn("partial: incomplete (1/2 turns)", out)

    def test_missing_file_is_skipped(self):
        out = self.compare(make_run("a", make_turn(1)), extra_files=["/nonexistent/x.json"])
        self.assertIn("Warning: /nonexistent/x.json not found, skipping", out)
        self.assertIn("Winner (fastest total): a (2.0s)", out)

    def test_only_missing_files(self):
        self.assertIn("No result files to compare.", self.compare(extra_files=["/nonexistent/x.json"]))


class UnusableTurnTests(CompareTestCase):
    def test_error_turn_shows_dashes_and_is_not_counted(self):
        # The stray timings of a failed turn must not count either.
        out = self.compare(make_run("a", make_turn(1), make_turn(2, 50.0, gen_tps=99.0, error="timeout")))
        self.assertEqual(self.cells(out, "Turn 2  Prefill"), ["-"])
        self.assertEqual(self.cells(out, "Gen", 1), ["-"])
        self.assertEqual(self.cells(out, "Total", 1), ["-"])
        self.assertEqual(self.cells(out, "Total Time"), ["2.0s"])
        self.assertEqual(self.cells(out, "Avg Gen tok/s"), ["15.0"])

    def test_unusable_values_show_dashes_and_are_not_counted(self):
        for bad in (None, True, float("nan"), float("inf"), float("-inf"), "1.0", [1], 10 ** 400):
            with self.subTest(bad=str(bad)[:10]):
                broken = make_turn(2, bad, ttft=bad, gen_time=bad, gen_tps=bad)
                out = self.compare(make_run("a", make_turn(1), broken))
                self.assertEqual(self.cells(out, "Turn 2  Prefill"), ["-"])
                self.assertEqual(self.cells(out, "Gen", 1), ["-"])
                self.assertEqual(self.cells(out, "Total", 1), ["-"])
                self.assertEqual(self.cells(out, "Total Prefill"), ["0.5s"])
                self.assertEqual(self.cells(out, "Total Gen"), ["1.5s"])
                self.assertEqual(self.cells(out, "Total Time"), ["2.0s"])
                self.assertEqual(self.cells(out, "Avg Gen tok/s"), ["15.0"])

    def test_one_unusable_value_keeps_the_other_values_of_the_turn(self):
        out = self.compare(make_run("a", make_turn(1, ttft=None)))
        self.assertEqual(self.cells(out, "Turn 1  Prefill"), ["-"])
        self.assertEqual(self.cells(out, "Total"), ["2.00s"])
        self.assertEqual(self.cells(out, "Total Prefill"), ["-"])
        self.assertEqual(self.cells(out, "Total Time"), ["2.0s"])

    def test_entry_without_turn_number_does_not_crash(self):
        out = self.compare(make_run("a", {"error": "connection refused"}, make_turn(1)))
        self.assertEqual(self.cells(out, "Turn 1  Prefill"), ["0.50s"])
        self.assertIn("Winner (fastest total): a (2.0s)", out)

    def test_entry_with_bad_turn_number_gets_no_row(self):
        for bad in (None, "2", 2.5, True):
            with self.subTest(bad=bad):
                out = self.compare(make_run("a", make_turn(bad, 7.0, error="x"), make_turn(1)))
                self.assertEqual(self.cells(out, "Total"), ["2.00s"])
                self.assertNotIn("Turn 2", out)


class WinnerTests(CompareTestCase):
    def test_incomplete_run_does_not_win(self):
        out = self.compare(
            make_run("partial", make_turn(1, 1.0), {"turn": 2, "error": "timeout"}),
            make_run("full", make_turn(1, 5.0), make_turn(2, 5.0)),
            make_run("slow", make_turn(1, 6.0), make_turn(2, 9.0)),
        )
        self.assertIn("Winner (fastest total): full (10.0s)", out)
        self.assertIn("partial: incomplete (1/2 turns)", out)
        self.assertIn("slow: +5.0s slower (50%)", out)

    def test_run_that_stopped_early_is_incomplete(self):
        out = self.compare(make_run("short", make_turn(1)), make_run("full", make_turn(1), make_turn(2)))
        self.assertIn("Winner (fastest total): full (4.0s)", out)
        self.assertIn("short: incomplete (1/2 turns)", out)

    def test_failed_run_is_incomplete(self):
        out = self.compare(make_run("dead", {"turn": 1, "error": "x"}), make_run("ok", make_turn(1)))
        self.assertEqual(self.cells(out, "Total Time"), ["-", "2.0s"])
        self.assertIn("Winner (fastest total): ok (2.0s)", out)
        self.assertIn("dead: incomplete (0/1 turns)", out)

    def test_no_run_completed_a_turn(self):
        out = self.compare(
            make_run("a", {"turn": 1, "error": "x"}), make_run("b", make_turn(1, None)), make_run("c"),
        )
        self.assertIn("No winner: no run completed a turn.", out)
        self.assertNotIn("inf", out)
        self.assertNotIn("Winner (", out)

    def test_zero_second_winner(self):
        out = self.compare(make_run("zero", make_turn(1, 0.0)), make_run("slow", make_turn(1, 3.0)))
        self.assertIn("Winner (fastest total): zero (0.0s)", out)
        self.assertEqual(out.splitlines()[-1], "  slow: +3.0s slower")


if __name__ == "__main__":
    unittest.main()
