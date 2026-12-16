"""
Model responses for quality comparison, and cleanup of an aborted run.

The JSON results hold metrics only. The responses go to a readable Markdown
file next to them. A reader can then judge answer quality and not just speed.
Every file a run writes is tracked in SAVED_FILES. An interrupted or failed
run uses the list to remove its partial output.
"""

import json
import os

# Files saved during the current run
SAVED_FILES = []


def cleanup_saved_files():
    """Remove result files from an incomplete run."""
    for f in SAVED_FILES:
        try:
            if os.path.exists(f):
                os.remove(f)
        except OSError:
            pass  # A file we cannot remove is not worth failing the abort for
    if SAVED_FILES:
        print(f"\n  Cleaned up {len(SAVED_FILES)} result files from incomplete run.")
        SAVED_FILES.clear()


def save_responses(path, scenario, results, label, model, backend):
    """Save model responses to a readable markdown file for quality comparison."""
    turns = scenario.get("turns", [])
    with open(path, "w") as f:
        f.write(f"# {scenario['name']} — {model} via {backend}\n\n")
        f.write(f"**Label:** {label}  \n")
        f.write(f"**Mode:** {scenario.get('mode', 'conversation')}  \n\n")
        f.write("---\n\n")

        for r in results:
            response = r.pop("_response", None)
            user = r.pop("_user", None)
            if response is None:
                continue
            turn_num = r.get("turn", 1)
            turn_data = turns[turn_num - 1] if turn_num <= len(turns) else {}
            f.write(_format_entry(r, turn_data, user, response))


def _format_entry(result, turn_data, user, response):
    """Markdown block for one turn: the question, the expected answer if any, and the response."""
    text = f"## Turn {result.get('turn', 1)} (run {result.get('run', 1)})\n\n"
    if turn_data.get("image"):
        text += f"**Document:** `{turn_data['image']}`\n\n"
    text += f"**User:** {user}\n\n"

    expected = turn_data.get("expected")
    if expected:
        text += f"**Expected:**\n```json\n{json.dumps(expected, indent=2, ensure_ascii=False)}\n```\n\n"

    tokens = result.get("output_tokens", 0)
    tps = result.get("gen_tps", 0)
    total = result.get("total", 0)
    text += f"**Assistant** ({tokens} tokens, {tps} tok/s, {total:.1f}s total):\n\n"
    return text + f"{response}\n\n---\n\n"
