"""
Hardware and OS facts of the current machine, for self-documenting results.

Result files are shared for community comparison. They carry the chip, core
counts, memory and Ollama tuning flags. They never carry anything that
identifies the user: no hostname, URL, username, IP or serial number.

On macOS most values come from sysctl, which is instant. The GPU core count
comes from system_profiler (~300ms) because sysctl does not expose it.
"""

import os
import platform
import subprocess


def _sysctl(key):
    """Read a single sysctl value. Returns None on failure."""
    try:
        return subprocess.check_output(
            ["sysctl", "-n", key], stderr=subprocess.DEVNULL,
        ).decode().strip()
    except (subprocess.SubprocessError, FileNotFoundError):
        return None


def _get_ollama_env(key):
    """Read an Ollama env var. Checks os.environ first, then launchctl.

    Users set these via 'launchctl setenv' which Ollama picks up on restart,
    but the bench.py process only inherits them if they were also exported
    in the shell. Checking launchctl covers both cases.
    """
    val = os.environ.get(key)
    if val:
        return val
    try:
        result = subprocess.check_output(
            ["launchctl", "getenv", key], stderr=subprocess.DEVNULL,
        ).decode().strip()
        return result if result else None
    except (subprocess.SubprocessError, FileNotFoundError):
        return None


def _sysctl_int(key, scale=1):
    """Read an integer sysctl value, divided by scale. Returns None when missing or not a number."""
    raw = _sysctl(key)
    if not raw:
        return None
    try:
        return int(raw) // scale
    except ValueError:
        return None


def _gpu_cores():
    """GPU core count from system_profiler: the #1 differentiator for Metal inference."""
    try:
        sp_output = subprocess.check_output(
            ["system_profiler", "SPDisplaysDataType"],
            stderr=subprocess.DEVNULL,
        ).decode()
        for line in sp_output.splitlines():
            if "Total Number of Cores" in line:
                return int(line.split(":")[-1].strip())
    except (subprocess.SubprocessError, FileNotFoundError, ValueError):
        return None
    return None


# info key -> (sysctl key, divisor)
SYSCTL_FIELDS = {
    "memory_gb": ("hw.memsize", 1024 ** 3),  # bytes -> GB
    "cpu_cores": ("hw.ncpu", 1),
    "cpu_cores_performance": ("hw.perflevel0.logicalcpu", 1),
    "cpu_cores_efficiency": ("hw.perflevel1.logicalcpu", 1),
}


def _darwin_info():
    """Chip, memory, core counts and GPU facts of a Mac."""
    info = {}
    chip = _sysctl("machdep.cpu.brand_string")
    if chip:
        info["chip"] = chip
    for name, (key, scale) in SYSCTL_FIELDS.items():
        value = _sysctl_int(key, scale)
        if value is not None:
            info[name] = value
    gpu_cores = _gpu_cores()
    if gpu_cores is not None:
        info["gpu_cores"] = gpu_cores
    # The GPU wired limit affects whether large models hit swap. The default is ~75% of
    # physical memory; users raise it with: sudo sysctl iogpu.wired_limit_mb=8192
    wired_limit = _sysctl_int("iogpu.wired_limit_mb")
    if wired_limit is not None:
        info["gpu_wired_limit_mb"] = wired_limit
    return info


def get_system_info():
    """
    Collect hardware and OS specs for the current machine.

    WHAT WE COLLECT (and why):
      - chip: "Apple M1 Max", the primary hardware identifier
      - gpu_cores: 24, differentiates M1 Pro 14-core vs 16-core, etc.
                   This is the #1 factor for Metal inference performance.
      - cpu_cores: 10, total CPU cores (affects prefill on some engines)
      - cpu_cores_performance: 8, P-cores (fast cores)
      - cpu_cores_efficiency: 2, E-cores (background cores)
      - memory_gb: 64, unified memory size (determines max model size)
      - gpu_wired_limit_mb: 8192, GPU wired memory limit (if changed from default)
      - os_version: "26.2", macOS version
      - arch: "arm64", architecture
      - ollama.flash_attention: "1", if OLLAMA_FLASH_ATTENTION is set
      - ollama.kv_cache_type: "q4_0", if OLLAMA_KV_CACHE_TYPE is set

    WHAT WE DON'T COLLECT:
      - hostname, which identifies the user
      - base_url, which is useless for comparison and could leak custom URLs
      - username, IP, serial number: obvious privacy concerns
    """
    info = {
        "os": platform.system(),
        "os_version": platform.mac_ver()[0] or platform.release(),
        "arch": platform.machine(),
    }
    if platform.system() == "Darwin":
        info.update(_darwin_info())

    # Ollama environment settings that affect inference performance.
    # These are set via: launchctl setenv OLLAMA_FLASH_ATTENTION 1
    ollama_settings = {}
    fa = _get_ollama_env("OLLAMA_FLASH_ATTENTION")
    if fa:
        ollama_settings["flash_attention"] = fa
    kv = _get_ollama_env("OLLAMA_KV_CACHE_TYPE")
    if kv:
        ollama_settings["kv_cache_type"] = kv
    if ollama_settings:
        info["ollama"] = ollama_settings
    return info
