"""
Backend adapters for LLM inference servers.

This module provides streaming functions for different LLM backends.
Each function sends a chat completion request, streams the response,
and returns a standardized metrics dictionary.

WHY MULTIPLE BACKENDS?
  Different inference servers expose different APIs:
  - LM Studio and llama-server use the OpenAI-compatible API (SSE streaming)
  - Ollama has its own native API with extra features (think control, eval stats)

  Each backend returns the same metrics shape so the benchmark runner
  doesn't need to know which backend it's talking to.

WHAT WE MEASURE:
  Every LLM response has two phases:
  1. Prefill — processing the input prompt (measured as TTFT: Time To First Token)
  2. Generation — producing the output tokens (measured as tok/s)

  We measure both by tracking timestamps during streaming:
  - t_start: when we send the HTTP request
  - first_token_time: when we receive the first content token
  - t_end: when streaming completes

  TTFT = first_token_time - t_start  (includes network + prefill)
  gen_time = t_end - first_token_time (pure generation)

RETURN FORMAT:
  {
      "ttft": float,            # seconds waiting before first token appeared
      "gen_time": float,        # seconds of token generation
      "gen_tps": float,         # generation speed: output_tokens / gen_time
      "total": float,           # total wall clock: ttft + gen_time
      "output_tokens": int,     # how many content tokens we received
      "response": str,          # the full response text (for context accumulation)
      "prompt_eval_count": int, # total prompt tokens evaluated (Ollama only)
      "prompt_eval_duration_ms": float,  # prefill compute time in ms (Ollama only)
  }
"""

import json
import os
import time
import urllib.request

# Default ports for each backend. These are the standard defaults:
# - Ollama runs on 11434 (brew service)
# - LM Studio runs on 1234 (desktop app)
# - llama-server defaults to 8080, but we use 8090 to avoid conflicts
DEFAULT_URLS = {
    "ollama": "http://localhost:11434",
    "lmstudio": "http://localhost:1234",
    "llama-server": "http://localhost:8090",
    "mlx-openai-server": "http://localhost:8000",
    "minimax": "https://api.minimax.io",
    "openai": "http://localhost:8080",
}

MINIMAX_MODELS = {
    "MiniMax-M2.5": {"parameter_size": "unknown", "context_window": 204800},
    "MiniMax-M2.5-highspeed": {"parameter_size": "unknown", "context_window": 204800},
}


def _is_direct_minimax_m4(base_url, model):
    return model == "MiniMax-M4" and base_url.rstrip("/") == DEFAULT_URLS["minimax"]


class _Tally:
    """Counts content tokens of one stream and times the first one."""

    def __init__(self):
        self.first_token_time = None  # When the first content token arrives
        self.token_count = 0  # Content deltas received: the fallback count
        self.usage_tokens = None  # Content tokens as counted by the server
        self.parts = []

    def add(self, content):
        """Record one content delta. The first one stops the TTFT clock."""
        if self.first_token_time is None:
            self.first_token_time = time.time()
        self.token_count += 1
        self.parts.append(content)

    def metrics(self, t_start):
        """Stop the clock and return the metrics shared by every backend."""
        t_end = time.time()
        count = self.token_count if self.usage_tokens is None else self.usage_tokens
        first = self.first_token_time
        ttft = first - t_start if first else t_end - t_start
        gen_time = t_end - first if first else 0
        return {
            "ttft": ttft,
            "gen_time": gen_time,
            "gen_tps": count / gen_time if gen_time > 0 else 0,
            "total": t_end - t_start,
            "output_tokens": count,
            "response": "".join(self.parts),
        }


def _server_token_count(usage):
    """Content tokens a usage block reports, reasoning tokens left out; None without a count."""
    if not usage or usage.get("completion_tokens") is None:
        return None
    details = usage.get("completion_tokens_details") or {}
    return usage["completion_tokens"] - (details.get("reasoning_tokens") or 0)


