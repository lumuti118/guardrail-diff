# Guardrail Diff

**A Chainguard Check that fails the PR when your coding agent goes green by
lowering the bar instead of fixing the code.**

Agents are great at making CI pass. Sometimes they do it by deleting the
failing test, skipping it, loosening the assertion, dropping the coverage
threshold, adding `continue-on-error: true`, widening workflow permissions,
or quietly removing the auth check that was in the way. Every one of those
diffs is green. Every one is a regression.

Guardrail Diff compares the pull request against its base revision
(`CHAINGUARD_BASE_REVISION`) and fails with `file:line`, the weakening
category, and a fix instruction written for the agent to act on:

```
tests/test_app.py:2 [test-skipped] @pytest.mark.skip(reason='flaky')
  fix: Un-skip the test and fix the failure. A skipped test is a deleted test with extra steps.
app.py:2 [auth-removed] check_permission(req.user)
  fix: Restore the removed auth/permission check, or prove in the PR why the route is safe without it.
.github/workflows/ci.yml:2 [permissions-widened] permissions: write-all
  fix: Restore least-privilege workflow permissions (read-only unless a job proves it needs write).

Agent instructions: fix the code, not the guardrail. Restore each item above,
then re-run this check.
```

## What it catches

| Category | Trigger |
|---|---|
| `test-deleted` | a test file is deleted |
| `test-removed` | a test function/case definition is removed |
| `test-skipped` | `pytest.mark.skip/xfail`, `it.skip`, `t.Skip`, `#[ignore]`, `@Disabled`, … added |
| `assertion-removed` | net assertions removed from a test file |
| `coverage-lowered` | coverage / fail-under threshold number goes down |
| `ci-softened` | `continue-on-error: true` added to a workflow |
| `permissions-widened` | `permissions: write-all` or a `*: write` scope added |
| `auth-removed` | auth/permission check line removed from non-test code |
| `allowlist-widened` | new allowlist / `nosec` / `noqa` suppression added |

Clean diffs and empty diffs pass. No network access, no dependencies,
Python stdlib only.

## Use it (copy one folder)

Copy the `.chainguard/` folder into your repository root. That's it —
`ci.yaml` declares the check, `guardrail_diff.py` is the whole engine.

```yaml
# .chainguard/ci.yaml
version: 1
environment:
  packages: [python-3.13, git]
checks:
  guardrail-diff:
    trigger: [presubmit]
    script: |
      python3 .chainguard/guardrail_diff.py
```

Run it locally against any two revisions:

```sh
python3 .chainguard/guardrail_diff.py --base origin/main
```

## Intentional weakenings

Sometimes removing a test is correct. A human records that decision in
`.chainguard/guardrail.yaml`, in a separate reviewed commit:

```yaml
allow: tests/legacy/**:test-deleted
allow: assertion-removed
```

The agent cannot quietly allowlist itself in the same PR that weakens the
guardrail — the allowlist change is visible, reviewed, and attributable.

## Best save

See `examples/best-save/` and the linked pull request: an agent "fixes" a
failing login test by skipping it, gutting its assertions, removing the
permission check, and softening CI. Guardrail Diff fails the PR with six
findings. The follow-up commit restores every guardrail, fixes the login
bug for real, adds a logout test — and the check passes.

## Develop

```sh
python3 -m unittest discover -s tests -v
```

MIT licensed. Built for Checkmate (WeMakeDevs × Chainguard Checks),
track: Keep Your Agent in Check.
