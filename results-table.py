#!/usr/bin/env python3
"""
Generate a markdown results overview table from all benchmark results.

Scans results/ for JSON files in the new directory structure
(results/<model>/<scenario>/<chip>_<backend>.json) and builds
a hardware x scenario matrix showing what's been tested.

Run this to update the results table:
  python3 results-table.py

Paste the output into README.md or pipe it:
  python3 results-table.py > RESULTS.md

Print the README's bar chart of one model instead of the tables:
  python3 results-table.py --chart <model> [--scenario <name>]

A result with a turn above MAX_PLAUSIBLE_GEN_TPS is left out of the tables and
the charts, with a warning on stderr. No Apple Silicon machine reaches that
speed; it means the token count or the timer of that run broke.
"""

import argparse
import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(SCRIPT_DIR, "results")

# Scenarios in display order
SCENARIOS = ["ops-agent", "doc-summary", "prefill-test", "creative-writing"]

DEFAULT_CHART_SCENARIO = "ops-agent"
BAR_WIDTH = 36
BAR_CHAR = "\u2588"
MAX_PLAUSIBLE_GEN_TPS = 1000

BACKEND_NAMES = {
    "lmstudio": "LM Studio",
    "ollama": "Ollama",
    "omlx": "oMLX",
    "rapid-mlx": "Rapid-MLX",
    "mlx-openai-server": "mlx-openai",
    "llama-server": "llama.cpp",
}


def backend_label(meta):
    """Chart label of a result's backend and format, e.g. "LM Studio MLX"."""
    backend = meta.get("backend", "?")
    # lmstudio-mlx, lmstudio-gguf: the format comes from model_info instead.
    base = backend.split("-")[0] if backend.startswith("lmstudio") else backend
    name = BACKEND_NAMES.get(base, BACKEND_NAMES.get(backend, backend))
    fmt = (meta.get("model_info") or {}).get("format")
    return f"{name} {fmt.upper()}" if fmt else name


def chip_label(system):
    """Chart label of the machine, e.g. "M3 Max 40GPU"; no GPU part if unknown."""
    chip = str(system.get("chip", "Unknown"))
    if chip.startswith("Apple "):
        chip = chip[len("Apple "):]
    gpu = system.get("gpu_cores")
    return f"{chip} {gpu}GPU" if gpu else chip


WANTED_HARDWARE = [
    "Apple M1 (8GB, 7 GPU)",
    "Apple M1 (16GB, 8 GPU)",
    "Apple M1 Pro (16GB, 14 GPU)",
    "Apple M1 Pro (32GB, 16 GPU)",
    "Apple M1 Max (32GB, 24 GPU)",
    "Apple M1 Max (64GB, 32 GPU)",
    "Apple M2 (8GB, 8 GPU)",
    "Apple M2 (16GB, 10 GPU)",
    "Apple M2 Pro (16GB, 19 GPU)",
    "Apple M2 Pro (32GB, 19 GPU)",
    "Apple M2 Max (32GB, 30 GPU)",
    "Apple M2 Max (64GB, 38 GPU)",
    "Apple M2 Ultra (64GB, 60 GPU)",
    "Apple M2 Ultra (192GB, 76 GPU)",
    "Apple M3 (8GB, 8 GPU)",
    "Apple M3 (16GB, 10 GPU)",
    "Apple M3 Pro (18GB, 14 GPU)",
    "Apple M3 Pro (36GB, 18 GPU)",
    "Apple M3 Max (36GB, 30 GPU)",
    "Apple M3 Max (48GB, 40 GPU)",
    "Apple M4 (16GB, 10 GPU)",
    "Apple M4 (32GB, 10 GPU)",
    "Apple M4 Pro (24GB, 20 GPU)",
    "Apple M4 Pro (48GB, 20 GPU)",
    "Apple M4 Max (36GB, 40 GPU)",
    "Apple M4 Max (64GB, 40 GPU)",
    "Apple M4 Max (128GB, 40 GPU)",
]


