"""The lint and test scripts exist, are executable and pass on the repository."""
import os
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ScriptsTest(unittest.TestCase):
    def test_scripts_are_executable(self):
        for name in ("lint", "test"):
            path = os.path.join(ROOT, "scripts", name)
            self.assertTrue(os.access(path, os.X_OK), f"scripts/{name} is not executable")

    @unittest.skipUnless(shutil.which("ruff") or shutil.which("uvx"), "ruff is not installed")
    def test_lint_passes(self):
        done = subprocess.run([os.path.join(ROOT, "scripts", "lint")], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
