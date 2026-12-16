"""
Error and help text printed when a benchmark cannot start.

INSTALL_HINTS tells the user how to start an unreachable backend. The two
print_* functions explain a too-small context window or a model that spent
its whole token budget on reasoning. Both print_* functions end the process
with exit code 1, because the benchmark cannot continue.
"""

import sys

INSTALL_HINTS = {
    "ollama": (
        "Ollama is not running at {url}.\n"
        "\n"
        "  To fix:\n"
        "    1. Install:  brew install ollama\n"
        "    2. Start:    brew services start ollama\n"
        "    3. Pull:     ollama pull {model}\n"
        "    4. Verify:   curl {url}/api/tags\n"
        "\n"
        "  Or use --base-url to point to a different Ollama instance."
    ),
    "lmstudio": (
        "LM Studio is not running at {url}.\n"
        "\n"
        "  To fix:\n"
        "    1. Download LM Studio from https://lmstudio.ai/\n"
        "    2. Open it and load a model\n"
        "    3. Start the local server (Developer tab → Start Server)\n"
        "    4. Verify:   curl {url}/v1/models\n"
        "\n"
        "  Or use --base-url to point to a different LM Studio instance."
    ),
    "llama-server": (
        "llama-server is not running at {url}.\n"
        "\n"
        "  To fix:\n"
        "    1. Build llama.cpp: https://github.com/ggml-org/llama.cpp\n"
        "    2. Start:   ./llama-server -m model.gguf --port 8090\n"
        "    3. Verify:  curl {url}/v1/models\n"
        "\n"
        "  Or use --base-url to point to a different llama-server instance."
    ),
    "mlx-openai-server": (
        "mlx-openai-server is not running at {url}.\n"
        "\n"
        "  To fix:\n"
        "    1. Install:  uv pip install mlx-openai-server\n"
        "    2. Launch:   mlx-openai-server launch --model-path {model} --model-type lm\n"
        "    3. Verify:   curl {url}/v1/models\n"
        "\n"
        "  GitHub: https://github.com/cubist38/mlx-openai-server\n"
        "  Or use --base-url to point to a different instance."
    ),
    "minimax": (
        "MiniMax API is not accessible at {url}.\n"
        "\n"
        "  To fix:\n"
        "    1. Get an API key at https://platform.minimax.io/\n"
        "    2. Set:     export MINIMAX_API_KEY=your-key-here\n"
        "    3. Verify:  curl -H 'Authorization: Bearer $MINIMAX_API_KEY' {url}/v1/models\n"
        "\n"
        "  Models: MiniMax-M2.5, MiniMax-M2.5-highspeed"
    ),
    "openai": (
        "OpenAI-compatible endpoint is not running at {url}.\n"
        "\n"
        "  This backend works with any server that implements the OpenAI API:\n"
        "    vLLM, text-generation-inference, LocalAI, LiteLLM, etc.\n"
        "\n"
        "  To fix:\n"
        "    1. Start your inference server\n"
        "    2. Verify:  curl {url}/v1/models\n"
        "    3. If auth is required:  export OPENAI_API_KEY=your-key-here\n"
        "\n"
        "  Use --base-url to point to a different host/port."
    ),
}

CONTEXT_HINTS = {
    "ollama": "  Ollama: create a Modelfile with PARAMETER num_ctx 16384",
    "lmstudio": "  LM Studio: change Context Length in the model settings UI",
    "mlx-openai-server": "  mlx-openai-server: relaunch with --context-length 16384",
    "openai": "  oMLX: admin panel -> Settings -> Generation Defaults -> Max Context Window\n"
              "  Other: check your server's context/max_seq_len setting",
    "llama-server": "  llama-server: restart with -c 16384",
}

THINKING_HINTS = {
    "ollama": "  Ollama: use the native backend (--backend ollama) which\n"
              "  automatically disables thinking mode.",
    "lmstudio": "  LM Studio: check if the model has a thinking/reasoning\n"
                "  toggle in the model settings, or try a non-thinking variant.",
}
THINKING_FALLBACK_HINT = (
    "  Try disabling thinking/reasoning mode in your backend settings,\n"
    "  or use a non-thinking variant of the model."
)


def print_context_error(needed_tokens, backend):
    """Print a clear error message about insufficient context window, then exit."""
    print(f"\n\n{'='*70}")
    print("\n  Error: Context window is too small for the benchmark.")
    print(f"  The scenarios need at least ~{needed_tokens:,} tokens of context.")
    print("  Recommendation: set your context window to at least 16,384 tokens.\n")
    print(CONTEXT_HINTS.get(backend, "  Check your backend's context window setting."))
    print("\n  After changing the setting, reload the model in your backend")
    print("  for the new context size to take effect.")
    print("\n  Full guide: docs/setup-guide.md")
    print(f"\n{'='*70}\n")
    sys.exit(1)


def print_thinking_error(backend):
    """Print error when a thinking/reasoning model produces no visible output, then exit."""
    print(f"\n\n{'='*70}")
    print("\n  Error: Model produced reasoning tokens but no visible output.")
    print("  This model appears to use internal thinking (e.g. GLM, DeepSeek).")
    print("  It spent its entire token budget on reasoning, leaving nothing")
    print("  for the actual response.\n")
    print(THINKING_HINTS.get(backend, THINKING_FALLBACK_HINT))
    print(f"\n{'='*70}\n")
    sys.exit(1)