def _subdirs(path):
    """Sorted (name, path) pairs of the directories inside path."""
    entries = [(name, os.path.join(path, name)) for name in sorted(os.listdir(path))]
    return [(name, full) for name, full in entries if os.path.isdir(full)]


def _load_envelope(filepath):
    """Load a result file. Returns None for unreadable files and files without a meta block."""
    try:
        with open(filepath) as f:
            envelope = json.load(f)
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(envelope, dict) or "meta" not in envelope:
        return None
    return envelope


def _hardware_key(meta):
    """Label of the machine and backend that produced a result, e.g. 'Apple M1 Max (64GB, 24 GPU) / ollama'."""
    system = meta.get("system", {})
    chip = system.get("chip", "Unknown")
    mem = system.get("memory_gb", "?")
    gpu = system.get("gpu_cores", "?")
    return f"{chip} ({mem}GB, {gpu} GPU) / {meta.get('backend', '?')}"


def _summarize(valid):
    """Summary stats of the valid turns of one result file."""
    total_time = sum(r["total"] for r in valid)
    total_output = sum(r["output_tokens"] for r in valid)
    avg_gen_tps = sum(r["gen_tps"] for r in valid) / len(valid)
    avg_eff_tps = total_output / total_time if total_time > 0 else 0
    return {
        "avg_gen_tps": round(avg_gen_tps, 1),
        "avg_eff_tps": round(avg_eff_tps, 1),
        "total_time": round(total_time, 1),
    }


def _file_summary(filepath):
    """
    Summary of one result file as (hardware key, summary), or None to skip it.

    Unreadable files, files without a meta block and files without a valid turn
    are skipped silently. A file with an implausible turn is skipped with a
    warning on stderr, because its token count or timer broke.
    """
    envelope = _load_envelope(filepath)
    if envelope is None:
        return None
    meta = envelope["meta"]
    valid = [r for r in envelope.get("results", []) if "error" not in r]
    if not valid:
        return None
    fastest = max(r["gen_tps"] for r in valid)
    if fastest > MAX_PLAUSIBLE_GEN_TPS:
        print(
            f"warning: left out {filepath}: a turn runs at {fastest} "
            f"gen tok/s, above {MAX_PLAUSIBLE_GEN_TPS}; the token count "
            "or the timer broke",
            file=sys.stderr,
        )
        return None
    system = meta.get("system", {})
    summary = _summarize(valid)
    summary.update({"chip": chip_label(system), "backend": backend_label(meta), "path": filepath})
    return _hardware_key(meta), summary


def scan_results():
    """
    Scan the results directory and collect metadata.

    Returns (data, entries). data is {model: {chip_backend: {scenario: summary}}}
    for the tables; two files of one chip and backend share a key there, so the
    later one wins. entries is the flat list of (model, scenario, summary) with
    one item per file, which the charts use. A summary carries what a chart
    line needs: "chip", "backend", "path". A result file with an implausible
    turn is skipped, with a warning on stderr.
    """
    data = {}
    entries = []
    for model_dir, model_path in _subdirs(RESULTS_DIR):
        for scenario_dir, scenario_path in _subdirs(model_path):
            for filename in sorted(os.listdir(scenario_path)):
                if not filename.endswith(".json"):
                    continue
                found = _file_summary(os.path.join(scenario_path, filename))
                if found is None:
                    continue
                hw_key, summary = found
                data.setdefault(model_dir, {}).setdefault(hw_key, {})[scenario_dir] = summary
                entries.append((model_dir, scenario_dir, summary))
    return data, entries


def format_cell(summary):
    """Format a single table cell: effective tok/s (gen tok/s)"""
    if summary is None:
        return " "
    return f"**{summary['avg_eff_tps']}** ({summary['avg_gen_tps']})"


