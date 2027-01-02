#!/usr/bin/env python3
"""
Compare results from multiple benchmark runs side by side.

WHAT THIS DOES:
  Takes two or more benchmark result files and prints a comparison table
  showing how each setup performed on every conversation turn. This is how
  you answer questions like "Is MLX faster than GGUF?" or "Does Ollama's
  cache actually help?"

HOW IT WORKS:
  1. Loads each result file (see lib/output.py for the file format).
  2. Groups results by scenario name — so if you mix "agent" and "coding"
     results, each scenario gets its own comparison section.
  3. For each scenario, prints a turn-by-turn comparison showing TTFT,
     generation time, and total time for each setup.
  4. Prints aggregate totals and declares a winner based on total time.

  Only Run 1 results are used for comparison (multi-run files include
  Run 2+ for cache testing, but apples-to-apples comparison needs the
  same run number from each setup).

  Failed turns and unusable values show as "-" and count in no total. A
  setup that completed fewer turns than the others cannot win: its total
  covers less work.

OUTPUT FORMAT:
  The table is designed for terminal viewing. Example:

                        Ollama GGUF      LM Studio MLX
                       ─────────────────  ─────────────────
     Turn 1  TTFT           2.63s              1.15s
                Gen          10.99s              5.45s
              Total          13.63s              6.60s

     Turn 2  TTFT           4.03s              5.46s
                Gen          16.97s              8.49s
              Total          21.01s             13.95s
     ...

USAGE:
  # Compare two specific runs
  python3 compare.py results/agent_ollama_gguf.json results/agent_lmstudio_mlx.json

  # Compare everything in the results directory
  python3 compare.py results/*.json
"""

import argparse
import math
import os

from lib.output import load_results


def _run1_results(run):
    """The Run 1 results of a result file. Run 2+ exist for cache testing only."""
    return [r for r in run["results"] if r.get("run", 1) == 1]


def _number(result, key):
    """The value of `key` as a float, or None when the turn failed or the value is not a finite number."""
    value = result.get(key)
    if "error" in result or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:  # JSON integers have no size limit, floats do
        return None
    return value if math.isfinite(value) else None


def _run1_numbers(run, key):
    """The usable values of `key` over the Run 1 turns of a result file."""
    numbers = (_number(r, key) for r in _run1_results(run))
    return [n for n in numbers if n is not None]


def _turn_number(result):
    """The turn number of an entry, or 0 (no row) when it is missing or not an integer."""
    turn = result.get("turn")
    return turn if isinstance(turn, int) and not isinstance(turn, bool) else 0


def _print_row(title, scenario_runs, col_width, turn_num, key):
    """Print one row of a turn: one cell per result file, '-' when the file has no usable value."""
    print(f"{title:>20}", end="")
    for run in scenario_runs:
        r = next((r for r in _run1_results(run) if _turn_number(r) == turn_num), {})
        number = _number(r, key)
        val = "-" if number is None else f"{number:.2f}s"
        print(f"{val:>{col_width}}", end="")
    print()


def _print_header(scenario_name, labels, col_width):
    """Print the section banner and the label columns, one column per result file."""
    print(f"\n{'='*90}")
    print(f"  {scenario_name.upper()} BENCHMARK COMPARISON")
    print(f"{'='*90}\n")
    print(f"{'':>20}", end="")
    for label in labels:
        print(f"{label:>{col_width}}", end="")
    print()
    print(f"{'':>20}", end="")
    for _ in labels:
        print(f"{'─' * (col_width - 1):>{col_width}}", end="")
    print()


def _print_turns(scenario_runs, col_width):
    """
    Print three rows per turn: TTFT, Gen time and Total.

    This shows WHERE each setup wins or loses. Early turns (small context)
    have a small TTFT and Gen dominates. Late turns (large context) have a
    growing TTFT that may dominate Total.
    """
    max_turns = max(
        max((_turn_number(r) for r in _run1_results(run)), default=0)
        for run in scenario_runs
    )
    for turn_num in range(1, max_turns + 1):
        _print_row(f"Turn {turn_num}  Prefill", scenario_runs, col_width, turn_num, "ttft")
        _print_row("Gen", scenario_runs, col_width, turn_num, "gen_time")
        _print_row("Total", scenario_runs, col_width, turn_num, "total")
        print()  # Blank line between turns for readability


