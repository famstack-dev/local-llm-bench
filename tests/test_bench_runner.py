"""Unit tests for the modules split out of bench.py: scenario, runner, preflight and helpers.

Nothing here calls a live LLM server: streams, HTTP and subprocesses are replaced by fakes.
"""
import contextlib
import io
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from lib import cli, preflight, responses, runner, scenario, thinking, tuning, vision


def quiet():
    """Silence stdout and stderr of the code under test."""
    stack = contextlib.ExitStack()
    stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
    stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
    return stack


def make_metrics(tokens=10, response="answer", **extra):
    metrics = {"ttft": 0.5, "gen_time": 1.0, "gen_tps": 10.04, "total": 1.5,
               "output_tokens": tokens, "response": response}
    metrics.update(extra)
    return metrics


def make_scenario(mode="conversation", turns=None):
    return {"name": "demo", "system_prompt": "s" * 40, "mode": mode, "max_tokens": 10,
            "turns": turns or [{"user": "u" * 40}, {"user": "v" * 40, "tool": "ls", "tool_result": "r" * 10}]}


class ScenarioTests(unittest.TestCase):
    def test_conversation_estimate_accumulates_every_turn(self):
        est, out = scenario.estimate_max_context(make_scenario())
        # 40 system + (40 + 10 reply*4) + (40 + 10 + 50 + 10 reply*4) chars, divided by 4
        self.assertEqual((est, out), ((40 + 80 + 140) // 4, 10))

    def test_single_shot_estimate_takes_largest_turn(self):
        est, _ = scenario.estimate_max_context(make_scenario(mode="single-shot"))
        self.assertEqual(est, (40 + 100) // 4)

    def test_single_shot_without_turns_counts_only_the_system_prompt(self):
        sc = make_scenario(mode="single-shot")
        sc["turns"] = []
        self.assertEqual(scenario.estimate_max_context(sc)[0], 10)

    def test_find_all_scenarios_splits_vision_from_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "scenarios"))
            for name in ("b.json", "a.json", "vision-x.json", "notes.txt"):
                open(os.path.join(tmp, "scenarios", name), "w").close()
            text = [os.path.basename(p) for p in scenario.find_all_scenarios(tmp)]
            vis = [os.path.basename(p) for p in scenario.find_all_scenarios(tmp, vision=True)]
            self.assertEqual(scenario.find_all_scenarios(os.path.join(tmp, "none")), [])
        self.assertEqual(text, ["a.json", "b.json"])
        self.assertEqual(vis, ["vision-x.json"])

    def test_load_scenario_adds_absolute_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.json")
            with open(path, "w") as f:
                json.dump({"name": "n"}, f)
            self.assertEqual(scenario.load_scenario(path)["_path"], os.path.abspath(path))

    def test_load_scenario_missing_file_lists_available_and_exits(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            scenario.load_scenario("/nonexistent/s.json")
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("Scenario file not found", err.getvalue())
        self.assertIn("Available scenarios in scenarios/", err.getvalue())

    def test_load_scenario_invalid_json_exits(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bad.json")
            with open(path, "w") as f:
                f.write("{")
            with quiet(), self.assertRaises(SystemExit):
                scenario.load_scenario(path)


class RunnerTests(unittest.TestCase):
    def test_message_chars_counts_text_and_images(self):
        self.assertEqual(runner.message_chars({"content": "abcd"}), 4)
        multimodal = vision.build_vision_message("abc", "data:x")
        self.assertEqual(runner.message_chars(multimodal), 3 + runner.IMAGE_TOKENS_ESTIMATE_CHARS)

    def test_build_result_rounds_and_includes_optional_fields(self):
        metrics = make_metrics(prompt_eval_count=7, prompt_eval_duration_ms=12.345)
        result = runner.build_result(2, 1, 100, 50, metrics, tool="ls")
        self.assertEqual(result["turn"], 2)
        self.assertEqual(result["gen_tps"], 10.0)
        self.assertEqual(result["tool"], "ls")
        self.assertEqual(result["prompt_eval_count"], 7)
        self.assertEqual(result["prompt_eval_duration_ms"], 12.3)

    def test_build_result_omits_missing_optional_fields(self):
        result = runner.build_result(1, 1, 1, 1, make_metrics())
        for key in ("tool", "prompt_eval_count", "prompt_eval_duration_ms"):
            self.assertNotIn(key, result)

    def test_resolve_image_prefers_file_next_to_scenario(self):
        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, "pic.png"), "w").close()
            sc = {"_path": os.path.join(tmp, "s.json")}
            self.assertEqual(runner.resolve_image_path(sc, "pic.png"), os.path.join(tmp, "pic.png"))
            self.assertEqual(runner.resolve_image_path(sc, "gone.png"),
                             os.path.join(scenario.REPO_ROOT, "scenarios", "gone.png"))

    def test_conversation_mode_accumulates_history(self):
        seen = []

        def stream(url, model, messages, **kw):
            seen.append([m["content"] for m in messages])
            return make_metrics(response=f"r{len(seen)}")

        with quiet():
            results = runner.run_scenario(make_scenario(), stream, "http://x", "m")
        self.assertEqual([len(m) for m in seen], [2, 6])
        self.assertEqual(seen[1][2], "r1")
        self.assertEqual([r["turn"] for r in results], [1, 2])
        self.assertEqual(results[1]["tool"], "ls")
        self.assertEqual(results[0]["_response"], "r1")

    def test_single_shot_mode_resets_history(self):
        sizes = []

        def stream(url, model, messages, **kw):
            sizes.append(len(messages))
            return make_metrics()

        with quiet():
            runner.run_scenario(make_scenario(mode="single-shot"), stream, "http://x", "m")
        self.assertEqual(sizes, [2, 4])

    def test_runs_repeat_with_fresh_history(self):
        calls = []

        def stream(url, model, messages, **kw):
            calls.append(len(messages))
            return make_metrics()

        with quiet():
            results = runner.run_scenario(make_scenario(), stream, "http://x", "m", runs=2)
        self.assertEqual(calls, [2, 6, 2, 6])
        self.assertEqual([r["run"] for r in results], [1, 1, 2, 2])

    def test_zero_output_tokens_exits(self):
        with quiet(), self.assertRaises(SystemExit) as ctx:
            runner.run_scenario(make_scenario(), lambda *a, **k: make_metrics(tokens=0), "http://x", "m")
        self.assertEqual(ctx.exception.code, 1)

    def test_stream_error_aborts_with_message(self):
        def stream(*a, **k):
            raise RuntimeError("boom")

        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            runner.run_scenario(make_scenario(), stream, "http://x", "m")
        self.assertIn("Benchmark aborted at turn 1", out.getvalue())
        self.assertIn("Error: boom", out.getvalue())


class PreflightTests(unittest.TestCase):
    def test_minimax_requires_api_key(self):
        with mock.patch.dict(os.environ, {"MINIMAX_API_KEY": ""}), quiet(), self.assertRaises(SystemExit):
            preflight.check_backend("minimax", "http://x", "m")
        with mock.patch.dict(os.environ, {"MINIMAX_API_KEY": "k"}):
            self.assertIsNone(preflight.check_backend("minimax", "http://x", "m"))

    def test_unreachable_backend_prints_install_hint(self):
        err = io.StringIO()
        with mock.patch("urllib.request.urlopen", side_effect=OSError("down")), \
                contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            preflight.check_backend("ollama", "http://x", "m")
        self.assertIn("Ollama is not running at http://x", err.getvalue())

    def test_ollama_matches_base_name_and_rejects_unknown(self):
        body = json.dumps({"models": [{"name": "llama3.1:latest"}]}).encode()
        preflight._check_ollama_model(body, "llama3.1:8b")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            preflight._check_ollama_model(body, "qwen:1b")
        self.assertIn("llama3.1:latest", err.getvalue())
        self.assertIn("ollama pull qwen:1b", err.getvalue())

    def test_lmstudio_accepts_loaded_model_and_rejects_others(self):
        body = json.dumps({"data": [{"id": "a"}]}).encode()
        preflight._check_lmstudio_model(body, "a")
        preflight._check_lmstudio_model(json.dumps({"data": []}).encode(), "z")
        with quiet(), self.assertRaises(SystemExit):
            preflight._check_lmstudio_model(body, "z")

    def test_unparseable_model_list_is_ignored(self):
        preflight._check_ollama_model(b"not json", "m")
        preflight._check_lmstudio_model(b"not json", "m")

    def test_context_check_passes_with_output(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            preflight.check_context_size(lambda *a, **k: make_metrics(), "http://x", "m", "ollama", 100)
        self.assertIn("ok.", out.getvalue())

    def test_context_check_exits_on_empty_output_and_context_errors(self):
        with quiet(), self.assertRaises(SystemExit):
            preflight.check_context_size(lambda *a, **k: make_metrics(tokens=0), "u", "m", "ollama", 100)

        def too_long(*a, **k):
            raise RuntimeError("prompt too long")

        with quiet(), self.assertRaises(SystemExit):
            preflight.check_context_size(too_long, "u", "m", "ollama", 100)

    def test_context_check_skips_on_unrelated_error(self):
        def down(*a, **k):
            raise RuntimeError("connection refused")

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            preflight.check_context_size(down, "u", "m", "ollama", 100)
        self.assertIn("skipped (connection refused)", out.getvalue())

    def test_warm_up_returns_seconds_and_exits_on_failure(self):
        with quiet():
            self.assertGreaterEqual(preflight.warm_up(lambda *a, **k: make_metrics(), "u", "m", "ollama"), 0)

        def down(*a, **k):
            raise RuntimeError("no model")

        with quiet(), self.assertRaises(SystemExit):
            preflight.warm_up(down, "u", "m", "ollama")


class HelperModuleTests(unittest.TestCase):
    def test_save_responses_writes_markdown_and_strips_private_fields(self):
        results = [{"turn": 1, "run": 1, "output_tokens": 5, "gen_tps": 9.0, "total": 2.0,
                    "_response": "hello", "_user": "hi"}, {"turn": 2, "_user": "no response"}]
        sc = make_scenario(turns=[{"user": "hi", "image": "p.png", "expected": {"a": 1}}, {"user": "x"}])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "r.md")
            responses.save_responses(path, sc, results, "lbl", "mod", "ollama")
            with open(path) as f:
                text = f.read()
        self.assertIn("# demo — mod via ollama", text)
        self.assertIn("**Document:** `p.png`", text)
        self.assertIn('"a": 1', text)
        self.assertIn("**Assistant** (5 tokens, 9.0 tok/s, 2.0s total):\n\nhello", text)
        self.assertNotIn("Turn 2", text)
        self.assertNotIn("_response", results[0])

    def test_cleanup_saved_files_removes_and_clears(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.json")
            open(path, "w").close()
            responses.SAVED_FILES[:] = [path, os.path.join(tmp, "missing")]
            with quiet():
                responses.cleanup_saved_files()
            self.assertFalse(os.path.exists(path))
        self.assertEqual(responses.SAVED_FILES, [])

    def test_thinking_patch_and_restore_roundtrip(self):
        original = "head\n" + thinking.THINK_ON_TAIL + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "chat_template.jinja")
            with open(path, "w") as f:
                f.write(original)
            with quiet():
                backup = thinking.disable_thinking(path)
                self.assertIsNone(thinking.disable_thinking(path))  # already off
                with open(path) as f:
                    self.assertIn(thinking.THINK_OFF_TAIL, f.read())
                thinking.restore_thinking(path, backup)
            with open(path) as f:
                self.assertEqual(f.read(), original)
            self.assertFalse(os.path.exists(backup))

    def test_find_chat_template_unknown_backend_is_none(self):
        self.assertIsNone(thinking.find_chat_template("ollama", "m"))

    def test_vision_message_and_mime_type(self):
        msg = vision.build_vision_message("t", "data:u")
        self.assertEqual(msg["content"][1]["image_url"]["url"], "data:u")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.jpg")
            with open(path, "wb") as f:
                f.write(b"abc")
            self.assertEqual(vision.load_image_as_base64(path), "data:image/jpeg;base64,YWJj")

    def test_parser_defaults_and_flags(self):
        args = cli.build_parser().parse_args(["--model", "m", "--runs", "2", "--cold"])
        self.assertEqual((args.backend, args.model, args.runs, args.cold), ("ollama", "m", 2, True))
        self.assertIsNone(args.scenario)

    def test_tuning_flags_do_nothing_when_unset(self):
        args = SimpleNamespace(stock=False, flash_attention=False, kv_cache=None)
        with mock.patch("subprocess.run") as run:
            tuning.apply_ollama_flags(args)
        run.assert_not_called()

    def test_tuning_sets_flags_and_restarts_ollama(self):
        args = SimpleNamespace(stock=False, flash_attention=True, kv_cache="q8_0")
        with mock.patch("subprocess.run") as run, mock.patch("time.sleep"), \
                mock.patch.dict(os.environ, {}, clear=False), quiet():
            tuning.apply_ollama_flags(args)
        commands = [c.args[0] for c in run.call_args_list]
        self.assertIn(["launchctl", "setenv", "OLLAMA_FLASH_ATTENTION", "1"], commands)
        self.assertIn(["launchctl", "setenv", "OLLAMA_KV_CACHE_TYPE", "q8_0"], commands)
        self.assertEqual(commands[-1], ["brew", "services", "restart", "ollama"])


if __name__ == "__main__":
    unittest.main()


class StockFlagsTests(unittest.TestCase):
    def test_stock_clears_set_flags_and_restarts_once(self):
        args = SimpleNamespace(stock=True, flash_attention=False, kv_cache=None)
        with quiet(), mock.patch.object(tuning, "_get_ollama_env", return_value="1"), \
                mock.patch.object(tuning.subprocess, "run") as run, \
                mock.patch.object(tuning.time, "sleep"):
            tuning.apply_ollama_flags(args)
        commands = [call.args[0][:2] for call in run.call_args_list]
        self.assertEqual(commands.count(["brew", "services"]), 1)
        self.assertIn(["launchctl", "unsetenv"], commands)

    def test_stock_with_nothing_set_does_not_restart(self):
        args = SimpleNamespace(stock=True, flash_attention=False, kv_cache=None)
        with quiet(), mock.patch.object(tuning, "_get_ollama_env", return_value=None), \
                mock.patch.object(tuning.subprocess, "run") as run:
            tuning.apply_ollama_flags(args)
        run.assert_not_called()
