#!/usr/bin/env python3
"""
LLM inference benchmark for local models.

WHAT THIS DOES:
  Runs a multi-turn conversation scenario against a local LLM backend and
  measures two things per turn:
    1. TTFT (Time To First Token): how long before the first word appears
    2. Generation speed: how fast the response streams out

  Most LLM UIs only show generation speed (tok/s). This benchmark shows
  that TTFT often dominates total response time, especially as conversation
  context grows. See docs/paper.md for the full analysis.

HOW IT WORKS:
  1. Loads a scenario JSON file (e.g. scenarios/ops-agent.json) that defines
     a system prompt and a sequence of conversation turns with tool calls.
  2. For each turn, sends the accumulated message history to the model.
     Streams the response and measures TTFT and generation time.
  3. Appends the model's response to the history for the next turn.
     Context grows naturally, just like a real conversation.
  4. Saves all metrics to a JSON file for later comparison.

USAGE:
  # Run against Ollama (default backend)
  python3 bench.py --model qwen3.5:35b-a3b --label "Ollama GGUF"

  # Run against LM Studio
  # --no-think disables Qwen3.5 thinking. The template is restored when done.
  python3 bench.py --backend lmstudio --model mlx-community/qwen3.5-35b-a3b --label "LM Studio MLX" --no-think

  # Run against raw llama-server (llama.cpp without Ollama wrapper)
  python3 bench.py --backend llama-server --base-url http://localhost:8090 \\
    --model qwen3.5:35b-a3b --label "llama-server"

  # Run against any OpenAI-compatible endpoint (vLLM, TGI, LocalAI, etc.)
  python3 bench.py --backend openai --base-url http://localhost:8000 --model my-model --label "vLLM"

  # Run twice to compare cold vs warm cache
  python3 bench.py --model qwen3.5:35b-a3b --label "Ollama" --runs 2

  # Compare results from multiple runs
  python3 compare.py results/agent_ollama_gguf.json results/agent_lmstudio_mlx.json

REQUIREMENTS:
  - Python 3.8+ (stdlib only, no pip install needed)
  - A running inference backend (Ollama, LM Studio, or llama-server)
  - The model loaded in that backend
"""

import os
import signal
import sys

from lib.backends import DEFAULT_URLS, get_backend, get_model_info
from lib.cli import build_parser
from lib.contribute import print_contribute_prompt
from lib.output import make_chip_slug, make_result_path, save_results
from lib.preflight import check_backend, check_context_size, warm_up
from lib.responses import SAVED_FILES, cleanup_saved_files, save_responses
from lib.runner import run_scenario
from lib.scenario import estimate_max_context, find_all_scenarios, load_scenario
from lib.thinking import disable_thinking, find_chat_template, restore_thinking
from lib.tuning import apply_ollama_flags, print_config


def _save_run(args, scenario, results, warm_up_time, backend_key, base_url, script_dir):
    """Write the JSON, Markdown table and responses file of one scenario."""
    label = args.label or f"{make_chip_slug()} {backend_key}"
    model_for_path = args.model_label or args.model
    outpath = args.output or make_result_path(script_dir, model_for_path, scenario["name"], backend_key)
    os.makedirs(os.path.dirname(outpath), exist_ok=True)
    meta = {
        "scenario": scenario["name"],
        "mode": scenario.get("mode", "conversation"),
        "label": label,
        "backend": backend_key,
        "model_info": get_model_info(args.backend, base_url, args.model,
                                     backend_label=args.backend_label,
                                     format_override=args.format),
        "runs": args.runs,
        "max_tokens": scenario.get("max_tokens", 500),
        "cold": args.cold,
    }
    if warm_up_time is not None:
        meta["warm_up_time"] = warm_up_time
    save_results(outpath, meta, results)
    md_path = outpath.rsplit(".", 1)[0] + ".md"
    print(f"\n  JSON: {outpath}")
    print(f"  Table: {md_path}")

    # Model responses for quality comparison
    responses_path = outpath.rsplit(".", 1)[0] + "_responses.md"
    save_responses(responses_path, scenario, results, label, args.model, backend_key)
    print(f"  Responses: {responses_path}")

    # Track saved files so we can clean up on abort
    SAVED_FILES.extend([outpath, md_path, responses_path])


