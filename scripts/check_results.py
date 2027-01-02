#!/usr/bin/env python3
"""Validate committed benchmark result JSON files under results/.

Each file must sit at results/<model>/<scenario>/<file>.json, parse as a JSON
object with meta and non-empty results, match its parent <scenario> folder, and
hold finite numeric timing and token counts on every non-error turn.

Uses the Python 3.8+ standard library only so contributors need nothing extra.
"""
import json
import math
import pathlib
import sys

DEFAULT_DIR = pathlib.Path(__file__).resolve().parent.parent / "results"


def is_finite_number(value):
    """Return True when value is an int or float (not bool) and finite."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isinstance(value, int) or math.isfinite(value)


def reject_constant(token):
    """Reject non-standard JSON constants (NaN, Infinity, -Infinity)."""
    raise ValueError(f"non-standard JSON constant {token!r}")


def non_empty_str(value):
    """Return True when value is a non-blank string."""
    return isinstance(value, str) and bool(value.strip())


def check_meta(rel, meta, scenario_dir):
    """Return validation problems for the top-level meta object."""
    if not isinstance(meta, dict):
        return [f"{rel}: meta must be a JSON object"]
    problems = []
    scenario = meta.get("scenario")
    if not non_empty_str(scenario):
        problems.append(f"{rel}: meta.scenario must be a non-empty string")
    elif scenario != scenario_dir:
        problems.append(f"{rel}: meta.scenario {scenario!r} does not match folder {scenario_dir!r}")
    if not non_empty_str(meta.get("backend")):
        problems.append(f"{rel}: meta.backend must be a non-empty string")
    model_info = meta.get("model_info")
    if not isinstance(model_info, dict) or not non_empty_str(model_info.get("name")):
        problems.append(f"{rel}: meta.model_info.name must be a non-empty string")
    return problems


def check_turns(rel, results):
    """Return validation problems for the results list and its turn entries."""
    if not isinstance(results, list) or not results:
        return [f"{rel}: results must be a non-empty JSON list"]
    problems = []
    for idx, turn in enumerate(results, 1):
        if not isinstance(turn, dict):
            problems.append(f"{rel}: results[{idx}] must be a JSON object")
            continue
        if "error" in turn:
            continue
        total = turn.get("total")
        if not is_finite_number(total) or total <= 0:
            problems.append(f"{rel}: results[{idx}].total must be a finite number > 0")
        out = turn.get("output_tokens")
        if not is_finite_number(out) or out < 0:
            problems.append(f"{rel}: results[{idx}].output_tokens must be a finite number >= 0")
    return problems


def check_result_file(path, results_root):
    """Return a list of validation problems for one JSON file under results_root."""
    rel = path.relative_to(results_root)
    if len(rel.parts) != 3:
        return [f"{rel}: expected layout results/<model>/<scenario>/<file>.json"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)
    except (OSError, ValueError) as exc:
        return [f"{rel}: invalid JSON ({exc})"]
    if not isinstance(data, dict):
        return [f"{rel}: top-level JSON must be an object"]
    return check_meta(rel, data.get("meta"), rel.parts[1]) + check_turns(rel, data.get("results"))


def check_dir(results_root):
    """Validate every *.json file under results_root and return all problems."""
    root = pathlib.Path(results_root)
    if not root.is_dir():
        return [f"{root}: results directory not found"]
    problems = []
    for path in sorted(root.rglob("*.json")):
        problems.extend(check_result_file(path, root))
    return problems


def main(argv):
    root = pathlib.Path(argv[0]) if argv else DEFAULT_DIR
    problems = check_dir(root)
    for line in problems:
        print(line, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
