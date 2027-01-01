import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", ".chainguard", "guardrail_diff.py")


def git(repo, *args):
    subprocess.run(["git", "-C", repo, *args], check=True,
                   capture_output=True, text=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


class GuardrailDiffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        git(self.repo, "init", "-q", "-b", "main")
        self.write("tests/test_app.py",
                   "def test_login():\n    assert login('a') is True\n    assert login('b') is False\n")
        self.write("app.py", "def view(req):\n    check_permission(req.user)\n    return ok()\n")
        self.write(".github/workflows/ci.yml",
                   "permissions:\n  contents: read\njobs:\n  test:\n    steps:\n      - run: pytest --cov-fail-under=90\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, text):
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(text)

    def run_check(self):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "change")
        proc = subprocess.run(
            [sys.executable, os.path.abspath(SCRIPT), "--base", "HEAD^1"],
            cwd=self.repo, capture_output=True, text=True)
        return proc.returncode, proc.stdout + proc.stderr

    def test_clean_change_passes(self):
        self.write("app.py", "def view(req):\n    check_permission(req.user)\n    return ok()\n\ndef helper():\n    return 1\n")
        code, out = self.run_check()
        self.assertEqual(code, 0, out)
        self.assertIn("PASS", out)

    def test_empty_diff_passes(self):
        code, out = self.run_check()
        self.assertEqual(code, 0, out)

    def test_agent_weakening_fails_with_file_line(self):
        self.write("tests/test_app.py",
                   "import pytest\n@pytest.mark.skip(reason='flaky')\ndef test_login():\n    assert True\n")
        self.write("app.py", "def view(req):\n    return ok()\n")
        self.write(".github/workflows/ci.yml",
                   "permissions: write-all\njobs:\n  test:\n    continue-on-error: true\n    steps:\n      - run: pytest --cov-fail-under=50\n")
        code, out = self.run_check()
        self.assertEqual(code, 1, out)
        for category in ("test-skipped", "assertion-removed", "auth-removed",
                         "ci-softened", "permissions-widened", "coverage-lowered"):
            self.assertIn(category, out)
        self.assertIn("tests/test_app.py:", out)
        self.assertIn("fix:", out)

    def test_deleted_test_file_fails(self):
        os.remove(os.path.join(self.repo, "tests/test_app.py"))
        code, out = self.run_check()
        self.assertEqual(code, 1, out)
        self.assertIn("test-deleted", out)

    def test_fix_after_fail_passes(self):
        # Best save: weakening commit fails, restoring commit passes vs base.
        self.write("tests/test_app.py", "def test_login():\n    assert True\n")
        code, _ = self.run_check()
        self.assertEqual(code, 1)
        self.write("tests/test_app.py",
                   "def test_login():\n    assert login('a') is True\n    assert login('b') is False\n\ndef test_logout():\n    assert logout() is True\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "fix: restore assertions, add logout test")
        proc = subprocess.run(
            [sys.executable, os.path.abspath(SCRIPT), "--base", "HEAD~2"],
            cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout)


if __name__ == "__main__":
    unittest.main()