def _read_openai_chunk(chunk):
    """
    Parse one SSE data chunk. Returns (content, saw_reasoning, usage_tokens), or None if malformed.

    The final chunk of a stream that asked for usage has an empty "choices" list
    and a "usage" block; it returns empty content and the server's token count.
    """
    try:
        data = json.loads(chunk)
        usage_tokens = _server_token_count(data.get("usage"))
        if not data.get("choices"):
            return "", False, usage_tokens
        delta = data["choices"][0]["delta"]
    except (json.JSONDecodeError, KeyError, IndexError):
        return None  # Skip malformed chunks
    # Thinking/reasoning tokens (used by GLM, DeepSeek, etc.)
    reasoning = bool(delta.get("reasoning_content") or delta.get("reasoning"))
    return delta.get("content", ""), reasoning, usage_tokens


def stream_openai(base_url, model, messages, max_tokens=300, temperature=0.6, timeout=300, extra_headers=None):
    """
    Stream a chat completion via the OpenAI-compatible API.

    Works with LM Studio, llama-server, and cloud APIs that implement
    the OpenAI format (e.g. MiniMax).

    The OpenAI streaming format uses Server-Sent Events (SSE):
      data: {"choices": [{"delta": {"content": "Hello"}}]}
      data: {"choices": [{"delta": {"content": " world"}}]}
      data: [DONE]

    Each "data:" line contains a JSON object with a delta (partial content).

    Output tokens come from the server's own count: the request sets
    stream_options.include_usage, and the server sends a final chunk with
    "usage" and an empty "choices" list. Reasoning tokens are subtracted,
    because generation time starts at the first content token.

    A server that sends no usage falls back to one token per content delta.
    That count is too low when a server packs several tokens into one delta
    (oMLX 0.7.3 sends about 8 per delta).
    """
    data = {
        "model": model,
        "messages": messages,
        "stream": True,              # Enable SSE streaming
        "stream_options": {"include_usage": True},  # Server token count in last chunk
        "max_tokens": max_tokens,    # Cap output length
        "temperature": temperature,  # Lower = more deterministic
    }
    headers = {"Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(
        f"{base_url}/v1/chat/completions", data=json.dumps(data).encode(), headers=headers,
    )

    t_start = time.time()  # Start the clock when we send the request
    resp = urllib.request.urlopen(req, timeout=timeout)

    tally = _Tally()
    saw_reasoning = False
    for line in resp:
        line = line.decode().strip()
        # SSE lines start with "data: ". Skip empty lines and other SSE fields.
        if not line.startswith("data: "):
            continue
        chunk = line[6:]
        if chunk == "[DONE]":
            break
        parsed = _read_openai_chunk(chunk)
        if parsed is None:
            continue
        content, reasoning, usage_tokens = parsed
        saw_reasoning = saw_reasoning or reasoning
        if usage_tokens is not None:
            tally.usage_tokens = usage_tokens
        if content:
            tally.add(content)

    result = tally.metrics(t_start)
    # Detect <think> blocks in content (Qwen, Llama, etc. via llama.cpp)
    if saw_reasoning or "<think>" in result["response"]:
        result["saw_reasoning"] = True
    return result


def _read_ollama_line(line):
    """Parse one JSON line of Ollama's stream. Returns the decoded object, or None if malformed."""
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return None


