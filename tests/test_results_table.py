"""
Tests for results-table.py: the bar charts and the plausibility check.

Each test copies the script next to a temporary results/ folder, because the
script reads results/ beside itself. That keeps the tests off the real
results and runs the script the way a contributor does: as a process.

Run with:  python3 -m unittest
"""

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "results-table.py")
BAR = "█"
HEADING = "ops-agent effective tok/s — higher is better"


def turn(gen_tps, output_tokens=100, total=2.0):
    return {"turn": 1, "gen_tps": gen_tps, "output_tokens": output_tokens, "total": total}


def envelope(chip="Apple M3 Max", gpu=40, backend="lmstudio", fmt="mlx", turns=None):
    system = {"chip": chip, "memory_gb": 64}
    if gpu is not None:
        system["gpu_cores"] = gpu
    meta = {"backend": backend, "model_info": {"format": fmt}, "system": system}
    return {"meta": meta, "results": turns if turns is not None else [turn(50.0)]}


class ResultsTableCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        shutil.copy(SCRIPT, os.path.join(self.root, "results-table.py"))

    def add(self, model, scenario, name, env):
        folder = os.path.join(self.root, "results", model, scenario)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "w") as f:
            json.dump(env, f)

    def run_script(self, *args, flags=()):
        return subprocess.run(
            [sys.executable, *flags, os.path.join(self.root, "results-table.py"), *args],
            capture_output=True, text=True,
        )

    def chart_lines(self, proc):
        return proc.stdout.rstrip("\n").split("\n")


class ChartTests(ResultsTableCase):
    def test_ac1_chart_form_sorted_high_to_low_with_36_block_longest_bar(self):
        # 100 tok/s: 200 tokens in 2 s; 50 tok/s: 100 tokens in 2 s.
        self.add("m", "ops-agent", "a.json", envelope("Apple M3 Max", 40, "omlx", turns=[turn(90, 200, 2.0)]))
        self.add("m", "ops-agent", "b.json", envelope("Apple M1 Max", 24, "lmstudio", turns=[turn(50, 100, 2.0)]))
        proc = self.run_script("--chart", "m")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = self.chart_lines(proc)
        self.assertEqual(lines[0], HEADING)
        self.assertEqual(lines[1], "")
        self.assertEqual(lines[2], "M3 Max 40GPU │ oMLX MLX       " + BAR * 36 + " 100.0")
        self.assertEqual(lines[3], "M1 Max 24GPU │ LM Studio MLX  " + BAR * 18 + " 50.0")
        self.assertEqual(len(lines), 4)

    def test_ac1_value_is_effective_tok_per_s_over_all_turns(self):
        self.add("m", "ops-agent", "a.json", envelope(turns=[turn(80, 100, 1.0), turn(80, 100, 3.0)]))
        out = self.run_script("--chart", "m").stdout
        self.assertTrue(out.rstrip().endswith(" 50.0"), out)

    def test_ac1_default_scenario_is_ops_agent(self):
        self.add("m", "doc-summary", "a.json", envelope(turns=[turn(10, 10, 1.0)]))
        self.add("m", "ops-agent", "a.json", envelope(turns=[turn(70, 70, 1.0)]))
        out = self.run_script("--chart", "m").stdout
        self.assertIn(" 70.0", out)
        self.assertNotIn(" 10.0", out)

    def test_edge_single_result_gets_a_full_bar(self):
        self.add("m", "ops-agent", "a.json", envelope())
        lines = self.chart_lines(self.run_script("--chart", "m"))
        self.assertEqual(len(lines), 3)
        self.assertIn(BAR * 36 + " 50.0", lines[2])
        self.assertNotIn(BAR * 37, lines[2])

    def test_edge_result_without_gpu_cores_prints_no_gpu_count(self):
        self.add("m", "ops-agent", "a.json", envelope(gpu=None))
        line = self.chart_lines(self.run_script("--chart", "m"))[2]
        self.assertTrue(line.startswith("M3 Max │ LM Studio MLX"), line)
        self.assertNotIn("GPU", line)

    def test_edge_small_value_keeps_at_least_one_block(self):
        self.add("m", "ops-agent", "a.json", envelope(turns=[turn(100, 200, 2.0)]))
        self.add("m", "ops-agent", "b.json", envelope("Apple M1", 8, turns=[turn(1, 1, 2.0)]))
        line = self.chart_lines(self.run_script("--chart", "m"))[3]
        self.assertRegex(line, BAR + r" 0\.5$")

    def test_edge_same_chip_and_backend_in_two_formats_gives_two_lines(self):
        self.add("m", "ops-agent", "mlx.json", envelope(fmt="mlx", turns=[turn(80, 80, 1.0)]))
        self.add("m", "ops-agent", "gguf.json", envelope(fmt="gguf", turns=[turn(30, 30, 1.0)]))
        lines = self.chart_lines(self.run_script("--chart", "m"))
        self.assertEqual(len(lines), 4)
        self.assertIn("LM Studio MLX", lines[2])
        self.assertIn("LM Studio GGUF", lines[3])

    def test_edge_equal_values_keep_every_line(self):
        self.add("m", "ops-agent", "a.json", envelope())
        self.add("m", "ops-agent", "b.json", envelope(backend="ollama", fmt="gguf"))
        self.assertEqual(len(self.chart_lines(self.run_script("--chart", "m"))), 4)


