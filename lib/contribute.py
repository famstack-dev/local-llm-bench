"""
The "contribute your results" instructions printed after a full run.

The text depends on whether the checkout is the upstream repository (the
reader must fork it first) or already a fork.
"""

import subprocess

from lib.output import make_chip_slug, make_model_slug

UPSTREAM = "famstack-dev/local-llm-bench"


def is_fork(script_dir):
    """True when the origin remote is not the upstream repository."""
    try:
        remote_url = subprocess.check_output(
            ["git", "remote", "get-url", "origin"],
            stderr=subprocess.DEVNULL, cwd=script_dir,
        ).decode().strip()
    except (subprocess.SubprocessError, FileNotFoundError):
        return False
    return UPSTREAM not in remote_url


def print_contribute_prompt(args, script_dir):
    """Print the git and gh commands that turn the saved results into a pull request."""
    chip_slug = make_chip_slug()
    backend_key = args.backend_label or args.backend
    model_slug = make_model_slug(args.model_label or args.model)
    branch = f"results/{chip_slug}"

    print(f"\n{'='*70}")
    print("\n  Want to contribute your results?\n")

    if not is_fork(script_dir):
        print("  You cloned the repo directly. Fork it first:\n")
        print(f"  gh repo fork {UPSTREAM} --clone=false")
        print("  git remote set-url origin https://github.com/<you>/local-llm-bench.git\n")

    print("  Then commit and open a PR:\n")
    print(f"  git checkout -b {branch}")
    print("  git add results/")
    print(f"  git commit -m \"results: {chip_slug} {backend_key} {model_slug}\"")
    print(f"  git push -u origin {branch}")
    print(f"  gh pr create --title \"results: {chip_slug}\" \\")
    print(f"    --body \"Benchmark results from {chip_slug} using {backend_key}\"")
    print("\n  Your numbers will be added to the comparison table at")
    print("  https://famstack.dev/guides/mlx-vs-gguf-apple-silicon")
    print(f"\n{'='*70}\n")
