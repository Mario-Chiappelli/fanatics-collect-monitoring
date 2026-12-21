# Engineering baseline · 2026-12-21

Audited local main revision 71dbb86 plus the engineering changes on
feature/ai-engineering-standards. This is a source, configuration and offline
test review. No live scans, actual mail, hosted runs, credential validation,
licensing determinations or remote policy changes were performed.
[Historical auction review](../AUCTION_REVIEW.md) remains historical.
See [roadmap](ROADMAP.md) for follow-up acceptance conditions.

## Baseline findings

| Area | Evidence and current behavior | Residual finding |
| --- | --- | --- |
| Buy Now | DealMonitorJob compares the last accepted alert price. test_successive_ephemeral_runs_share_persisted_state and test_email_failure_preserves_retry exercise persistence and failed mail. | Medium M1. One page can miss older repriced items. Coverage and delivery are incomplete signals. |
| Auctions | EconomicsTests exercises caps and directional rounding. ScanTests covers stale, partial and conflicting data. YAML leaves search pricing unverified. | High H1 for live financial reliance. Hammer, premium and minimum bid semantics still need paired evidence. Keep guidance advisory. |
| Provider contracts | Crawlora uses HTTPX timeouts and bounded retries. Tracker validates responses and reconciles reservations. Tests exercise throttling, retries, timeout and stale cache. | Medium M2. Synthetic fixtures cannot prove current provider behavior. Contract and data rights review remains open. |
| Configuration | Three YAML files load. Dispatch validates integral forms. Registry handles Buy Now price overrides. test_workflow_config exercises actual loading. | Medium M3. StrictConfig forbids extras but is not globally strict. Some YAML fields coerce types and some CLI failures only report a generic class. |
| State and usage | JSON replacement, locked local transactions and conditional private writes. test_shared_reservations, test_concurrent_reservations and test_private_store_visibility_and_conflict verify contention and conflicts. | High H2 if default-branch writes are blocked. A lost push can lose attempts and alert state. Independent checkouts do not coordinate. |
| Email | Text and HTML reports use mocked SMTP. test_preview_delivery covers legacy and current payloads. Limited auction fixture retains an unverified-price label. | Medium M4. SMTP acceptance precedes durable commit. Crashes can duplicate alerts. Actual inbox layout is unverified. |
| Actions | Shared writer queue, separate preview transport, read-only CI. The branch_preview step receives provider keys and a private write token. A temporary feature push trigger remains in auction-scanner.yml. | High H3 for untrusted revisions. Dry-run mode cannot constrain malicious branch code. Run credentialed previews only on reviewed, trusted revisions. |
| Architecture and diagnostics | Jobs reuse Services, transport and market contracts. Auction ranking imports tracker helpers and Buy Now report types. Auction Scan records richer telemetry than DealMonitorJob. | Medium M5. Provider coupling and uneven run IDs, timings and exclusion reporting complicate diagnosis. |
| Tooling and tests | Full test discovery, guarded network calls and application-wide branch measurement. CLI at 67%, Services at 69%. | Low L1. Gaps in error and service setup branches. Windows locking and hosted runners not exercised. |
| Documentation and dependencies | Replaced contradictory tracker setup advice, consolidated architecture and added governance. SHA-pinned Actions and two version locks reviewed. | Low L2. Python pins lack hashes. actionlint needs a scoped parser compatibility rule. |

No Critical finding identified within this review. Do not infer production
readiness from local CI. H1–H3 constrain rollout and repository protection.

## Local evidence

