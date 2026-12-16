"""
Scenario execution: send each turn to the backend and record its metrics.

TWO MODES (set via "mode" in the scenario JSON):

  "conversation" (default): messages accumulate across turns, like a real
  chat. Context grows with every turn, which reveals the prefill bottleneck.

  "single-shot": each turn starts fresh with only the system prompt. Context
  stays roughly constant. This tests raw prefill and generation without
  accumulation (classification, summaries, other stateless tasks).

Context size is estimated as characters / 4. The estimate is rough. It is
consistent across runs, which keeps relative comparisons valid.
"""

import os
import sys

from lib.hints import print_context_error, print_thinking_error
from lib.output import print_summary, print_turn_header, print_turn_row
from lib.scenario import REPO_ROOT
from lib.vision import build_vision_message, load_image_as_base64

IMAGE_TOKENS_ESTIMATE_CHARS = 4000  # ~1000 tokens per image


def message_chars(message):
    """Characters in one message. Image parts of a vision message count as a fixed estimate."""
    content = message.get("content", "")
    if isinstance(content, str):
        return len(content)
    parts = [p for p in content if isinstance(p, dict)]
    chars = sum(len(p.get("text", "")) for p in parts)
    return chars + sum(IMAGE_TOKENS_ESTIMATE_CHARS for p in parts if p.get("type") == "image_url")


def resolve_image_path(scenario, image_path):
    """Find a turn's image: next to the scenario file first, then in scenarios/."""
    scenario_dir = os.path.dirname(os.path.abspath(scenario.get("_path", "")))
    candidate = os.path.join(scenario_dir, image_path)
    if os.path.exists(candidate):
        return candidate
    return os.path.join(REPO_ROOT, "scenarios", image_path)


def add_turn_messages(messages, turn, scenario):
    """Append the user message (with optional image) and the optional simulated tool call."""
    image_path = turn.get("image")
    if image_path:
        image_data_url = load_image_as_base64(resolve_image_path(scenario, image_path))
        messages.append(build_vision_message(turn["user"], image_data_url))
    else:
        messages.append({"role": "user", "content": turn["user"]})

    # Simulates the assistant-calls-tool pattern common in agent applications
    tool = turn.get("tool")
    if tool:
        messages.append({"role": "assistant", "content": f"Let me run `{tool}` for you."})
        messages.append({"role": "user", "content": f"Tool `{tool}` returned:\n\n{turn['tool_result']}"})


def build_result(turn_number, run, ctx_tokens_est, new_tokens_est, metrics, tool=None):
    """Turn the stream metrics into the JSON result record of one turn."""
    result = {
        "turn": turn_number,
        "run": run,
        "ctx_tokens_est": ctx_tokens_est,
        "new_tokens_est": new_tokens_est,
        "ttft": round(metrics["ttft"], 3),
        "gen_time": round(metrics["gen_time"], 3),
        "gen_tps": round(metrics["gen_tps"], 1),
        "total": round(metrics["total"], 3),
        "output_tokens": metrics["output_tokens"],
    }
    if tool:
        result["tool"] = tool
    # Ollama-specific eval stats, when the backend reports them
    if metrics.get("prompt_eval_count") is not None:
        result["prompt_eval_count"] = metrics["prompt_eval_count"]
    if metrics.get("prompt_eval_duration_ms"):
        result["prompt_eval_duration_ms"] = round(metrics["prompt_eval_duration_ms"], 1)
    return result


def print_run_header(scenario, model, run, backend, base_url, max_tokens):
    """Print the banner and the table header that open one run."""
    mode_label = "single-shot" if scenario.get("mode", "conversation") == "single-shot" else "conversation"
    print(f"\n{'='*85}")
    print(f"  {scenario['name'].upper()} BENCHMARK — {model} — Run {run}")
    print(f"  Backend: {backend} @ {base_url}")
    print(f"  {len(scenario['turns'])} turns, max_tokens={max_tokens}, mode={mode_label}")
    print(f"{'='*85}\n")
    print_turn_header(backend)


class ScenarioRun:
    """One pass over a scenario's turns, holding the growing message history."""

    def __init__(self, scenario, stream_fn, base_url, model, run, backend):
        self.scenario = scenario
        self.stream_fn = stream_fn
        self.base_url = base_url
        self.model = model
        self.run = run
        self.backend = backend
        self.max_tokens = scenario.get("max_tokens", 500)
        self.temperature = scenario.get("temperature", 0.6)
        self.single_shot = scenario.get("mode", "conversation") == "single-shot"
        self.system_msg = {"role": "system", "content": scenario["system_prompt"]}
        self.messages = [self.system_msg]
        self.prev_ctx_chars = len(scenario["system_prompt"])

    def run_turn(self, index, turn):
        """Send one turn to the model and return its result record."""
        if self.single_shot:
            # Each turn is independent: no history carried over
            self.messages = [self.system_msg]
            self.prev_ctx_chars = len(self.scenario["system_prompt"])
        add_turn_messages(self.messages, turn, self.scenario)

        ctx_chars = sum(message_chars(m) for m in self.messages)
        ctx_tokens_est = ctx_chars // 4  # Rough estimate: 1 token ~ 4 chars
        new_tokens_est = (ctx_chars - self.prev_ctx_chars) // 4

        try:
            metrics = self.stream_fn(
                self.base_url, self.model, self.messages,
                max_tokens=self.max_tokens, temperature=self.temperature,
            )
            # The response joins the context of the next turn
            self.messages.append({"role": "assistant", "content": metrics["response"]})
            self.prev_ctx_chars = sum(message_chars(m) for m in self.messages)
            result = build_result(index + 1, self.run, ctx_tokens_est, new_tokens_est, metrics, turn.get("tool"))
            self._reject_empty_output(index, metrics, ctx_tokens_est)
            # Response text is kept for quality comparison, outside the JSON metrics
            result["_response"] = metrics["response"]
            result["_user"] = turn["user"]
            print_turn_row(result, self.backend)
            return result
        except Exception as e:  # noqa: BLE001 - any backend failure aborts the benchmark with context
            print(f"\n  Benchmark aborted at turn {index + 1} (~{ctx_tokens_est:,} tokens context).")
            print(f"  Error: {e}")
            print("\n  If this is a context size issue, see docs/setup-guide.md")
            sys.exit(1)

    def _reject_empty_output(self, index, metrics, ctx_tokens_est):
        """Exit with a hint when the model produced no output tokens."""
        if metrics["output_tokens"] != 0:
            return
        print(f"\n  Turn {index + 1} produced 0 output tokens.")
        if metrics.get("saw_reasoning"):
            print_thinking_error(self.backend)
        else:
            print_context_error(ctx_tokens_est + self.max_tokens, self.backend)


def run_scenario(scenario, stream_fn, base_url, model, runs=1, backend="ollama"):
    """
    Run a benchmark scenario and collect metrics per turn.

    In conversation mode the context accumulates across turns. In single-shot
    mode every turn starts from the system prompt alone. Returns the result
    records of all runs, in order.
    """
    all_results = []
    for run in range(1, runs + 1):
        state = ScenarioRun(scenario, stream_fn, base_url, model, run, backend)
        print_run_header(scenario, model, run, backend, base_url, state.max_tokens)
        results = [state.run_turn(i, turn) for i, turn in enumerate(scenario["turns"])]
        print()
        print_summary(results, f"Run {run}:")
        all_results.extend(results)
    return all_results