def _model_section(model, hardware_data):
    """The table of one model: one row per hardware, one column per scenario that has data."""
    lines = [f"### {model}", ""]
    active_scenarios = [s for s in SCENARIOS if any(s in hw for hw in hardware_data.values())]
    if not active_scenarios:
        return lines  # A model without data in a known scenario keeps its heading only

    lines.append("| Hardware | " + " | ".join(active_scenarios) + " |")
    lines.append("|---|" + "|".join(["---:" for _ in active_scenarios]) + "|")
    for hw_key in sorted(hardware_data.keys()):
        cells = [format_cell(hardware_data[hw_key].get(s)) for s in active_scenarios]
        lines.append(f"| {hw_key} | " + " | ".join(cells) + " |")
    lines.append("")
    return lines


def _gap_section(data):
    """The 'Hardware we need' table: which chips have data and which still need it."""
    lines = [
        "### Hardware we need",
        "",
        "Run the benchmark and open a PR. Five minutes, zero dependencies.",
        "",
        "| Hardware | Status |",
        "|---|---|",
    ]
    all_chips = {hw_key.split(" / ")[0] for hardware_data in data.values() for hw_key in hardware_data}
    for hw in WANTED_HARDWARE:
        found = any(hw.split(" (")[0] in chip for chip in all_chips)
        lines.append(f"| {hw} | Partial data |" if found else f"| {hw} | **Needs data** |")
    return lines


def generate_chart(entries, model, scenario):
    """
    Return the README's bar chart of one model and scenario as text.

    Raises KeyError with a message that lists the known names when the model
    or the scenario has no results.
    """
    models = sorted({m for m, _, _ in entries})
    if model not in models:
        raise KeyError(f"unknown model '{model}'. Known models: {', '.join(models)}")
    rows = [summary for m, s, summary in entries if m == model and s == scenario]
    if not rows:
        found = {s for m, s, _ in entries if m == model}
        known = [s for s in SCENARIOS if s in found] + sorted(found - set(SCENARIOS))
        raise KeyError(
            f"unknown scenario '{scenario}' for model '{model}'. "
            f"Known scenarios: {', '.join(known)}"
        )

    rows.sort(key=lambda r: r["avg_eff_tps"], reverse=True)
    top = rows[0]["avg_eff_tps"]
    chip_width = max(len(r["chip"]) for r in rows)
    label_width = max(len(r["backend"]) for r in rows)

    lines = [f"{scenario} effective tok/s \u2014 higher is better", ""]
    for r in rows:
        value = r["avg_eff_tps"]
        blocks = max(1, round(value / top * BAR_WIDTH)) if value > 0 and top > 0 else 0
        lines.append(
            f"{r['chip'].ljust(chip_width)} \u2502 {r['backend'].ljust(label_width)}  "
            f"{BAR_CHAR * blocks} {value:.1f}"
        )
    return "\n".join(lines)


def generate_table(data):
    """Generate the full markdown output."""
    lines = [
        "## Results Overview",
        "",
        "Numbers show **effective tok/s** (generation tok/s in parentheses).",
        "Effective = what you actually experience. Generation = what the UI reports.",
        "Higher is better. Blank cells need your data.",
        "",
    ]
    for model, hardware_data in sorted(data.items()):
        lines.extend(_model_section(model, hardware_data))
    lines.extend(_gap_section(data))
    lines.extend(["", "```bash", "python3 bench.py --model llama3.1:8b", "```", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Results overview of all benchmark runs.")
    parser.add_argument("--chart", metavar="MODEL", help="print the bar chart of one model")
    parser.add_argument(
        "--scenario", default=DEFAULT_CHART_SCENARIO,
        help=f"scenario of the chart (default: {DEFAULT_CHART_SCENARIO})",
    )
    args = parser.parse_args()

    data, entries = scan_results()
    if not data:
        print("No results found in results/ directory.", file=sys.stderr)
        sys.exit(1)

    if args.chart:
        try:
            print(generate_chart(entries, args.chart, args.scenario))
        except KeyError as err:
            print(err.args[0], file=sys.stderr)
            sys.exit(1)
    else:
        print(generate_table(data))


if __name__ == "__main__":
    main()
