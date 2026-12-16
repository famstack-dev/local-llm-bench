#!/usr/bin/env python3
"""Size limits for the Python code: a file has at most 400 lines of code, a
function at most 40, and a module at most 12 import statements. Imports of the
standard library do not count: the limit keeps a module's dependencies on the
project and on third-party code few.

Used by scripts/lint, with or without file arguments (the default is the whole
repository). Code lines are the lines that are not blank, comments or docstrings.
It uses the standard library only, because contributors need nothing installed.
"""
import ast
import importlib.util
import pathlib
import sys
import sysconfig

MAX_FILE = 400
MAX_FUNCTION = 40
MAX_IMPORTS = 12
DEFAULT_PATHS = ["bench.py", "compare.py", "results-table.py", "lib", "scripts", "tests"]


def docstring_lines(tree):
    """Return the 1-based line numbers that docstrings occupy."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            value = getattr(first, "value", None)
            if isinstance(first, ast.Expr) and isinstance(value, ast.Constant) and isinstance(value.value, str):
                found.update(range(first.lineno, first.end_lineno + 1))
    return found


def code_lines(lines, tree):
    """Return the 1-based line numbers that hold code: not blank, comment or docstring."""
    skipped = docstring_lines(tree)
    return {
        n for n, text in enumerate(lines, 1)
        if text.strip() and not text.strip().startswith("#") and n not in skipped
    }


def imported_module(node):
    """Return the top-level module name that an import statement loads."""
    name = node.names[0].name if isinstance(node, ast.Import) else node.module or ""
    return name.split(".")[0]


def is_stdlib(name):
    """Tell whether `name` is built in or lives in the standard library folder."""
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return False
    if spec is None:
        return False
    stdlib = sysconfig.get_paths()["stdlib"]
    return spec.origin in ("built-in", "frozen") or str(spec.origin).startswith(stdlib)


def check_file(path):
    """Return one message per limit that the file at `path` exceeds."""
    text = pathlib.Path(path).read_text(encoding="utf-8")
    lines = text.splitlines()
    tree = ast.parse(text, filename=str(path))
    code = code_lines(lines, tree)
    problems = []
    if len(code) > MAX_FILE:
        problems.append(f"{path}: {len(code)} lines of code (limit {MAX_FILE})")
    imports = sum(
        isinstance(node, (ast.Import, ast.ImportFrom)) and not is_stdlib(imported_module(node)) for node in tree.body
    )
    if imports > MAX_IMPORTS:
        problems.append(f"{path}: {imports} imports (limit {MAX_IMPORTS})")
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            size = len([n for n in code if node.lineno <= n <= node.end_lineno])
            if size > MAX_FUNCTION:
                problems.append(
                    f"{path}:{node.lineno}: function {node.name} has {size} lines of code (limit {MAX_FUNCTION})"
                )
    return problems


def python_files(paths):
    for arg in paths:
        path = pathlib.Path(arg)
        yield from [path] if path.is_file() else sorted(path.rglob("*.py"))


def main(argv):
    problems = []
    for file in python_files(argv or DEFAULT_PATHS):
        problems += check_file(file)
    for line in problems:
        print(line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
