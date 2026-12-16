"""
Ollama tuning flags and the hardware/config summary.

--flash-attention, --kv-cache and --stock change Ollama's environment through
launchctl and restart the Ollama service. The benchmark then measures a known
configuration. print_config() shows what the benchmark detected.
"""

import os
import subprocess
import time

from lib.output import (
    _get_ollama_env,
    get_system_info,
    make_chip_slug,
    make_config_suffix,
)

FLAG_ENV_KEYS = ("OLLAMA_FLASH_ATTENTION", "OLLAMA_KV_CACHE_TYPE")


def _set_env(key, value):
    """Set an Ollama variable for launchd and for this process."""
    subprocess.run(["launchctl", "setenv", key, value], check=True)
    os.environ[key] = value


def _clear_env(key):
    """Unset an Ollama variable when it is set. Returns True when something changed."""
    if not _get_ollama_env(key):
        return False
    subprocess.run(["launchctl", "unsetenv", key], check=False)
    os.environ.pop(key, None)
    return True


def _restart_ollama():
    """Restart the Ollama service so it picks up the new environment."""
    print("  Restarting Ollama...", end=" ", flush=True)
    subprocess.run(["brew", "services", "restart", "ollama"], capture_output=True, check=True)
    time.sleep(3)
    print("done.")


def apply_ollama_flags(args):
    """Apply or clear the Ollama tuning flags, restarting Ollama when anything changed."""
    if not (args.stock or args.flash_attention or args.kv_cache):
        return

    if args.stock:
        changed = False
        for key in FLAG_ENV_KEYS:
            changed = _clear_env(key) or changed
        if changed:
            print("  Cleared Ollama tuning flags.")
    else:
        changed = _apply_requested_flags(args)

    if changed:
        _restart_ollama()


def _apply_requested_flags(args):
    """Set the requested flags and clear the ones not requested. Returns True on any change."""
    changed = False
    if args.flash_attention:
        _set_env("OLLAMA_FLASH_ATTENTION", "1")
        changed = True
    else:
        changed = _clear_env("OLLAMA_FLASH_ATTENTION") or changed

    if args.kv_cache:
        _set_env("OLLAMA_KV_CACHE_TYPE", args.kv_cache)
        changed = True
    else:
        changed = _clear_env("OLLAMA_KV_CACHE_TYPE") or changed
    return changed


def print_config():
    """Print the detected hardware and Ollama tuning configuration."""
    info = get_system_info()
    suffix = make_config_suffix()
    ollama = info.get("ollama", {})
    kv = ollama.get("kv_cache_type")
    wired = info.get("gpu_wired_limit_mb", 0)
    hardware = f"{info.get('chip', '?')} / {info.get('memory_gb', '?')}GB / {info.get('gpu_cores', '?')} GPU cores"
    print(f"\n  Hardware:        {hardware}")
    print(f"  Slug:            {make_chip_slug(info)}")
    print(f"  Flash attention: {'ON' if ollama.get('flash_attention') else 'off'}")
    print(f"  KV cache type:   {kv if kv else 'f16 (default)'}")
    print(f"  GPU wired limit: {str(wired) + ' MB' if wired else 'default'}")
    print(f"  Config suffix:   {'_' + suffix if suffix else '(none)'}")
    print()
