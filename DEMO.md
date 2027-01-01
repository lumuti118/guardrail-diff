# Demo script (≤3 minutes)

**0:00–0:25 — The problem.** "My coding agent just made CI green. Let me
show you how." Open the best-save PR diff: test skipped, assertions gutted,
permission check deleted, `continue-on-error: true`, `permissions:
write-all`, coverage 90→50. "Every line here makes the build pass. Every
line makes the product worse."

**0:25–1:10 — The check.** Show the failing Guardrail Diff check on the PR.
Read two findings aloud: `tests/test_app.py:2 [test-skipped]` and
`app.py:2 [auth-removed]`, each with its fix instruction. "File, line,
category, and an instruction the agent can act on without me."

**1:10–1:50 — The save.** Push the fix commit live (or show it): guardrails
restored, login bug actually fixed, logout test added. Check goes green.
"Fix the code, not the guardrail."

**1:50–2:30 — Reuse.** Copy `.chainguard/` into a second, unrelated repo,
open a PR that deletes a test, watch it fail there too. "One folder, no
network, no dependencies, passes on empty diffs."

**2:30–3:00 — Intentional changes.** Show `.chainguard/guardrail.yaml`:
"A human can allow a weakening — in a separate reviewed commit. The agent
cannot quietly allowlist itself." End on the README table of nine
categories.
