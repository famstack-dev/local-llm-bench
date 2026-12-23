"""Characterization tests for the benchmark core: slugs, backends, tables, compare, CLI.

They pin today's behavior offline, so refactors can prove they change nothing.
Nothing here calls a live LLM server: HTTP is replaced by fake responses.
"""
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import compare
from lib import backends, output

SYSTEM = {"chip": "Apple M1 Max", "memory_gb": 64, "gpu_cores": 24}


def make_turn(turn, total=2.0, tokens=20, gen_tps=15.0, run=1):
    return {"turn": turn, "run": run, "ttft": 0.5, "gen_time": total - 0.5, "gen_tps": gen_tps,
            "total": total, "output_tokens": tokens, "ctx_tokens_est": 1200}


def make_envelope(label="lbl", scenario="ops-agent", backend="ollama", results=None):
    return {"meta": {"label": label, "scenario": scenario, "backend": backend, "system": SYSTEM},
            "results": results if results is not None else [make_turn(1), make_turn(2)]}


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f)


class FakeResponse:
    """Iterates over byte lines like an HTTP response body."""

    def __init__(self, lines):
        self.lines = [ln.encode() if isinstance(ln, str) else ln for ln in lines]

    def __iter__(self):
        return iter(self.lines)


def sse(content):
    return "data: " + json.dumps({"choices": [{"delta": {"content": content}}]}) + "\n"


class SlugTests(unittest.TestCase):
    def test_model_slug_strips_org_and_colon(self):
        self.assertEqual(output.make_model_slug("qwen3.5:35b-a3b"), "qwen3.5-35b-a3b")
        self.assertEqual(output.make_model_slug("mlx-community/Qwen3.5-35B-A3B"), "qwen3.5-35b-a3b")

    def test_model_slug_strips_one_packaging_suffix(self):
        self.assertEqual(output.make_model_slug("lmstudio-community/Llama-3.1-8B-GGUF"), "llama-3.1-8b")
        self.assertEqual(output.make_model_slug("model-4bit-fp16"), "model-4bit")
        self.assertEqual(output.make_model_slug("Foo-MLX"), "foo")

    def test_chip_slug_full_and_partial(self):
        self.assertEqual(output.make_chip_slug(SYSTEM), "m1-max-64gb-24gpu")
        self.assertEqual(output.make_chip_slug({"chip": "Apple M4"}), "m4")
        self.assertEqual(output.make_chip_slug({}), "unknown")

    def test_result_path_without_and_with_config(self):
        with mock.patch.object(output, "_get_ollama_env", return_value=None):
            path = output.make_result_path("/s", "qwen3.5:35b", "ops-agent", "ollama", SYSTEM)
        self.assertEqual(path, "/s/results/qwen3.5-35b/ops-agent/m1-max-64gb-24gpu_ollama.json")
        env = {"OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q4_0"}
        with mock.patch.object(output, "_get_ollama_env", side_effect=env.get):
            path = output.make_result_path("/s", "m", "sc", "ollama", SYSTEM)
        self.assertTrue(path.endswith("m1-max-64gb-24gpu_ollama_fa-kvq40.json"))