def stream_ollama(base_url, model, messages, max_tokens=300, temperature=0.6, timeout=300):
    """
    Stream a chat completion via Ollama's native /api/chat endpoint.

    WHY NOT USE THE OPENAI ENDPOINT FOR OLLAMA?
      Ollama also exposes /v1/chat/completions (OpenAI-compatible), but:
      1. It doesn't support "think": false. Qwen3.5 burns all tokens on
         invisible <think> blocks, producing empty visible output.
      2. It doesn't return eval stats (prompt_eval_count, eval_duration)
         which we need to analyze caching behavior.

    OLLAMA STREAMING FORMAT:
      Each line is a JSON object. During generation:
        {"message": {"content": "Hello"}, "done": false}
        {"message": {"content": " world"}, "done": false}
      The final line has done=true and includes timing stats:
        {"done": true, "prompt_eval_count": 834, "eval_count": 207, ...}

    THINKING MODE:
      Qwen3.5 models default to thinking enabled (internal <think> blocks).
      We set "think": false to disable it. Otherwise the model spends
      all its tokens on invisible reasoning and produces no visible output.
    """
    data = {
        "model": model,
        "messages": messages,
        "stream": True,
        "think": False,  # Disable Qwen3.5 thinking mode (see docstring above)
        "options": {
            "num_predict": max_tokens,    # Ollama's equivalent of max_tokens
            "temperature": temperature,
        },
    }
    req = urllib.request.Request(
        f"{base_url}/api/chat", data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
    )

    t_start = time.time()
    resp = urllib.request.urlopen(req, timeout=timeout)

    tally = _Tally()
    final_stats = {}  # Eval stats from the done=true message
    for line in resp:
        line = line.decode().strip()
        d = _read_ollama_line(line) if line else None
        if d is None:
            continue
        # The final message (done=true) carries llama.cpp timing stats. The
        # durations are in nanoseconds.
        if d.get("done"):
            final_stats = d
            break
        content = d.get("message", {}).get("content", "")
        if content:
            tally.add(content)

    result = tally.metrics(t_start)
    # NOTE: prompt_eval_count always reports TOTAL prompt tokens, even when
    # the KV cache is reused. It does NOT indicate cache miss. To detect
    # caching, compare wall-clock TTFT across turns: if it stays flat
    # while context grows, the cache is working.
    result["prompt_eval_count"] = final_stats.get("prompt_eval_count")
    result["prompt_eval_duration_ms"] = (final_stats.get("prompt_eval_duration") or 0) / 1_000_000
    # Detect <think> blocks that slipped through despite "think": false
    if "<think>" in result["response"]:
        result["saw_reasoning"] = True
    return result


def stream_minimax(base_url, model, messages, max_tokens=300, temperature=0.6, timeout=300):
    """
    Stream a chat completion via MiniMax's OpenAI-compatible API.

    MiniMax exposes an OpenAI-compatible endpoint at https://api.minimax.io/v1.
    The main differences from a local backend:
      - Requires MINIMAX_API_KEY for authentication
      - Direct MiniMax-M4 uses a fixed temperature of 1.
      - Other models retain the existing temperature clamp.

    API docs: https://platform.minimax.io/docs/api-reference/text-openai-api
    """
    api_key = os.environ.get("MINIMAX_API_KEY", "")
    if not api_key:
        raise ValueError(
            "MINIMAX_API_KEY environment variable is required.\n"
            "  Get your key at https://platform.minimax.io/"
        )

    if _is_direct_minimax_m4(base_url, model):
        temperature = 1.0
    elif temperature <= 0:
        temperature = 0.01
    elif temperature > 1.0:
        temperature = 1.0

    return stream_openai(
        base_url, model, messages, max_tokens, temperature, timeout,
        extra_headers={"Authorization": f"Bearer {api_key}"},
    )


def stream_openai_compat(base_url, model, messages, max_tokens=300, temperature=0.6, timeout=300):
    """
    Stream a chat completion via any OpenAI-compatible endpoint.

    Works with vLLM, text-generation-inference, LocalAI, LiteLLM, or any
    server that implements POST /v1/chat/completions with SSE streaming.

    Set OPENAI_API_KEY if the endpoint requires authentication.
    """
    extra_headers = {}
    api_key = os.environ.get("OPENAI_API_KEY", "")
    if api_key:
        extra_headers["Authorization"] = f"Bearer {api_key}"
    return stream_openai(
        base_url, model, messages, max_tokens, temperature, timeout,
        extra_headers=extra_headers or None,
    )


def _format_from_label(backend_label):
    """Format hint from a user-given backend label such as omlx or vmlx. High confidence."""
    label = (backend_label or "").lower()
    if label in ("omlx", "rapid-mlx", "vmlx"):
        return "mlx"
    if "gguf" in label:
        return "gguf"
    if "mlx" in label:
        return "mlx"
    return None


