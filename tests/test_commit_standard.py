"""
Tests for the commit title standard the README gives contributors.

The README's contributor block must show a title that passes the copied
commit-messages checker, and must say where the standard is and how to
run the check.

Run with:  python3 -m unittest
"""

import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / ".claude" / "skills" / "commit-messages"
CHECKER = SKILL / "commit_messages.py"
README = (ROOT / "README.md").read_text()


def check_title(title):
    return subprocess.run(
        [sys.executable, str(CHECKER), "title", title],
        capture_output=True, text=True,
    )


def contributor_block():
    start = README.index("## Contribute Your Results")
    return README[start:README.index("\n## ", start + 1)]


class CommitStandardTest(unittest.TestCase):
    def test_skill_folder_is_copied(self):
        self.assertTrue((SKILL / "SKILL.md").is_file())
        self.assertTrue(CHECKER.is_file())

    def test_copied_checker_selftest_passes(self):
        done = subprocess.run(
            [sys.executable, str(CHECKER), "selftest"],
            capture_output=True, text=True,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_readme_commit_and_pr_titles_pass_the_check(self):
        block = contributor_block()
        commit = re.search(r'git commit -m "([^"]+)"', block).group(1)
        pr = re.search(r'gh pr create --title "([^"]+)"', block).group(1)
        for title in (commit, pr):
            self.assertEqual(title, "feat(results): add <hardware> results")
            done = check_title(title)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_old_results_title_is_rejected(self):
        self.assertNotEqual(check_title("results: my hardware").returncode, 0)

    def test_readme_names_the_standard_and_the_check(self):
        block = contributor_block()
        self.assertIn(".claude/skills/commit-messages/", block)
        self.assertIn("commit_messages.py title", block)


if __name__ == "__main__":
    unittest.main()