def run_single(args, scenario_path, script_dir, stream_fn, base_url, warm_up_done):
    """
    Run a single scenario benchmark and save results.

    Returns the warm_up_time (so we only warm up once for --all).
    """
    scenario = load_scenario(scenario_path)
    backend_key = args.backend_label or args.backend

    # Warm up once (first scenario only)
    warm_up_time = None
    if not args.cold and not warm_up_done:
        warm_up_time = warm_up(stream_fn, base_url, args.model, args.backend)

    results = run_scenario(
        scenario, stream_fn, base_url, args.model,
        runs=args.runs, backend=backend_key,
    )

    # Don't save if every turn failed
    if not [r for r in results if "error" not in r]:
        print(f"\nError: All {len(results)} turns failed for {scenario['name']}. Skipping.", file=sys.stderr)
        return warm_up_time

    _save_run(args, scenario, results, warm_up_time, backend_key, base_url, script_dir)
    return warm_up_time


def _run_one(args, script_dir, stream_fn, base_url):
    """Run the single scenario named by --scenario, after checking the context window."""
    scenario_path = args.scenario if os.path.isabs(args.scenario) else os.path.join(script_dir, args.scenario)
    max_ctx, max_out = estimate_max_context(load_scenario(scenario_path))
    check_context_size(stream_fn, base_url, args.model, args.backend, max_ctx + max_out)
    run_single(args, scenario_path, script_dir, stream_fn, base_url, warm_up_done=False)


def _run_all(args, script_dir, stream_fn, base_url):
    """Run every scenario of the chosen kind (text by default, vision with --vision-only)."""
    scenarios = find_all_scenarios(script_dir, vision=args.vision_only)
    if not scenarios:
        kind = "vision" if args.vision_only else "non-vision"
        print(f"Error: No {kind} scenario files found in scenarios/", file=sys.stderr)
        sys.exit(1)

    # Check the context window against the most demanding scenario
    max_needed = 0
    for sp in scenarios:
        ctx, out = estimate_max_context(load_scenario(sp))
        max_needed = max(max_needed, ctx + out)
    check_context_size(stream_fn, base_url, args.model, args.backend, max_needed)

    total = len(scenarios)
    print(f"\n  Running all {total} scenarios...\n")
    warm_up_done = False
    for i, scenario_path in enumerate(scenarios, 1):
        print(f"\n  [{i}/{total}] {os.path.basename(scenario_path).replace('.json', '')}")
        warm_up_time = run_single(args, scenario_path, script_dir, stream_fn, base_url, warm_up_done)
        if warm_up_time is not None:
            warm_up_done = True
    print(f"\n  All {total} scenarios complete.")
    print_contribute_prompt(args, script_dir)


def _prepare_thinking(args):
    """With --no-think, patch the chat template. Returns (template_path, backup_path)."""
    if not args.no_think:
        return None, None
    template_path = find_chat_template(args.backend, args.model)
    if not template_path:
        print(f"  Warning: --no-think ignored, no chat template found for {args.backend}/{args.model}",
              file=sys.stderr)
        return None, None
    return template_path, disable_thinking(template_path)


def _install_abort_handlers(template_path, thinking_backup):
    """On Ctrl+C or SIGTERM remove partial results and restore the chat template."""
    def _abort_handler(signum, frame):
        print("\n\n  Benchmark interrupted.")
        cleanup_saved_files()
        if thinking_backup and template_path:
            restore_thinking(template_path, thinking_backup)
        sys.exit(1)
    signal.signal(signal.SIGINT, _abort_handler)
    signal.signal(signal.SIGTERM, _abort_handler)


def main():
    parser = build_parser()
    args = parser.parse_args()

    apply_ollama_flags(args)

    if args.check:
        print_config()
        sys.exit(0)
    if not args.model:
        parser.error("--model is required (e.g. --model llama3.1:8b)")
    print_config()

    base_url = args.base_url or DEFAULT_URLS[args.backend]
    stream_fn = get_backend(args.backend)
    script_dir = os.path.dirname(os.path.abspath(__file__))

    check_backend(args.backend, base_url, args.model)

    # The original chat template is restored on every exit path: normal exit, errors and Ctrl+C
    template_path, thinking_backup = _prepare_thinking(args)
    _install_abort_handlers(template_path, thinking_backup)

    try:
        if args.scenario:
            _run_one(args, script_dir, stream_fn, base_url)
        else:
            _run_all(args, script_dir, stream_fn, base_url)
    except (SystemExit, Exception):
        # sys.exit() from error handlers, or any error: clean up partial results
        cleanup_saved_files()
        raise
    finally:
        if template_path:
            restore_thinking(template_path, thinking_backup)


if __name__ == "__main__":
    main()