class OutputFileTests(unittest.TestCase):
    def test_markdown_empty_when_all_errors_or_none(self):
        self.assertEqual(output.results_to_markdown({}, [], SYSTEM), "")
        self.assertEqual(output.results_to_markdown({}, [{"error": "x"}], SYSTEM), "")

    def test_markdown_content(self):
        meta = {"backend": "ollama", "scenario": "ops-agent",
                "model_info": {"name": "llama", "parameter_size": "8B", "quantization": "Q4"}}
        md = output.results_to_markdown(meta, [make_turn(1), {"error": "boom"}], SYSTEM)
        self.assertIn("# Apple M1 Max / 64GB / 24 GPU cores", md)
        self.assertIn("**Model:** llama (8B, Q4)", md)
        self.assertIn("**Scenario:** ops-agent (conversation)", md)
        self.assertIn("| 1 | 1,200 | 0.50s | 1.50s | 15.0 | **10.0** | 2.00s | 20 |", md)
        self.assertIn("**Total time:** 2.0s", md)
        self.assertTrue(md.endswith("\n"))

    def test_save_and_load_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(output, "get_system_info", return_value=SYSTEM):
            path = os.path.join(tmp, "r.json")
            self.assertEqual(output.save_results(path, {"label": "a"}, [make_turn(1)]), path)
            loaded = output.load_results(path)
            self.assertEqual(loaded["meta"]["label"], "a")
            self.assertEqual(loaded["meta"]["system"], SYSTEM)
            self.assertIn("timestamp", loaded["meta"])
            self.assertEqual(len(loaded["results"]), 1)
            self.assertTrue(os.path.exists(os.path.join(tmp, "r.md")))

    def test_save_skips_markdown_without_valid_results(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(output, "get_system_info", return_value=SYSTEM):
            output.save_results(os.path.join(tmp, "e.json"), {}, [{"error": "x"}])
            self.assertFalse(os.path.exists(os.path.join(tmp, "e.md")))

    def test_load_wraps_legacy_array(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "legacy.json")
            write_json(path, [make_turn(1)])
            loaded = output.load_results(path)
        self.assertEqual(loaded["meta"], {"label": path})
        self.assertEqual(len(loaded["results"]), 1)


class BackendSelectionTests(unittest.TestCase):
    def test_get_backend_maps_names(self):
        self.assertIs(backends.get_backend("ollama"), backends.stream_ollama)
        for name in ("lmstudio", "llama-server", "mlx-openai-server"):
            self.assertIs(backends.get_backend(name), backends.stream_openai)
        self.assertIs(backends.get_backend("minimax"), backends.stream_minimax)
        self.assertIs(backends.get_backend("openai"), backends.stream_openai_compat)

    def test_get_backend_unknown_raises(self):
        with self.assertRaisesRegex(ValueError, "Unknown backend: nope"):
            backends.get_backend("nope")

    def test_format_from_backend_type(self):
        self.assertEqual(backends.detect_model_format("ollama", None, "x"), "gguf")
        self.assertEqual(backends.detect_model_format("llama-server", None, "x"), "gguf")
        self.assertEqual(backends.detect_model_format("mlx-openai-server", None, "x"), "mlx")

    def test_format_from_label(self):
        self.assertEqual(backends.detect_model_format("lmstudio", "oMLX", "x"), "mlx")
        self.assertEqual(backends.detect_model_format("lmstudio", "my-gguf", "x"), "gguf")
        self.assertEqual(backends.detect_model_format("lmstudio", "some-mlx", "x"), "mlx")

    def test_format_from_model_name(self):
        detect = backends.detect_model_format
        self.assertEqual(detect("lmstudio", None, "mlx-community/foo"), "mlx")
        self.assertEqual(detect("lmstudio", None, "lmstudio-community/foo"), "gguf")
        self.assertEqual(detect("lmstudio", None, "qwen/foo"), "gguf")
        self.assertEqual(detect("openai", None, "foo-GGUF"), "gguf")
        self.assertEqual(detect("openai", None, "foo-mlx-4bit"), "mlx")
        self.assertIsNone(detect("openai", None, "plain-model"))


class StreamParsingTests(unittest.TestCase):
    def run_stream(self, func, lines):
        with mock.patch.object(backends.urllib.request, "urlopen", return_value=FakeResponse(lines)):
            return func("http://x", "m", [{"role": "user", "content": "hi"}])

    @mock.patch.dict(os.environ, {"MINIMAX_API_KEY": "offline-test"})
    def test_minimax_temperature_and_context(self):
        official = backends.DEFAULT_URLS["minimax"]
        for base, model, requested, sent, context in (
            (official, "MiniMax-M4", 0, 1.0, 1_000_000),
            (official, "MiniMax-M4", 0.6, 1.0, 1_000_000),
            (official, "MiniMax-M2.5", 0, 0.01, 204800),
            ("http://custom", "MiniMax-M4", 0.6, 0.6, None),
        ):
            with self.subTest(base=base, model=model, requested=requested):
                stream = FakeResponse([sse("ok")])
                with mock.patch.object(backends.urllib.request, "urlopen", return_value=stream) as send:
                    result = backends.get_backend("minimax")(
                        base, model, [{"role": "user", "content": "hi"}], max_tokens=5, temperature=requested,
                    )
                request = send.call_args[0][0]
                payload = json.loads(request.data)
                self.assertEqual(request.full_url, base + "/v1/chat/completions")
                self.assertEqual((payload["model"], payload["temperature"], payload["max_tokens"]), (model, sent, 5))
                self.assertEqual(result["response"], "ok")
                self.assertEqual(backends.get_model_info("minimax", base, model).get("context_window"), context)

    def test_openai_sse_counts_content_deltas(self):
        lines = [": keepalive\n", "\n", sse("Hello"), sse(" world"), sse(""), "data: not-json\n",
                 "data: [DONE]\n", sse("ignored")]
        result = self.run_stream(backends.stream_openai, lines)
        self.assertEqual(result["response"], "Hello world")
        self.assertEqual(result["output_tokens"], 2)
        self.assertNotIn("saw_reasoning", result)

    def test_openai_sse_detects_reasoning(self):
        reasoning = "data: " + json.dumps({"choices": [{"delta": {"reasoning_content": "hmm"}}]}) + "\n"
        result = self.run_stream(backends.stream_openai, [reasoning, sse("a")])
        self.assertTrue(result["saw_reasoning"])
        result = self.run_stream(backends.stream_openai, [sse("<think>x")])
        self.assertTrue(result["saw_reasoning"])

    def test_openai_empty_stream(self):
        result = self.run_stream(backends.stream_openai, [])
        self.assertEqual(result["output_tokens"], 0)
        self.assertEqual(result["gen_tps"], 0)
        self.assertEqual(result["response"], "")

    def test_ollama_ndjson_with_final_stats(self):
        def msg(c):
            return json.dumps({"message": {"content": c}}) + "\n"

        done = json.dumps({"done": True, "prompt_eval_count": 42, "prompt_eval_duration": 3_000_000}) + "\n"
        result = self.run_stream(backends.stream_ollama, [msg("a"), "\n", "garbage\n", msg("b"), done, msg("z")])
        self.assertEqual(result["response"], "ab")
        self.assertEqual(result["output_tokens"], 2)
        self.assertEqual(result["prompt_eval_count"], 42)
        self.assertEqual(result["prompt_eval_duration_ms"], 3.0)

    def test_ollama_without_done_message(self):
        result = self.run_stream(backends.stream_ollama, [json.dumps({"message": {"content": "<think>"}}) + "\n"])
        self.assertIsNone(result["prompt_eval_count"])
        self.assertTrue(result["saw_reasoning"])


def load_results_table():
    spec = importlib.util.spec_from_file_location("results_table", os.path.join(ROOT, "results-table.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ResultsTableTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.table = load_results_table()
        self.table.RESULTS_DIR = self.tmp.name

    def put(self, *parts, data):
        write_json(os.path.join(self.tmp.name, *parts), data)

    def test_scan_summarizes_valid_results(self):
        self.put("m1", "ops-agent", "a.json", data=make_envelope(
            results=[make_turn(1), make_turn(2, total=4, tokens=40)]))
        data, entries = self.table.scan_results()
        key = "Apple M1 Max (64GB, 24 GPU) / ollama"
        summary = data["m1"][key]["ops-agent"]
        self.assertEqual(
            {k: summary[k] for k in ("avg_gen_tps", "avg_eff_tps", "total_time")},
            {"avg_gen_tps": 15.0, "avg_eff_tps": 10.0, "total_time": 6.0})
        self.assertEqual(entries, [("m1", "ops-agent", summary)])

    def test_scan_skips_bad_files(self):
        self.put("m1", "ops-agent", "legacy.json", data=[make_turn(1)])
        self.put("m1", "ops-agent", "errors.json", data=make_envelope(results=[{"error": "x"}]))
        self.put("m1", "ops-agent", "notes.txt", data="x")
        with open(os.path.join(self.tmp.name, "m1", "ops-agent", "broken.json"), "w") as f:
            f.write("{")
        with open(os.path.join(self.tmp.name, "stray.md"), "w") as f:
            f.write("x")
        self.assertEqual(self.table.scan_results(), ({}, []))

    def test_generate_table(self):
        self.put("m1", "ops-agent", "a.json", data=make_envelope())
        self.put("m1", "doc-summary", "a.json", data=make_envelope(scenario="doc-summary"))
        md = self.table.generate_table(self.table.scan_results()[0])
        self.assertIn("## Results Overview", md)
        self.assertIn("### m1", md)
        self.assertIn("| Hardware | ops-agent | doc-summary |", md)
        self.assertIn("| Apple M1 Max (64GB, 24 GPU) / ollama | **10.0** (15.0) | **10.0** (15.0) |", md)
        self.assertIn("| Apple M1 Max (32GB, 24 GPU) | Partial data |", md)
        self.assertIn("| Apple M4 Pro (24GB, 20 GPU) | **Needs data** |", md)

    def test_format_cell_blank_when_missing(self):
        self.assertEqual(self.table.format_cell(None), " ")


class CompareTests(unittest.TestCase):
    def run_compare(self, files):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            compare.compare(files)
        return buf.getvalue()

    def test_compare_two_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            fast, slow = os.path.join(tmp, "fast.json"), os.path.join(tmp, "slow.json")
            write_json(fast, make_envelope(label="fast", results=[make_turn(1, total=2.0)]))
            write_json(slow, make_envelope(label="slow", results=[make_turn(1, total=3.0, gen_tps=10.0)]))
            out = self.run_compare([fast, slow])
        self.assertIn("OPS-AGENT BENCHMARK COMPARISON", out)
        self.assertIn("Turn 1  Prefill", out)
        self.assertIn("2.00s", out)
        self.assertIn("3.00s", out)
        self.assertIn("Winner (fastest total): fast (2.0s)", out)
        self.assertIn("slow: +1.0s slower (50%)", out)

    def test_compare_no_files_or_missing(self):
        self.assertEqual(self.run_compare([]).strip(), "No result files to compare.")
        out = self.run_compare(["/nonexistent/x.json"])
        self.assertIn("Warning: /nonexistent/x.json not found, skipping", out)
        self.assertIn("No result files to compare.", out)

    def test_compare_groups_by_scenario_and_ignores_later_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = os.path.join(tmp, "a.json"), os.path.join(tmp, "b.json")
            write_json(a, make_envelope(results=[make_turn(1), make_turn(1, total=99.0, run=2)]))
            write_json(b, make_envelope(scenario="doc-summary"))
            out = self.run_compare([a, b])
        self.assertIn("OPS-AGENT BENCHMARK COMPARISON", out)
        self.assertIn("DOC-SUMMARY BENCHMARK COMPARISON", out)
        self.assertNotIn("99.00s", out)


class BenchCliTests(unittest.TestCase):
    def run_bench(self, *args):
        return subprocess.run([sys.executable, os.path.join(ROOT, "bench.py"), *args],
                              check=False, capture_output=True, text=True, timeout=30)

    def test_help_lists_options(self):
        proc = self.run_bench("--help")
        self.assertEqual(proc.returncode, 0)
        for flag in ("--scenario", "--backend", "--model", "--runs", "--cold", "--check"):
            self.assertIn(flag, proc.stdout)

    def test_invalid_backend_rejected(self):
        proc = self.run_bench("--backend", "bogus")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("invalid choice", proc.stderr)


class TestScriptTests(unittest.TestCase):
    def test_runner_script_runs_unittest_discover(self):
        path = os.path.join(ROOT, "scripts", "test")
        self.assertTrue(os.access(path, os.X_OK))
        with open(path, encoding="utf-8") as handle:
            self.assertIn("python3 -m unittest discover -s tests -v", handle.read())


if __name__ == "__main__":
    unittest.main()
