"""
Scenario files: loading, discovery and context-size estimation.

A scenario is a JSON file with a system prompt and a list of turns (see
scenarios/). REPO_ROOT locates the scenarios folder, for the list of available
scenarios and for the fallback image directory used by lib/runner.py.
Context size is estimated as characters / 4, which is rough but consistent
across runs.
"""

import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL_OVERHEAD_CHARS = 50


def load_scenario(path):
    """
    Load a scenario from a JSON file.

    A scenario defines:
    - system_prompt: the system message sent with every request
    - turns: a list of conversation turns, each with:
      - user: the user's message
      - tool: (optional) which tool the assistant calls
      - tool_result: (optional) the tool's output (JSON or text)
    - max_tokens: output token limit per turn
    - temperature: sampling temperature

    See scenarios/agent.json for an example.
    """
    if not os.path.exists(path):
        print(_missing_scenario_message(path), file=sys.stderr)
        sys.exit(1)

    with open(path) as f:
        try:
            scenario = json.load(f)
        except json.JSONDecodeError as e:
            print(f"Error: Invalid JSON in scenario file {path}: {e}", file=sys.stderr)
            sys.exit(1)
    scenario["_path"] = os.path.abspath(path)
    return scenario


def _missing_scenario_message(path):
    """Build the 'file not found' error, listing the scenarios that do exist."""
    scenario_dir = os.path.join(REPO_ROOT, "scenarios")
    available = []
    if os.path.isdir(scenario_dir):
        available = [f for f in os.listdir(scenario_dir) if f.endswith(".json")]
    msg = f"Error: Scenario file not found: {path}\n"
    if available:
        msg += "\n  Available scenarios in scenarios/:\n"
        for s in sorted(available):
            msg += f"    - {s}\n"
        msg += f"\n  Usage: python3 bench.py --scenario scenarios/{available[0]} --model MODEL --label LABEL"
    return msg


def find_all_scenarios(script_dir, vision=False):
    """Find scenario JSON files in the scenarios/ directory.

    By default, excludes vision scenarios (vision-*.json).
    With vision=True, returns ONLY vision scenarios.
    """
    scenario_dir = os.path.join(script_dir, "scenarios")
    if not os.path.isdir(scenario_dir):
        return []
    return sorted(
        os.path.join(scenario_dir, f)
        for f in os.listdir(scenario_dir)
        if f.endswith(".json")
        and (f.startswith("vision-") if vision else not f.startswith("vision-"))
    )


def _turn_chars(turn):
    """Characters one turn adds to the context: the user text plus any tool result."""
    chars = len(turn["user"])
    if turn.get("tool_result"):
        chars += len(turn["tool_result"]) + TOOL_OVERHEAD_CHARS
    return chars


def estimate_max_context(scenario):
    """
    Estimate the maximum context tokens a scenario will need.

    For conversation mode, we sum all messages (context accumulates).
    For single-shot mode, we find the largest individual turn.
    Returns (max_tokens_est, max_tokens_output) tuple.
    """
    system_chars = len(scenario["system_prompt"])
    max_tokens = scenario.get("max_tokens", 500)

    if scenario.get("mode", "conversation") == "single-shot":
        # Each turn is independent: find the largest one
        largest = max((_turn_chars(t) for t in scenario["turns"]), default=0)
        return (system_chars + largest) // 4, max_tokens

    # Conversation mode: all messages accumulate, plus an estimated reply per turn
    total_chars = system_chars
    for turn in scenario["turns"]:
        total_chars += _turn_chars(turn) + max_tokens * 4
    return total_chars // 4, max_tokens
