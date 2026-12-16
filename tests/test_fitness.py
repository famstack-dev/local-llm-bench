"""scripts/fitness.py reports files, functions and import lists that exceed the size limits."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FITNESS = os.path.join(ROOT, "scripts", "fitness.py")


def run_fitness(source):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "sample.py")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(source)
        return subprocess.run([sys.executable, FITNESS, path], capture_output=True, text=True)


class FitnessTest(unittest.TestCase):
    def test_small_module_passes(self):
        done = run_fitness("import os\n\n\ndef f():\n    return os.sep\n")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_long_function_fails(self):
        body = "".join(f"    x{i} = {i}\n" for i in range(41))
        done = run_fitness("def f():\n" + body)
        self.assertEqual(done.returncode, 1)
        self.assertIn("function f", done.stdout + done.stderr)

    def test_long_file_fails(self):
        done = run_fitness("".join(f"x{i} = {i}\n" for i in range(401)))
        self.assertEqual(done.returncode, 1)
        self.assertIn("lines of code", done.stdout + done.stderr)

    def test_many_imports_fail(self):
        done = run_fitness("".join(f"import m{i}\n" for i in range(13)))
        self.assertEqual(done.returncode, 1)
        self.assertIn("imports", done.stdout + done.stderr)

    def test_comments_and_blank_lines_are_not_code(self):
        done = run_fitness("# c\n\n" * 500 + "x = 1\n")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_repository_passes(self):
        done = subprocess.run([sys.executable, FITNESS], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_lint_script_runs_fitness_check(self):
        with open(os.path.join(ROOT, "scripts", "lint"), encoding="utf-8") as handle:
            self.assertIn("scripts/fitness.py", handle.read())


if __name__ == "__main__":
    unittest.main()
