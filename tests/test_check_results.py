"""Tests for scripts/check_results.py, the committed result JSON validator."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_results  # noqa: E402


def valid_payload(scenario="ops-agent"):
    return {
        "meta": {
            "scenario": scenario,
            "backend": "ollama",
            "model_info": {"name": "llama3.1:8b"},
        },
        "results": [{"turn": 1, "total": 1.25, "output_tokens": 42}],
    }


def write_json(root, rel, payload):
    path = pathlib.Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    text = payload if isinstance(payload, str) else json.dumps(payload)
    path.write_text(text, encoding="utf-8")
    return path


class CheckResultsTest(unittest.TestCase):
    def test_committed_repository_results_pass(self):
        self.assertEqual(check_results.check_dir(ROOT / "results"), [])

    def test_valid_and_error_turn_file_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = valid_payload()
            payload["results"].append({"turn": 2, "error": "timeout"})
            write_json(tmp, "m1/ops-agent/chip_ollama.json", payload)
            self.assertEqual(check_results.check_dir(tmp), [])

    def test_rejects_bad_layout_and_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_json(tmp, "top.json", valid_payload())
            write_json(tmp, "m1/ops-agent/broken.json", "{not valid json")
            write_json(tmp, "m1/ops-agent/nan.json", '{"meta": {}, "results": [{"ttft": NaN}]}')
            huge = valid_payload()
            huge["results"][0]["output_tokens"] = 10**400
            write_json(tmp, "m1/ops-agent/huge.json", huge)
            problems = check_results.check_dir(tmp)
            self.assertTrue(any("expected layout" in p for p in problems), problems)
            self.assertTrue(any("broken.json: invalid JSON" in p for p in problems), problems)
            self.assertTrue(any("nan.json: invalid JSON" in p for p in problems), problems)
            self.assertFalse(any("huge.json" in p for p in problems), problems)

    def test_rejects_scenario_mismatch_and_missing_meta(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = valid_payload(scenario="doc-summary")
            bad["meta"]["backend"] = ""
            bad["meta"]["model_info"] = {}
            write_json(tmp, "m1/ops-agent/mismatch.json", bad)
            problems = check_results.check_dir(tmp)
            self.assertTrue(any("does not match folder" in p for p in problems), problems)
            self.assertTrue(any("meta.backend" in p for p in problems), problems)
            self.assertTrue(any("meta.model_info.name" in p for p in problems), problems)

    def test_rejects_empty_results_and_bad_turn_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = valid_payload()
            empty["results"] = []
            write_json(tmp, "m1/ops-agent/empty.json", empty)

            bad_turns = valid_payload()
            bad_turns["results"] = [
                {"turn": 1, "total": True, "output_tokens": -1},
                {"turn": 2, "total": 0, "output_tokens": False},
            ]
            write_json(tmp, "m1/ops-agent/bad_turns.json", bad_turns)

            problems = check_results.check_dir(tmp)
            self.assertTrue(any("non-empty JSON list" in p for p in problems), problems)
            self.assertTrue(any("results[1].total" in p for p in problems), problems)
            self.assertTrue(any("results[1].output_tokens" in p for p in problems), problems)
            self.assertTrue(any("results[2].total" in p for p in problems), problems)
            self.assertTrue(any("results[2].output_tokens" in p for p in problems), problems)

    def test_cli_exits_nonzero_on_invalid_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_json(tmp, "m1/ops-agent/bad.json", "{")
            done = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "check_results.py"), tmp],
                capture_output=True, text=True,
            )
            self.assertEqual(done.returncode, 1)
            self.assertIn("invalid JSON", done.stderr)

    def test_script_is_executable_and_runs_in_lint(self):
        script = ROOT / "scripts" / "check_results.py"
        self.assertTrue(os.access(script, os.X_OK))
        lint_text = (ROOT / "scripts" / "lint").read_text(encoding="utf-8")
        self.assertIn("check_results.py", lint_text)


if __name__ == "__main__":
    unittest.main()
