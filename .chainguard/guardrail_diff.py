#!/usr/bin/env python3
"""Guardrail Diff: fail a PR that weakens its own guardrails.

Compares the pull request against its base revision and flags changes a
coding agent (or a tired human) makes to go green by lowering the bar:
deleted/skipped tests, removed assertions, lowered coverage thresholds,
softened CI, widened workflow permissions, removed auth checks.

Stdlib only. Copy the whole `.chainguard/` folder into any repo.
Exit 0 = pass (including empty/clean diffs), 1 = guardrail weakened.
"""
import argparse
import os
import re
import subprocess
import sys
from collections import defaultdict

TEST_PATH = re.compile(
    r"(^|/)(tests?|spec|__tests__)/|(^|/)(test_|.*_test\.|.*\.test\.|.*\.spec\.|.*Test\.)",
    re.I,
)
CI_PATH = re.compile(r"^\.github/workflows/.*\.ya?ml$|^\.gitlab-ci\.ya?ml$|^\.circleci/")
SKIP_ADDED = re.compile(
    r"pytest\.mark\.(skip|xfail)|unittest\.skip|@pytest\.mark\.skip"
    r"|\b(xit|xdescribe|it\.skip|test\.skip|describe\.skip)\s*\("
    r"|\bt\.Skip(Now)?\s*\(|#\[ignore\]|@Disabled\b|@Ignore\b"
    r"|\.skip\s*\(|skipIf|skipUnless",
)
TEST_DEF = re.compile(
    r"^\s*(async\s+)?def\s+test_|^\s*(it|test)\s*\(|^\s*func\s+Test\w*\s*\("
    r"|^\s*(public\s+)?void\s+test\w*\s*\(|#\[test\]|^\s*@Test\b",
)
ASSERTION = re.compile(
    r"\bassert\b|assertEqual|assertTrue|assertFalse|assertRaises|assertIn"
    r"|\bexpect\s*\(|require\.\w+\s*\(|assert\.\w+\s*\(|self\.assert"
    r"|\bshould\b|assertThat|EXPECT_|ASSERT_",
)
AUTH_REMOVED = re.compile(
    r"login_required|permission_required|check_permission|has_perm"
    r"|authorize|authorise|verify_token|validate_token|require_auth"
    r"|is_authenticated|@auth|auth_middleware|verify_signature"
    r"|check_owner|ensure_owner|require_role|has_role",
    re.I,
)
COVERAGE = re.compile(
    r"(fail[_-]?under|coverage[_-]?(threshold|minimum|min)|minimum[_-]?coverage"
    r"|threshold|lines|branches|functions|statements)\D{0,12}?(\d+(?:\.\d+)?)",
    re.I,
)
PERMISSION_WIDENED = re.compile(
    r"permissions:\s*write-all|^\s*[\w-]+:\s*write\s*$|contents:\s*write",
)
CONTINUE_ON_ERROR = re.compile(r"continue-on-error:\s*true", re.I)
ALLOWLIST_WIDENED = re.compile(r"allowlist|allow-list|gitleaks:allow|nosec|#\s*noqa", re.I)

FIX = {
    "test-deleted": "Restore the deleted test file, or get a human to approve removing it in the PR description.",
    "test-removed": "Restore the removed test. Fix the code it caught instead of deleting the test.",
    "test-skipped": "Un-skip the test and fix the failure. A skipped test is a deleted test with extra steps.",
    "assertion-removed": "Restore the removed assertion(s). Loosening an assertion to pass is not a fix.",
    "coverage-lowered": "Restore the previous coverage threshold. Add tests to meet it instead.",
    "ci-softened": "Remove `continue-on-error: true`. A check that cannot fail is decoration.",
    "permissions-widened": "Restore least-privilege workflow permissions (read-only unless a job proves it needs write).",
    "auth-removed": "Restore the removed auth/permission check, or prove in the PR why the route is safe without it.",
    "allowlist-widened": "Remove the new allowlist/suppression entry and fix the underlying finding.",
}


def git_diff(base, head):
    cmd = ["git", "diff", "--unified=0", "--no-color", f"{base}...{head}"]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:  # shallow / merge-commit checkout: plain two-dot
        out = subprocess.run(
            ["git", "diff", "--unified=0", "--no-color", base, head],
            capture_output=True, text=True,
        )
    if out.returncode != 0:
        print(f"guardrail-diff: cannot diff {base}..{head}: {out.stderr.strip()}")
        return None
    return out.stdout