def _print_totals(scenario_runs, labels, col_width):
    """
    Print the aggregate rows: the numbers that matter for "which setup is faster?".

    Total Prefill is the cumulative time spent staring at a blank screen.
    Total Gen is the cumulative time watching tokens stream.
    Total Time is the full conversation wall clock (Prefill + Gen for all turns).
    A file without any usable value shows '-', because 0.0s would look fastest.
    """
    print(f"{'─' * 20}", end="")
    for _ in labels:
        print(f"{'─' * (col_width - 1):>{col_width}}", end="")
    print()

    for metric_name, metric_key in [("Total Prefill", "ttft"), ("Total Gen", "gen_time"), ("Total Time", "total")]:
        print(f"{metric_name:>20}", end="")
        for run in scenario_runs:
            numbers = _run1_numbers(run, metric_key)
            val = f"{sum(numbers):.1f}s" if numbers else "-"
            print(f"{val:>{col_width}}", end="")
        print()

    print(f"{'Avg Gen tok/s':>20}", end="")
    for run in scenario_runs:
        numbers = _run1_numbers(run, "gen_tps")
        val = f"{sum(numbers) / len(numbers):.1f} " if numbers else "-"
        print(f"{val:>{col_width}}", end="")
    print()


def _print_winner(scenario_runs, labels):
    """
    Declare the setup with the lowest total conversation time.

    Only setups that completed the most turns compete. The others are listed as
    incomplete. Each other setup shows how much slower it was, in seconds and in
    percent (no percent when the winner took 0 seconds).
    """
    print()
    turn_times = [_run1_numbers(run, "total") for run in scenario_runs]
    expected = max(len(times) for times in turn_times)
    if expected == 0:
        print("  No winner: no run completed a turn.")
        return

    totals = [sum(times) if len(times) == expected else float("inf") for times in turn_times]
    best = min(totals)
    winner_idx = totals.index(best)
    print(f"  Winner (fastest total): {labels[winner_idx]} ({best:.1f}s)")

    for i, (label, times) in enumerate(zip(labels, turn_times)):
        if i == winner_idx:
            continue
        if len(times) < expected:
            print(f"  {label}: incomplete ({len(times)}/{expected} turns)")
            continue
        diff = totals[i] - best
        pct = f" ({diff / best * 100:.0f}%)" if best > 0 else ""
        print(f"  {label}: +{diff:.1f}s slower{pct}")


def compare(files):
    """
    Load multiple result files and print a side-by-side comparison.

    Each file is a benchmark result in the standard envelope format
    (see lib/output.py). Files that don't exist are skipped with a warning.
    """
    runs = []
    for f in files:
        if not os.path.exists(f):
            print(f"Warning: {f} not found, skipping")
            continue
        runs.append(load_results(f))

    if not runs:
        print("No result files to compare.")
        return

    # Different scenarios (e.g. "agent", "coding") get separate comparison
    # sections, so `results/*.json` compares each scenario within its own group.
    scenarios = {}
    for run in runs:
        scenarios.setdefault(run["meta"].get("scenario", "unknown"), []).append(run)

    for scenario_name, scenario_runs in scenarios.items():
        # Each result file becomes a column, labelled by the --label flag of bench.py
        labels = [r["meta"].get("label", "?") for r in scenario_runs]
        col_width = max(18, max(len(label) for label in labels) + 2)
        _print_header(scenario_name, labels, col_width)
        _print_turns(scenario_runs, col_width)
        _print_totals(scenario_runs, labels, col_width)
        _print_winner(scenario_runs, labels)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Compare results from multiple benchmark runs side by side"
    )
    parser.add_argument("files", nargs="+", metavar="RESULT_FILE",
                        help="Benchmark result JSON files to compare")
    args = parser.parse_args()
    compare(args.files)
