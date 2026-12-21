# 0001 Shared local and CI checks

Accepted 2026-12-21 for this branch.

## Context and problem

The original CI compiled code, ran unittest and checked a fixed YAML list.
Optional checks diverged from local practice. An auction payload defect
escaped despite correct YAML because dispatch used a different representation.

## Alternatives

A pytest migration or a second type checker would duplicate established
discovery and mypy coverage. A pre-commit hook alone can be bypassed and
would require advisory network access during commits. Workflow-only checks
would make local diagnosis harder.

## Decision and consequences

Keep unittest, mypy and Ruff. Use one Linux shell entry point in the existing
read-only CI workflow. Pin development tools separately. Run offline tests,
validate real dispatch and YAML paths, lint Actions with ShellCheck and
actionlint, and query advisories for both lock files. Coverage.py reports
branches and missing lines. Review changes against measured risk before
setting any threshold. No mandatory hooks.

The advisory gate requires network availability. actionlint 1.7.12 rejects
[GitHub's queue setting](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency).
Match only its exact diagnostic in run-job.yml and assert the full concurrency
mapping in test_shared_reservations. Dropping the queue could displace pending
jobs. Remove the exception when the parser supports it. Review pinning on
tool upgrades and revisit coverage policy after several representative changes.
See [baseline evidence](../DEVELOPMENT_STATUS.md).
