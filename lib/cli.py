"""
Command-line options of bench.py.

The options fall into four groups: which backend and model to measure, where
the results go, how Ollama is tuned, and which scenarios run. Each group has
its own function so the parser stays readable.
"""

import argparse

BACKENDS = ["ollama", "lmstudio", "llama-server", "mlx-openai-server", "minimax", "openai"]


def _add_target_options(parser):
    """Backend, URL and model selection."""
    parser.add_argument("--backend", choices=BACKENDS, default="ollama", help="Inference backend (default: ollama)")
    parser.add_argument("--backend-label", default=None,
                        help="Custom backend name for result paths and metadata (e.g. omlx, vllm)")
    parser.add_argument("--base-url", default=None,
                        help="Override backend URL (default: auto from backend)")
    parser.add_argument("--model", default=None,
                        help="Model name/identifier as known by the backend")
    parser.add_argument("--model-label", default=None,
                        help="Normalized model name for result directory (e.g. qwen3.5-35b-a3b). "
                             "Use this to group results from different backends/formats under the same model.")
    parser.add_argument("--format", choices=["gguf", "mlx"], default=None,
                        help="Model packaging format. Auto-detected from backend and model name if not set.")


def _add_result_options(parser):
    """Labels, run count and output path."""
    parser.add_argument("--label", default=None,
                        help="Human-readable label (default: auto-generated from hardware + backend)")
    parser.add_argument("--runs", type=int, default=1,
                        help="Consecutive runs (default: 1). Use 2+ to test warm cache vs cold.")
    parser.add_argument("--cold", action="store_true",
                        help="Skip warm-up request (include model loading time in Turn 1)")
    parser.add_argument("--output", default=None,
                        help="Output JSON path (default: auto-generated). Only used with --scenario.")


def _add_tuning_options(parser):
    """Ollama tuning flags and the chat-template switch for thinking models."""
    parser.add_argument("--flash-attention", action="store_true",
                        help="Enable OLLAMA_FLASH_ATTENTION before running (sets env, restarts Ollama)")
    parser.add_argument("--kv-cache", default=None, metavar="TYPE",
                        help="Set OLLAMA_KV_CACHE_TYPE before running (e.g. q4_0, q8_0). Restarts Ollama.")
    parser.add_argument("--stock", action="store_true",
                        help="Clear all Ollama tuning flags and restart before running.")
    parser.add_argument("--no-think", action="store_true",
                        help="Disable thinking in the Qwen3.5 chat template before running. "
                             "Backs up the original template and restores it when done (or on error/Ctrl+C).")


def build_parser():
    """Build the argument parser of bench.py."""
    parser = argparse.ArgumentParser(
        description="LLM inference benchmark — measures TTFT + generation speed per turn"
    )
    parser.add_argument("--scenario", default=None,
                        help="Run a single scenario JSON file. Default: runs ALL scenarios.")
    _add_target_options(parser)
    _add_result_options(parser)
    _add_tuning_options(parser)
    parser.add_argument("--vision-only", action="store_true",
                        help="Run only vision scenarios (vision-*.json) instead of the default text scenarios.")
    parser.add_argument("--check", action="store_true",
                        help="Show detected hardware and tuning flags, then exit.")
    return parser
