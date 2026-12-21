# Contributing

## Start from a clean context

Use Python 3.12 on Linux x86-64 (or WSL) for parity with CI. Start with
`git status -sb` and `git log -1 --oneline`. Confirm the branch contains the
intended job and preserve local edits. A new coding agent MUST read
[AGENTS.md](AGENTS.md) first. Give it the business outcome, examples, non-goals,
constraints and authorization boundaries. No earlier chat or assistant plugin is
required. Trace a relevant YAML file through the registry to its job and tests.

## Authority and workflow

1. [Engineering standards](docs/ENGINEERING_STANDARDS.md) define technical policy.
   [Acceptance criteria](docs/ACCEPTANCE_CRITERIA.md) define evidence and completion.
   AGENTS adds mandatory process for agents. Both humans and agents follow the
   analyze, design, implement, verify, review and report sequence there.
2. [Architecture](docs/ARCHITECTURE.md) describes current behavior.
   [Accepted decisions](docs/decisions/) preserve rationale. Propose changes to
   policy explicitly if they conflict. Do not infer policy from a legacy exception.
3. [Status](docs/DEVELOPMENT_STATUS.md) records audit evidence and gaps.
   [Roadmap](docs/ROADMAP.md) is future work. README and GITHUB_SETUP cover operation.
   Historical reviews are snapshots. Reconcile drift against code and tests in the PR.

Use a focused topic branch. Record acceptance examples and risks in the issue
or PR before implementation. Reproduce bugs first. Separate mechanical formatting
from behavior changes in review. Inspect `git diff`, `git diff --cached` and new
files. Include the [implementation report](docs/ACCEPTANCE_CRITERIA.md#implementation-report)
in the PR. Reviewers check the evidence, negative cases and rollback plan.
Correct findings and rerun affected gates before merge.

## Reproduce CI

From the repository root in a fresh environment, with no application credentials:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock -r requirements-dev.lock
python -m pip install --no-deps --no-build-isolation .
bash tools/quality.sh
```

Repeat the last command after edits. Reinstall after packaging changes. The gate
checks dependency consistency, formatting, lint, types, shell and workflow syntax,
compilation, unittest discovery with branch coverage and every job YAML. It
clears environment inputs and disables dotenv for application checks. An audit
hook blocks accidental Python network connections during tests. This is no
sandbox for untrusted code. Use isolated runners, mocks and temporary storage.
Never run a live job or --dry-run for CI. Installation needs package and release
downloads. The final pip-audit checks both complete pin lists against public
advisories. Advisory failures or unreachable services must be resolved and rerun.

For quick iteration use `PYTHONPATH=src python -m tools.offline_tests` or
`ruff format path/to/changed.py`. Review uncovered lines in the coverage report.
Update runtime pins with pyproject constraints. Refresh tool and transitive pins
in a clean Linux environment, keep shared packages in requirements.lock, inspect
the dependency diff and rerun installation and the gate. Do not edit version
constraints just to silence an advisory.

## Required checks for maintainers

After the workflow has reported once, open Settings → Rules → Rulesets,
create a branch ruleset targeting the default branch, require a pull request,
review and status checks, and select **Engineering quality** from GitHub Actions.
Require the branch to be current or use the merge queue. Block force pushes
and deletion. See [GitHub rules](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets).

**Before enforcement**, test on a disposable branch with synthetic state.
Both production and preview accounting push directly to the default branch.
A PR or status rule can prevent those pushes and lose usage or alert records.
Move state off the protected branch or arrange a separately reviewed,
tightly scoped state writer first. Never grant broad bypass to contributors or
all Actions. Confirm a failing PR cannot merge, a passing PR can, and state
writes still work. Only authorized maintainers may enable enforcement.