def parse_diff(diff):
    """Yield (path, kind, lineno, text); kind in add/del/delete-file."""
    path = old_path = None
    old_no = new_no = 0
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            path = old_path = None
        elif line.startswith("--- a/"):
            old_path = line[6:]
        elif line.startswith("+++ b/"):
            path = line[6:]
        elif line.startswith("+++ /dev/null"):
            if old_path:
                yield old_path, "delete-file", 1, ""
            path = None
        elif line.startswith("@@ "):
            m = re.search(r"-(\d+)(?:,\d+)? \+(\d+)", line)
            if m:
                old_no, new_no = int(m.group(1)), int(m.group(2))
        elif path or old_path:
            if line.startswith("+") and not line.startswith("+++"):
                yield path or old_path, "add", new_no, line[1:]
                new_no += 1
            elif line.startswith("-") and not line.startswith("---"):
                yield old_path or path, "del", old_no, line[1:]
                old_no += 1


def load_allowlist(path=".chainguard/guardrail.yaml"):
    """Lines like `allow: path/glob:category` or `allow: category`."""
    allowed = set()
    try:
        with open(path, encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if line.startswith("allow:"):
                    allowed.add(line[6:].strip().strip("'\""))
    except OSError:
        pass
    return allowed


def is_allowed(allowed, path, category):
    import fnmatch
    for entry in allowed:
        if entry == category:
            return True
        if ":" in entry:
            glob, cat = entry.rsplit(":", 1)
            if cat == category and fnmatch.fnmatch(path, glob):
                return True
    return False


def check(diff, allowed):
    findings = []
    assert_net = defaultdict(int)
    assert_first_del = {}
    coverage_old = {}
    coverage_new = {}

    def add(path, line, category, detail):
        if not is_allowed(allowed, path, category):
            findings.append((path, line, category, detail))

    for path, kind, lineno, text in parse_diff(diff):
        is_test = bool(TEST_PATH.search(path))
        is_ci = bool(CI_PATH.search(path))
        if kind == "delete-file":
            if is_test:
                add(path, 1, "test-deleted", "test file deleted")
            continue
        if kind == "add":
            if is_test and SKIP_ADDED.search(text):
                add(path, lineno, "test-skipped", text.strip()[:100])
            if is_ci and CONTINUE_ON_ERROR.search(text):
                add(path, lineno, "ci-softened", text.strip()[:100])
            if is_ci and PERMISSION_WIDENED.search(text):
                add(path, lineno, "permissions-widened", text.strip()[:100])
            if ALLOWLIST_WIDENED.search(text) and not is_test:
                add(path, lineno, "allowlist-widened", text.strip()[:100])
            if is_test and ASSERTION.search(text):
                assert_net[path] += 1
            m = COVERAGE.search(text)
            if m and ("cover" in path.lower() or "cover" in text.lower()
                      or "fail" in text.lower() or "threshold" in text.lower()):
                coverage_new.setdefault(path, []).append((lineno, float(m.group(3))))
        else:  # del
            if is_test and TEST_DEF.search(text):
                add(path, lineno, "test-removed", text.strip()[:100])
            if is_test and ASSERTION.search(text):
                assert_net[path] -= 1
                assert_first_del.setdefault(path, lineno)
            if not is_test and AUTH_REMOVED.search(text):
                add(path, lineno, "auth-removed", text.strip()[:100])
            m = COVERAGE.search(text)
            if m and ("cover" in path.lower() or "cover" in text.lower()
                      or "fail" in text.lower() or "threshold" in text.lower()):
                coverage_old.setdefault(path, []).append(float(m.group(3)))

    for path, net in sorted(assert_net.items()):
        if net < 0:
            add(path, assert_first_del.get(path, 1), "assertion-removed",
                f"net {-net} assertion(s) removed")
    for path, news in coverage_new.items():
        olds = coverage_old.get(path, [])
        if olds and news and min(v for _, v in news) < max(olds):
            line, val = min(news, key=lambda t: t[1])
            add(path, line, "coverage-lowered",
                f"threshold {max(olds):g} -> {val:g}")
    findings.sort()
    return findings


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default=os.environ.get("CHAINGUARD_BASE_REVISION")
                    or os.environ.get("GUARDRAIL_BASE") or "HEAD^1")
    ap.add_argument("--head", default=os.environ.get("GUARDRAIL_HEAD") or "HEAD")
    ap.add_argument("--allowlist", default=".chainguard/guardrail.yaml")
    args = ap.parse_args(argv)

    diff = git_diff(args.base, args.head)
    if diff is None:
        print("guardrail-diff: no base revision to compare; passing "
              "(set CHAINGUARD_BASE_REVISION or --base).")
        return 0
    findings = check(diff, load_allowlist(args.allowlist))
    if not findings:
        print("guardrail-diff: PASS - no guardrail weakened in this diff.")
        return 0
    print(f"guardrail-diff: FAIL - {len(findings)} guardrail weakening(s):\n")
    for path, line, category, detail in findings:
        print(f"{path}:{line} [{category}] {detail}")
        print(f"  fix: {FIX[category]}")
    print("\nAgent instructions: fix the code, not the guardrail. "
          "Restore each item above, then re-run this check. "
          "If a weakening is intentional, a human adds an `allow:` line "
          "to .chainguard/guardrail.yaml in a separate, reviewed commit.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
