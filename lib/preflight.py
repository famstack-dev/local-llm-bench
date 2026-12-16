"""
Pre-flight checks that run before any measured request.

Each check fails fast with a clear message and the command that fixes the
problem. The backend must be reachable and the model loaded. The context
window must fit the scenarios. Unless --cold is set, the model must be in
memory. Turn 1 then measures prefill speed, not model loading.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

from lib.hints import INSTALL_HINTS, print_context_error, print_thinking_error

CONTEXT_ERROR_WORDS = ["context", "too long", "exceed", "length", "413", "400"]


def check_backend(backend, base_url, model):
    """
    Verify that the inference backend is reachable and the model is available.

    Two checks:
    1. Is the backend running? (HTTP health check)
    2. Is the requested model loaded/available? (Ollama: /api/tags, LM Studio: /v1/models)

    Fails fast with a clear message and the exact command to fix the problem.
    """
    if backend == "minimax":
        _require_minimax_key()
        return  # Cloud backend: no /v1/models endpoint to probe

    body = _fetch_model_list(backend, base_url, model)
    if backend == "ollama":
        _check_ollama_model(body, model)
    elif backend == "lmstudio":
        _check_lmstudio_model(body, model)


def _require_minimax_key():
    """Cloud backends have no health endpoint: only verify the API key is set."""
    if not os.environ.get("MINIMAX_API_KEY", ""):
        print("Error: MINIMAX_API_KEY environment variable is required.\n"
              "  Get your key at https://platform.minimax.io/", file=sys.stderr)
        sys.exit(1)


def _fetch_model_list(backend, base_url, model):
    """GET the backend's model list. Exits with the install hint when it is unreachable."""
    path = "/api/tags" if backend == "ollama" else "/v1/models"
    try:
        req = urllib.request.Request(base_url + path)
        if backend == "openai":
            api_key = os.environ.get("OPENAI_API_KEY", "")
            if api_key:
                req.add_header("Authorization", f"Bearer {api_key}")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.read()
    except (urllib.error.URLError, OSError):
        hint = INSTALL_HINTS[backend].format(url=base_url, model=model)
        print(f"Error: {hint}", file=sys.stderr)
        sys.exit(1)


def _check_ollama_model(body, model):
    """Exit with the list of pulled models when the requested one is missing."""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return  # Can't parse response, let the benchmark try anyway
    available = [m.get("name", "") for m in data.get("models", [])]
    # Ollama names can be "llama3.1:8b" or "llama3.1:latest": match the base name too
    model_base = model.split(":")[0]
    if any(m == model or m.startswith(model_base + ":") for m in available):
        return
    print(f"Error: Model '{model}' is not available in Ollama.\n", file=sys.stderr)
    if available:
        print("  Available models:", file=sys.stderr)
        for m in sorted(available):
            print(f"    - {m}", file=sys.stderr)
    print(f"\n  To download it:\n    ollama pull {model}\n", file=sys.stderr)
    sys.exit(1)


def _check_lmstudio_model(body, model):
    """Exit with the list of loaded models when the requested one is not loaded."""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return  # Can't parse response, let the benchmark try anyway
    available = [m.get("id", "") for m in data.get("data", [])]
    if not available or model in available:
        return
    print(f"Error: Model '{model}' is not loaded in LM Studio.\n", file=sys.stderr)
    print("  Loaded models:", file=sys.stderr)
    for m in sorted(available):
        print(f"    - {m}", file=sys.stderr)
    print("\n  Load the model in LM Studio, or pass one of the above with --model.\n", file=sys.stderr)
    sys.exit(1)


def check_context_size(stream_fn, base_url, model, backend, needed_tokens):
    """
    Verify the backend's context window is large enough for the benchmark.

    Sends a test request padded to the required context size and checks if
    the model can produce output. Fails fast with clear instructions if not.
    """
    # Each "test " is ~1.25 tokens: needed_tokens * 4 chars is a close fit
    padding_chars = max(0, needed_tokens * 4 - 100)
    messages = [
        {"role": "system", "content": "test " * (padding_chars // 5)},
        {"role": "user", "content": "Reply with the single word OK."},
    ]

    print(f"  Checking context window ({needed_tokens:,} tokens needed)...", end="", flush=True)
    try:
        metrics = stream_fn(base_url, model, messages, max_tokens=5, temperature=0)
        if metrics["output_tokens"] == 0:
            if metrics.get("saw_reasoning"):
                print_thinking_error(backend)
            print_context_error(needed_tokens, backend)
        print(" ok.\n")
    except Exception as e:  # noqa: BLE001 - any backend failure is reported, never fatal here
        err = str(e).lower()
        if any(k in err for k in CONTEXT_ERROR_WORDS):
            print_context_error(needed_tokens, backend)
        # Other errors (network, auth): let the benchmark handle them
        print(f" skipped ({e}).\n")


def warm_up(stream_fn, base_url, model, backend):
    """
    Send a short throwaway request to ensure the model is loaded into memory.

    WHY THIS MATTERS:
      Ollama (and some other backends) load models on demand and unload them
      after an idle timeout (default: 5 minutes). An unloaded model adds its
      loading time to Turn 1 TTFT (10-20s for a 35B model). That time has
      nothing to do with prefill speed.

      By sending a trivial "hi" message first, we force the model into memory
      so Turn 1 measures actual prefill performance. The warm-up response is
      discarded: it's not part of the benchmark.

      Use --cold to skip this and include model loading time in the results.
    """
    print("  Warming up (loading model into memory)...", end="", flush=True)
    try:
        t_start = time.time()
        messages = [{"role": "user", "content": "hi"}]
        stream_fn(base_url, model, messages, max_tokens=1, temperature=0)
        warm_up_time = time.time() - t_start
        print(f" ready ({warm_up_time:.1f}s).\n")
        return round(warm_up_time, 3)
    except Exception as e:  # noqa: BLE001 - report any backend failure with a hint, then exit
        print(f" failed: {e}", file=sys.stderr)
        print(f"  Check that '{model}' is available in {backend}.", file=sys.stderr)
        sys.exit(1)