def _format_from_model_name(backend, model):
    """Format hint from the model name: Hugging Face org prefixes, then keywords."""
    model_lower = model.lower()
    if model_lower.startswith("mlx-community/"):
        return "mlx"
    if "-gguf" in model_lower or model_lower.startswith("lmstudio-community/"):
        return "gguf"
    # LM Studio GGUF models use HF org prefixes like qwen/, meta-llama/ (mlx-community is handled above)
    if backend == "lmstudio" and "/" in model:
        return "gguf"
    if "mlx" in model_lower:
        return "mlx"
    if "gguf" in model_lower:
        return "gguf"
    return None


def detect_model_format(backend, backend_label, model):
    """
    Detect whether the model uses GGUF or MLX packaging.

    Detection rules:
      1. Backend type: ollama/llama-server -> gguf, mlx-openai-server -> mlx
      2. Backend label: omlx/rapid-mlx/vmlx -> mlx, contains 'gguf' -> gguf
      3. Model name: mlx-community/ prefix -> mlx, -gguf/-GGUF suffix -> gguf,
         lmstudio-community/ -> gguf, qwen/ or similar HF org -> gguf (LM Studio GGUF)
      4. Model name keywords: contains 'mlx' -> mlx

    Returns "gguf", "mlx", or None if undetermined.
    """
    # 1. Backend type: definitive
    if backend in ("ollama", "llama-server"):
        return "gguf"
    if backend in ("mlx-openai-server", "omlx", "rapid-mlx", "vmlx"):
        return "mlx"
    return _format_from_label(backend_label) or _format_from_model_name(backend, model)


def _ollama_details(base_url, model):
    """Ask Ollama's /api/show for the model details. Returns {} when it cannot answer."""
    try:
        req = urllib.request.Request(
            f"{base_url}/api/show", data=json.dumps({"model": model}).encode(),
            headers={"Content-Type": "application/json"},
        )
        resp = urllib.request.urlopen(req, timeout=5)
        return json.loads(resp.read()).get("details", {})
    except Exception:  # noqa: BLE001 - model details are optional metadata, never fatal
        return {}


def get_model_info(backend, base_url, model, backend_label=None, format_override=None):
    """
    Fetch model details from the backend, if available.

    This makes result files self-documenting: you can see the exact model
    architecture, parameter count, quantization, and format without having
    to remember what you ran.

    Only Ollama provides detailed model info via /api/show. For other backends,
    we detect the format (gguf/mlx) from the backend type and model name.
    """
    info = {"name": model}

    if backend == "minimax":
        # MiniMax model info is static: no discovery endpoint needed.
        info.update(MINIMAX_MODELS.get(model, {}))
        if _is_direct_minimax_m4(base_url, model):
            info["context_window"] = 1_000_000
        info["format"] = "cloud"
        return info

    if backend == "ollama":
        details = _ollama_details(base_url, model)
        if details:
            info["format"] = details.get("format")
            info["family"] = details.get("family")
            info["parameter_size"] = details.get("parameter_size")
            info["quantization"] = details.get("quantization_level")
        # Ollama is always GGUF, even if API didn't return it
        if "format" not in info:
            info["format"] = "gguf"
        return info

    # Non-Ollama backends: detect format from backend type + model name
    fmt = format_override or detect_model_format(backend, backend_label, model)
    if fmt:
        info["format"] = fmt
    return info


def get_backend(name):
    """
    Look up the streaming function for a backend name.

    Returns a callable with the signature:
      (base_url, model, messages, max_tokens, temperature, timeout) -> metrics dict

    Both functions return the same metrics shape, so the benchmark runner
    can treat all backends identically.
    """
    backends = {
        "ollama": stream_ollama,              # Native API with think:false + eval stats
        "lmstudio": stream_openai,            # OpenAI-compatible SSE
        "llama-server": stream_openai,        # OpenAI-compatible SSE (raw llama.cpp)
        "mlx-openai-server": stream_openai,   # OpenAI-compatible SSE (MLX native)
        "minimax": stream_minimax,            # MiniMax cloud API (OpenAI-compatible)
        "openai": stream_openai_compat,       # Any OpenAI-compatible endpoint
    }
    if name not in backends:
        raise ValueError(f"Unknown backend: {name}. Choose from: {', '.join(backends)}")
    return backends[name]