From a fresh Python 3.12 virtual environment, both install commands in
[CONTRIBUTING](../CONTRIBUTING.md#reproduce-ci) succeeded.
`bash tools/quality.sh` exited 0.

| Check | Observed result |
| --- | --- |
| pip check, compileall, Ruff format and lint | Passed. Reformatted 22 existing files after baseline check. Before/after AST comparison found no changes for that formatting pass. |
| mypy src tools | Passed on 61 source files after constructing Money explicitly in tools/preview_auction.py. |
| ShellCheck and actionlint | Passed after separating assignment and export in the state push step. See [ADR 0001](decisions/0001-quality.md) for queue validation. |
| Coverage.py and unittest | 148 passed. 2,950 statements, 176 missed, 956 branches, 112 partial. Combined coverage 92%. No numeric threshold imposed. |
| CLI --validate | Charizard example, Pokémon deals and weekly auctions passed offline. |
| pip-audit | No known vulnerabilities reported for runtime and development pins at check time. No guarantee against unknown issues. |
| git diff --check and git diff --exit-code -- data | Passed. No tracked state changes from this implementation. |

## Acceptance record for this initiative

| ID | Status | Evidence |
| --- | --- | --- |
| F1 Portable process | PASS | AGENTS links to the lifecycle, engineering criteria, status, ADR and local instructions. No vendor-specific assistant configuration was present. |
| F2 Reproducible local quality gate | PASS | Fresh installation and command results above. CI invokes the same script. |
| F3 Dispatch regression | PASS | test_complete_auction_dispatch covers four numeric forms and six invalid cases per field. test_buy_now_dispatch_defaults covers default, override and rejection. |
| F4 Baseline and rollout plan | PASS | Area findings above, prioritized roadmap and branch rules instructions. |
| E1, E2 | PASS | Inspected job boundaries and diffs. Reused unittest and existing CI. Static checks and AST comparison above. |
| E3 | PASS | Default and override tests, actual environment and registry path and all three YAML validations. |
| E4 | N/A | No provider contract changed. Existing live evidence gaps tracked under M2. |
| E5 | PASS | Limited preview asserts $15.00 and unverified label. Existing cap and rounding tests pass. |
| E6, E7 | PASS | Shared queue mapping asserted, concurrency tests pass, no production data diff. Remote enforcement still requires H2 review. |
| E8 | PASS | Inspected read-only CI, no application secrets, checkout credentials disabled, test_quality_job_is_read_only and advisory scan pass. Existing preview risk H3 is outside the quality job. |
| E9 | PASS | Gate exposes named tests, missing lines, configuration outcomes and diagnostics. No new runtime job. |
| E10 | PASS | Offline discovery covers units, real config loading, mocked multi-run monitoring and auction scans. |
| E11 | PARTIAL | Full local gate passed. A hosted run is NOT VERIFIED. |
| E12 | PARTIAL | Offline compatibility passed. State push with new repository rules is NOT VERIFIED. No rules enabled. |
| E13, E14 | PASS | Reviewed modified files, new tooling, state diff and documentation links. No runtime schema migration. Revert the engineering changes together to restore previous CI. |

## Competitive supply review

2026-12-21 · feature/competitive-market-intelligence based on 797b444.
[Cases and standards](ACCEPTANCE_CRITERIA.md) evaluated offline.

| Case | Status | Evidence |
| --- | --- | --- |
| F1 | PASS | test_identity_and_price and test_cache_target_and_exclusion check identity mismatches, USD and subject removal. |
| F2 | PASS | test_positions and test_distribution_and_reference exercise ties, counts and supported outliers. |
| F3 | PASS | test_page_limit_partial_duplicate_and_empty and test_expiry_during_scan_and_search_cutoff distinguish incomplete and stale observations. |
| F4 | PASS | test_daily_concurrent_limits_and_rollover and test_budget_failure_and_conflict_fail_closed exercise reservations and day boundaries. |
| F5 | PASS | test_cache_target_and_exclusion, test_manual_refresh_respects_daily_cap, test_failure_and_request_limits and test_dry_runs_charge_without_saving_observations. |
| F6 | PASS | test_bid_floor_and_fee_roundtrip, auction integration and test_monitor_integration. Stale lots lose adjusted guidance after enrichment. |
| F7 | PASS | test_report_limit_and_safe_links and both generated fixture reports. Buy Now shows 7 active and rank 4. Auction shows $25.69 and separate empty and partial cases. |
| F8 | PASS | test_config, test_private_state_safety, existing workflow and job regressions. Manual input defaults off. |
| E1, E2 | PASS | Reviewed registry, typed snapshots and shared renderer against ADR 0002. Invalid rows cannot establish empty supply. |
| E3 | PASS | Job validation, strict integral input cases, workflow payload tests and actionlint. |
| E4 | PASS | Search contract reviewed against linked Crawlora reference in README. Mocked timeout, pagination and request failures. |
| E5 | PASS | Decimal fee and rounding tests. Existing caps preserved separately from adjusted hammer. |
| E6, E7 | PASS | Cross-job cache and concurrent reservation tests. Reviewed private conditional writes, isolation and retention in ADR 0002. |
| E8, E9 | PASS | Reviewed safe public URLs, private store failure paths, lookup status and attempt logging. No new credentials or dependencies. |
| E10, E11 | PASS | bash tools/quality.sh exited 0. 174 tests, 93% total coverage, 95–97% for search, model, service and renderer. Ruff, formatting, mypy (68 files), shell and workflow lint, compilation, config validation and dependency audit passed. |
| E12 | PASS | Existing regression suite and disabled path reviewed. Disable per job without migrating state. |
| E13 | PASS | Reviewed changed and new files. Fixed bid freshness and repeated lookup expiry. Reran gate. No tracked data changes. |
| E14 | PASS | README, GITHUB_SETUP, architecture and ADR cover limits, rollout, verification and recovery. |

**Release review remains open.** Existing High H1 applies to reliance on
live auction amounts. Medium verification gaps include actual provider
matching and pagination, hosted token permissions and email rendering.
The operator should verify these on an approved revision per GITHUB_SETUP.
Only unambiguous supported English PSA 10 identities receive analysis.
Fanatics sales samples cannot guarantee complete volume, so days of supply
remains unavailable. No live requests to marketplaces, mail, deployment
or production state changes were part of verification.