class ScenarioTests(ResultsTableCase):
    def test_ac2_scenario_flag_charts_that_scenario(self):
        self.add("m", "ops-agent", "a.json", envelope(turns=[turn(70, 70, 1.0)]))
        self.add("m", "doc-summary", "a.json", envelope(turns=[turn(10, 10, 1.0)]))
        proc = self.run_script("--chart", "m", "--scenario", "doc-summary")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.chart_lines(proc)[0], "doc-summary effective tok/s — higher is better")
        self.assertIn(" 10.0", proc.stdout)

    def test_ac2_unknown_model_exits_1_and_lists_known_models(self):
        self.add("alpha", "ops-agent", "a.json", envelope())
        self.add("beta", "ops-agent", "a.json", envelope())
        proc = self.run_script("--chart", "nope")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "")
        self.assertIn("nope", proc.stderr)
        self.assertIn("alpha", proc.stderr)
        self.assertIn("beta", proc.stderr)

    def test_ac2_unknown_scenario_exits_1_and_lists_known_scenarios(self):
        self.add("m", "ops-agent", "a.json", envelope())
        self.add("m", "doc-summary", "a.json", envelope())
        proc = self.run_script("--chart", "m", "--scenario", "nope")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "")
        self.assertIn("nope", proc.stderr)
        self.assertIn("ops-agent", proc.stderr)
        self.assertIn("doc-summary", proc.stderr)

    def test_edge_scenario_without_results_for_this_model_is_unknown(self):
        self.add("m", "ops-agent", "a.json", envelope())
        self.add("other", "doc-summary", "a.json", envelope())
        proc = self.run_script("--chart", "m", "--scenario", "doc-summary")
        self.assertEqual(proc.returncode, 1)
        known = proc.stderr.split("Known scenarios:")[-1]
        self.assertIn("ops-agent", known)
        self.assertNotIn("doc-summary", known)

    def test_edge_no_results_at_all_exits_1(self):
        os.makedirs(os.path.join(self.root, "results"))
        self.assertEqual(self.run_script("--chart", "m").returncode, 1)


class PlausibilityTests(ResultsTableCase):
    def setUp(self):
        super().setUp()
        self.add("m", "ops-agent", "good.json", envelope(turns=[turn(60, 60, 1.0)]))
        self.add("m", "ops-agent", "broken.json",
                 envelope("Apple M1 Max", 24, "omlx", turns=[turn(60), turn(7570.0, 5, 0.01)]))

    def test_ac3_chart_leaves_out_result_above_1000_tps_and_warns_on_stderr(self):
        proc = self.run_script("--chart", "m")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(self.chart_lines(proc)), 3)
        self.assertNotIn("M1 Max", proc.stdout)
        self.assertIn("broken.json", proc.stderr)
        self.assertNotIn("good.json", proc.stderr)

    def test_ac3_table_leaves_out_result_above_1000_tps_and_warns_on_stderr(self):
        proc = self.run_script()
        self.assertNotIn("Apple M1 Max (64GB, 24 GPU) / omlx", proc.stdout)
        self.assertIn("Apple M3 Max (64GB, 40 GPU) / lmstudio", proc.stdout)
        self.assertIn("broken.json", proc.stderr)

    def test_edge_exactly_1000_tps_is_kept(self):
        self.add("m", "ops-agent", "edge.json", envelope("Apple M2 Pro", 19, turns=[turn(1000.0, 10, 1.0)]))
        proc = self.run_script("--chart", "m")
        self.assertIn("M2 Pro", proc.stdout)
        self.assertNotIn("edge.json", proc.stderr)

    def test_edge_turn_with_an_error_is_not_checked(self):
        bad = {"turn": 2, "error": "timeout", "gen_tps": 9999.0}
        self.add("m", "ops-agent", "err.json", envelope("Apple M2 Pro", 19, turns=[turn(40, 40, 1.0), bad]))
        proc = self.run_script("--chart", "m")
        self.assertIn("M2 Pro", proc.stdout)
        self.assertNotIn("err.json", proc.stderr)

    def test_edge_model_with_only_implausible_results_is_unknown(self):
        self.add("solo", "ops-agent", "x.json", envelope(turns=[turn(5000.0)]))
        proc = self.run_script("--chart", "solo")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("x.json", proc.stderr)


class TableTests(ResultsTableCase):
    def test_ac4_table_without_chart_keeps_its_form(self):
        self.add("m", "ops-agent", "a.json", envelope(turns=[turn(80, 100, 2.0)]))
        out = self.run_script().stdout
        self.assertIn("## Results Overview", out)
        self.assertIn("### m", out)
        self.assertIn("| Hardware | ops-agent |", out)
        self.assertIn("| Apple M3 Max (64GB, 40 GPU) / lmstudio | **50.0** (80.0) |", out)
        self.assertIn("### Hardware we need", out)
        self.assertNotIn(BAR, out)

    def test_edge_table_with_no_results_exits_1(self):
        os.makedirs(os.path.join(self.root, "results"))
        proc = self.run_script()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("No results found", proc.stderr)


class DependencyTests(ResultsTableCase):
    def test_ac5_chart_runs_without_site_packages_and_imports_only_stdlib(self):
        self.add("m", "ops-agent", "a.json", envelope())
        # -I -S: no user site, no site-packages; a third-party import would fail.
        proc = self.run_script("--chart", "m", flags=("-I", "-S"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(HEADING, proc.stdout)
        with open(SCRIPT) as f:
            tree = ast.parse(f.read())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module.split(".")[0])
        self.assertLessEqual(names, {"argparse", "json", "os", "sys"})


if __name__ == "__main__":
    unittest.main()
