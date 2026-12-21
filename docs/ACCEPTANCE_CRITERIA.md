# Acceptance and Definition of Done

Create a review record in the PR or implementation report. Give **each** functional
case and engineering row a status and evidence (command and result, inspected
path and invariant, fixture, or dated primary source). Split mixed results.
Code presence alone cannot establish a pass.

| Status | Required meaning |
| --- | --- |
| PASS | Verified within the stated scope with evidence |
| FAIL | Requirement unmet, include reproduction and impact |
| PARTIAL | Identify verified and outstanding portions |
| NOT VERIFIED | Evidence unavailable, explain blocker and next check |
| N/A | Inapplicable, include justification |

## Feature-specific functional acceptance

Before implementation, replace the example with observable business outcomes.
Include normal behavior, boundaries, failures, costs and side effects. For a
bug, reproduce the original failure with an automated test wherever practical.

| ID | Given | When | Expected | Actual and evidence | Status |
| --- | --- | --- | --- | --- | --- |
| F1 | Complete auction defaults with integer fields as decimal strings | Validate through runner | Same accepted settings, no writes | Pending execution | NOT VERIFIED |

## Generic engineering acceptance

| ID | Verify | Status | Evidence or rationale |
| --- | --- | --- | --- |
| E1 | Trace callers and reuse, separation, scope, interfaces and ADR need | | |
| E2 | Names, types, errors, invalid or missing data, maintainability | | |
| E3 | Valid defaults, precedence, complete workflow payloads and invalid overrides | | |
| E4 | Provider evidence, validation, timeouts, retries, throttling and fallback | | |
| E5 | Exact money, costs once, caps, boundary rounding, provenance and uncertainty | | |
| E6 | Account budgets, deduplication, cache validity, partial results and resource use | | |
| E7 | Isolation, concurrency, atomicity, interruption, retention and recovery | | |
| E8 | Least privilege, redaction, escaping, URLs, shell safety and licensing | | |
| E9 | Structured outcomes, timing, exclusion reasons, usage and delivery evidence | | |
| E10 | Deterministic unit, integration and mocked end-to-end regression tests | | |
| E11 | Full quality command, coverage review, dependency checks and CI wiring | | |
| E12 | Compatibility of CLI, storage, workflows, reports and deployment rollback | | |
| E13 | Actual diff and new files reviewed for correctness, extensibility, reliability, performance and security | | |
| E14 | Documentation, operator changes, risks and manual follow-up recorded | | |

## Definition of Done

A change is complete only when functional outcomes and applicable standards
are satisfied, regression tests exist, gates pass, existing functionality is
preserved, security and reliability have been reviewed, documentation and
configuration instructions are current, and evidence and limitations are
reported. Resolve deficiencies and recheck. A blocked check is never a pass.
Do not call a release production-ready with any unresolved Critical or High defect.

## Implementation report

For every nontrivial change report all thirteen items, combining related items
when clear. Link the evidence record where useful.

1. Implementation summary and scope
2. Architectural decisions and alternatives
3. Files and components changed
4. Feature acceptance by ID
5. Engineering acceptance by ID
6. Tests added or modified
7. Actual commands, results, coverage and failed or blocked checks
8. Configuration and secret requirements
9. Security, reliability and resource implications
10. Compatibility, migration and rollback
11. Known issues and unverified assumptions with severity
12. Remaining manual verification and owner or prerequisite
13. Deployment readiness and blockers

Critical means immediate material exposure, loss or unauthorized transactions.
High covers credible major security, financial or state-integrity harm.
Medium covers bounded incorrectness, degraded service or verification gaps.
Low covers minor maintainability or usability debt.
