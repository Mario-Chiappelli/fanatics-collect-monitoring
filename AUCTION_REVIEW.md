# Auction Opportunity Scanner acceptance review

> Historical review. The subsequent two-phase scanner uses the updated limits in [README](README.md#weekly-auction-scanner).

**Hold production rollout.** The manual scanner passes offline regression and calculation tests. Active auction pricing remains unverified. Restrict credentialed previews to trusted revisions. No paid calls, workflow dispatches, live emails, commits or merges were performed for this review.

## Post-fix assessment

| Category | PASS | PARTIAL | FAIL | N/A |
|---|---:|---:|---:|---:|
| Functional requirements | 12 | 3 | 0 | 0 |
| Acquisition budget and financial calculations | 15 | 1 | 0 | 0 |
| API integration and efficiency | 16 | 4 | 0 | 0 |
| Card identity and valuation | 15 | 0 | 0 | 0 |
| Persistence and concurrency | 7 | 5 | 0 | 0 |
| Email presentation | 16 | 3 | 0 | 0 |
| GitHub Actions | 11 | 6 | 0 | 0 |
| Software architecture | 13 | 1 | 0 | 0 |
| Security and reliability | 10 | 1 | 0 | 0 |
| Observability | 12 | 5 | 0 | 0 |
| Regression testing and documentation | 13 | 0 | 0 | 0 |
| **Total** | **140** | **29** | **0** | **0** |

PASS means supported by inspection or an offline test within the stated scope. PARTIAL records a remaining limitation or missing external evidence. The attached checklist is reproduced below in order. The six financial scenarios are reported separately.

## Findings and severity

| Severity | Finding | Disposition |
|---|---|---|
| High | The current hammer at the effective ceiling could appear actionable without a higher permissible bid. Stale, anomalous or conflicting data could support estimates. | Fixed in ranking, job and economics. Tests cover the ceiling, incompatible grade, stale bid and outlier. |
| High | Concurrent local Crawlora reservations could overwrite each other. | Fixed for one shared filesystem with a locked read, update and atomic replace. Separate deployments still need coordinated accounting. |
| Medium | A malformed search row could discard valid siblings. Short pages and missing observations obscured coverage. | Fixed with row validation, partial flags, run IDs, counters and timed outcomes. |
| Medium | A pending scheduled run could be displaced by a manual dispatch. | Shared runner now requests [maximum queueing](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency). Hosted acceptance remains open. |
| Medium | Rounding only the final valuation limit could allow a cent too much after invoice rounding. | Fixed by flooring affordable all-in cost before solving for hammer. |
| Low | Zero-result production mail and limited previews made notification behavior unclear. | Suppress empty production mail, preserve explicit previews and provide five fixtures. |

### Remaining risks

- **High — pricing.** [Crawlora's completed listing](https://crawlora.net/docs/fanatics-collect/fanaticscollect-listing) shows an $11 bid and $13.20 sale, consistent with the [Fanatics premium](https://support.fanaticscollect.com/frequently-asked-questions-r1I0QA7plg). This does not establish active search or detail semantics. The default omits max_price, checks search against detail or detail plus one premium, and marks event scans partial. The cap guarantees only modeled costs. Enter applicable taxes and expenses conservatively. No automatic tax calculation.
- **High — untrusted revisions.** Preview code receives provider keys and the private tracker token to reserve shared credits. A malicious revision could access private data or change state despite dry-run logic. Restrict dispatch and credentials to reviewed code. For untrusted contributors, isolate accounting behind a trusted service or use separate sandbox credentials and state before allowing previews.
- **Medium — accounting and availability.** Crawlora charges are estimated. Interrupted runners, failed pushes, different state directories, provider billing changes or other consumers can cause drift. Jobs can wait behind each other. The ledger cannot guarantee a provider-wide limit. Check balances before retrying failed persistence.
- **Medium — live coverage.** Confirm vault delivery, event extensions, statuses, supported title variants, next bid fields and weekly links. Retrieval age cannot detect upstream stale data. A missing minimum below the ceiling still permits a theoretical candidate with a warning. Verify the next bid on the lot.
- **Medium — Actions.** Dispatch registration, secret scopes, branch protection, job serialization and persistence require a hosted run. GitHub documents [manual registration](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow) and [input limits](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax).
- **Low — presentation.** Phone-width browser inspection passed. Inbox clipping, dark mode and mobile clients remain untested. Some accounting fields depend on tracker availability.

No unresolved critical finding was identified.

## Changes reviewed and corrected

Paths below are relative to the repository. The working tree includes the original implementation and review changes.

- Under src/automation/jobs/auction, config.py, discovery.py, economics.py, job.py, ranking.py and report.py cover validated dispatch limits, cost ceilings, quote checks, freshness, telemetry and reporting. configs/jobs/fanatics-weekly-auctions.yaml holds defaults.
- Under src/automation/clients, crawlora/budget.py, crawlora/client.py and crawlora/fanatics/auctions.py cover reservations, precision and page recovery. pokemon_price_tracker/budget.py, cache.py and provider.py cover reconciliation, snapshot ordering and reuse metrics.
- Under src/automation, storage/json_store.py and storage/private.py share the lock. core/services.py passes budget information. The registry, Fanatics client and models, tracker identity, shared analysis and email helpers integrate the job. Lint cleanup also touches __main__.py, core/config.py, jobs/fanatics/enrichment.py and existing tests.
- .github/workflows/auction-scanner.yml, run-job.yml and ci.yml handle manual inputs, shared execution and offline validation. .gitignore excludes lock files. README.md, ARCHITECTURE.md and GITHUB_SETUP.md cover operations. tests/test_auction.py and tools/preview_auction.py contain checks and fixtures.

## Verification

With Python 3.12 and PYTHONPATH=src, python -m unittest discover -s tests passed 109 tests, including 24 auction tests. All three job YAML files passed python -m automation --config PATH --validate. Ruff check passed for the repository, mypy src passed for 54 source files and git diff --check passed. Both preview commands ran offline. SMTP assertions used test doubles.

### Calculation evidence

test_acceptance_matrix uses 20% premium, 20% markup, $150 cap and no other costs. With no quoted minimum, the current bid is the model basis. Values are USD. The valuation column is calculated independently for comparison. The scanner skips external valuation on over-budget rows.

| Hammer | Resale | All-in | Capital limit | Valuation limit | Effective limit | Observed outcome |
|---:|---:|---:|---:|---:|---:|---|
|100.00|180.00|120.00|125.00|125.00|125.00|Eligible|
|125.00|180.00|150.00|125.00|125.00|125.00|Review only, no room for higher bid|
|125.01|200.00|150.02|125.00|138.88|125.00|Excluded before tracker|
|100.00|130.00|120.00|125.00|90.27|90.27|Insufficient markup|
|30.00|60.00|36.00|125.00|41.66|41.66|Eligible|
|40.00|240.00|48.00|125.00|166.66|125.00|Eligible, capital binds|

test_expenses_and_invalid_money models $9 estimated tax plus $2 expenses on a $100 hammer. Total cost is $131.00, capital ceiling $115.83, net proceeds $159 and potential profit $28 after 10% plus $3 resale fees on $180. It checks 100 adjacent prices and rejects nonfinite, negative, zero and sub-cent hammer inputs. test_bids covers missing bids. A quoted $125 minimum from below is allowed, $125.01 is excluded.

### Concurrency and consumption

Both callers enter the same reusable workflow concurrency group with cancellation disabled. One runs while the other waits, then reads current state. Local runs sharing a directory lock each ledger transaction. test_shared_reservations permitted exactly 7 of 32 competing reservations across 8 workers. test_concurrent_reservations covers tracker credits and test_private_store_visibility_and_conflict checks private storage. Concurrent refreshes can still spend two reservations. These tests do not simulate separate GitHub machines.

- Crawlora defaults to 30 attempts per scan including retries, 500 rows and 20 detail calls. One event, five full pages and 20 details would use 26 attempts without retries. The default 1,800 monthly attempt ledger protects 10% and 17 scheduled searches per day when allocating details. Successful responses are a proxy for billed credits.
- Tracker defaults to 15 new lookups, limit one, two credits per attempt including eBay data. Expect up to 30 credits without retries at those defaults, potentially 60 with one connection retry per lookup, subject to the shared 90 daily budget. Cache hits can cost zero. Larger configured searches can cost more. Metadata reconciles reservations. Live dry runs also consume credits.
- Default report cap is 25. All four run limits and result count are dispatch inputs. Buy Now remains at its existing $59.99 search limit.

### Offline previews

Run `python -m tools.preview_auction` to regenerate HTML and plain text under .local-data/email-previews/. Generated files stay local. The rejected sample shows suppression of failed lots.

[Multiple](.local-data/email-previews/auction.html) · [Successful](.local-data/email-previews/auction-success.html) · [Missing](.local-data/email-previews/auction-missing.html) · [Rejected](.local-data/email-previews/auction-rejected.html) · [Zero](.local-data/email-previews/auction-zero.html) · [375 px Chrome capture](.local-data/email-previews/auction-mobile.png)

## Remaining manual verification, in order

1. Review the revision, restrict dispatch and credential access to trusted code, verify private repository visibility and token scope. Check the six secrets and PPT_STATE_REPOSITORY in GITHUB_SETUP.md. Keep automatic auctions disabled.
2. Obtain approval for provider spend before any live request. Use a private test environment and the README dry-run command with max_crawlora_requests 3, max_details 1, max_new_lookups 0 and max_listings 100. Keep verified_search_price unverified. If no relevant lot appears, stop before extending the allowance.
3. Privately compare same-UUID [auction](https://crawlora.net/docs/fanatics-collect/fanaticscollect-auctions), search and detail fields with marketplace displays for an opening lot, bid lot and extension. Record UTC times, USD hammer, starting price, premium, next minimum, close, link and vault status. Never commit payloads. Only set hammer or premium_included after consistent evidence and verify inclusive boundaries. If detail differs from hammer, keep rollout blocked and update parsing.
4. With approval, allow one uncached known PSA 10 lookup. Compare the account delta to metadata and logged reservations. Check the benchmark, grade, printing and timestamp. Verify the cache on a repeat using isolated writable test state, since dry runs skip snapshot writes.
5. After reviewed workflow registration on the default branch or a private staging repository, dispatch with dry run on and email preview off. Check the queue with a Buy Now preview, compare before and after ledgers and verify no history or snapshot writes. Verify a trusted non-default revision forces preview even when dry run is unchecked. Confirm failed accounting pushes surface errors before retrying.
6. Enable explicit email preview for an authorized recipient. Inspect multipart source, links, long multi-card layout and missing values in Gmail and mobile. Verify no real zero-result send. Reassess the high risks before any production dispatch.

## Item-level evidence

Test names without a path refer to tests/test_auction.py or the existing tracker, automation and budget suites. Module names refer to the paths listed above.

### 1. Functional requirements

| ID | Requirement | Status | Evidence or limit |
|---|---|---|---|
| 1.1 | Auction scanner operates independently of the existing Buy Now monitor. | PASS | Registry has separate auction and deal monitor factories and job IDs. |
| 1.2 | Scanner can be initiated manually through GitHub Actions. | PARTIAL | auction-scanner.yml defines workflow_dispatch. Registration and execution remain untested. |
| 1.3 | No automatic auction schedule has been introduced. | PASS | Only workflow_dispatch appears in test_dispatch. |
| 1.4 | Active weekly auctions are discovered dynamically. | PASS | FanaticsClient.auctions reads live event rows on each scan. |
| 1.5 | The default behavior selects the next closing auction. | PASS | select sorts by effective close then URN and slices one by default. |
| 1.6 | Overlapping live auctions are handled correctly. | PASS | test_modes_and_extension covers multiple modes. _search rotates pages among events. |
| 1.7 | Future, preview, and closed auctions are excluded. | PASS | Auction.closing requires LIVE, WEEKLY, started and a valid window. |
| 1.8 | Extended bidding is handled appropriately. | PARTIAL | test_modes_and_extension accepts an active extension and rejects expired windows. Live timer behavior remains unconfirmed. |
| 1.9 | English PSA 10 Pokémon cards are correctly identified. | PASS | eligible checks category, English subcategory, PSA and grade 10 locally. |
| 1.10 | Vault eligibility is verified where supported by marketplace data. | PARTIAL | AuctionJob._lot requires populated vault metadata. Delivery eligibility needs checkout evidence. |
| 1.11 | Search terms are configurable. | PASS | AuctionConfig.terms validates and normalizes YAML and dispatch terms. |
| 1.12 | Default search terms include IR, SIR, and ALT ART. | PASS | Both config and workflow default to IR, SIR and ALT ART. |
| 1.13 | Equivalent rarity terminology is recognized. | PASS | test_terms covers aliases and avoids counting special illustration rare as IR. |
| 1.14 | Search results are deduplicated by listing identity. | PASS | _search keys marketplace plus UUID. test_accounting records one duplicate. |
| 1.15 | Existing Buy Now requirements remain unchanged. | PASS | Buy Now YAML and caller are unchanged. Existing regression suite passed. |

### 2. Acquisition budget and financial calculations

| ID | Requirement | Status | Evidence or limit |
|---|---|---|---|
| 2.1 | Maximum acquisition cost is configurable and defaults to $150. | PASS | Economics and dispatch default to 150.00. test_dispatch overrides to 99.95. |
| 2.2 | Acquisition ceiling includes buyer premium and applicable additional costs. | PASS | acquisition includes premium and fixed expenses. Taxes require user estimates. |
| 2.3 | Buyer premium is configurable and defaults to 20%. | PASS | Economics.buyer_premium defaults to 0.20. test_hard_cap varies premiums. |
| 2.4 | Minimum target markup is configurable and defaults to 20%. | PASS | minimum_markup defaults to 0.20. Dispatch converts 25 percent to 0.25. |
| 2.5 | Current hammer bid is distinguished from total acquisition cost. | PASS | Bids.current and Estimate.cost are separate fields in report.listing. |
| 2.6 | Starting price is correctly handled for listings without bids. | PASS | test_bids exercises bid_count zero and starting price fallback. |
| 2.7 | Next permissible bid is considered when explicitly available. | PASS | test_multiple_next_quotes_use_highest_and_cap_prevents_lookups checks competing minimums. |
| 2.8 | Premium is never applied twice. | PARTIAL | check_bids applies one premium to detail hammer. Live field basis remains unverified. |
| 2.9 | Maximum capital-based bid is calculated correctly. | PASS | test_acceptance_matrix confirms a 125 hammer cap at 150 all-in. |
| 2.10 | Maximum valuation-based bid is calculated correctly. | PASS | valuation_limit floors affordable net proceeds first. 100 adjacent resale prices tested. |
| 2.11 | Effective maximum bid is the lower of those two ceilings. | PASS | Estimate.effective takes min of capital and valuation. Both bind in the matrix. |
| 2.12 | Maximum bid calculations account for configured expenses. | PASS | test_expenses_and_invalid_money checks fixed acquisition costs and both resale fees. |
| 2.13 | Monetary calculations use appropriate decimal precision. | PASS | Decimal parsing, cent validation and upward cost rounding protect boundaries. |
| 2.14 | Maximum theoretical bid is rounded downward. | PASS | down floors nonnegative ceilings. Matrix confirms 41.66. |
| 2.15 | Potential profit is clearly distinguished from guaranteed or realized profit. | PASS | HTML and text label resale estimates and potential profit with verification guidance. |
| 2.16 | Auction bids are never automatically submitted. | PASS | FanaticsClient only reads listings and events. No bid submission path. |

### 3. API integration and efficiency

| ID | Requirement | Status | Evidence or limit |
|---|---|---|---|
| 3.1 | Existing Crawlora client is reused. | PASS | Services.crawlora supplies the existing transport with a run limit. |
| 3.2 | Existing Pokémon Price Tracker client is reused. | PASS | build_auction calls Services.tracker. |
| 3.3 | API authentication follows existing conventions. | PASS | Existing HTTP clients inject keys. No auction-specific credential scheme. |
| 3.4 | Crawlora auction discovery uses documented endpoints. | PASS | FanaticsClient calls fanaticscollect/auctions then search and listing with WEEKLY. |
| 3.5 | Search and listing price semantics are verified against representative API responses. | PARTIAL | Only a completed example corroborates bid and sale amounts. No paired live sample. |
| 3.6 | Server-side filters are used wherever reliable. | PASS | query filters event, category, language and grade. test_verified_filter gates max_price. |
| 3.7 | Search results are filtered before expensive enrichment requests. | PASS | _search applies identity, title and quote checks ahead of detail calls. |
| 3.8 | Overbudget cards do not consume external valuation credits. | PASS | test_limits_before_market and the 125.01 case verify zero tracker calls. |
| 3.9 | Search pagination is bounded and correctly implemented. | PASS | _search bounds pages at 24 and rows at 500 by default. Client validates page number. |
| 3.10 | Truncated or incomplete search results are explicitly identified. | PASS | test_caps_and_partial and malformed sibling test verify partial flags. |
| 3.11 | Pokémon Price Tracker requests specify explicit limits. | PASS | TrackerClient.cards bounds limit to 1–5 and forces 1 for product ID. |
| 3.12 | Known-card valuation requests consume the expected two credits. | PARTIAL | Mocked metadata reports two. Actual account billing needs confirmation. |
| 3.13 | Unnecessary raw price history is not requested. | PASS | cards sets includeEbay and omits price history. |
| 3.14 | Actual credit consumption is recorded. | PARTIAL | DailyBudget records reported totals when available. Crawlora only counts attempts and successful responses. |
| 3.15 | Per-run API budgets are configurable. | PASS | Dispatch and YAML expose request, detail, listing and tracker lookup limits. |
| 3.16 | Shared daily provider budgets are enforced. | PARTIAL | Tracker reserves daily. Crawlora has monthly and daily detail controls. Disconnected ledgers cannot coordinate. |
| 3.17 | HTTP errors and timeouts are handled appropriately. | PASS | test_network_retry_exhaustion and tracker transient error tests bound failures. |
| 3.18 | Rate-limit responses do not trigger unbounded retries. | PASS | Tracker pauses on 429. Crawlora honors bounded delays and defers long waits. |
| 3.19 | External provider failure does not unnecessarily terminate the entire scan. | PASS | Optional tracker failures retain other references. Invalid pages skip one event. Provider outage stops that source. |
| 3.20 | Automated tests do not consume live API credits. | PASS | MockTransport, temporary stores and mocked notification delivery were used. |

### 4. Card identity and valuation

| ID | Requirement | Status | Evidence or limit |
|---|---|---|---|
| 4.1 | Existing card identity resolution logic is reused. | PASS | TrackerProvider and ranking both reuse parse_title. |
| 4.2 | Cards are matched using name, set, number, language, and printing. | PASS | resolve and compatible check product attributes including variant and conflicting set size. |
| 4.3 | Incorrect and ambiguous identity matches are rejected. | PASS | test_ambiguous_bounded_and_no_permanent_negative_cache and contradiction tests reject unsafe matches. |
| 4.4 | PSA 10 data is not conflated with other grades or grading companies. | PASS | normalize_grade reads salesByGrade.psa10. test_expired_or_unreliable rejects grade 9. |
| 4.5 | Market data is shared across listings of the same card and grade. | PASS | test_accounting confirms two reuses for three same-card listings. |
| 4.6 | Smart Market Price is the configurable primary valuation benchmark. | PASS | AuctionConfig.benchmark defaults to smart_price with four alternatives. |
| 4.7 | Alternative valuations remain independently accessible. | PASS | Candidate.prices retains separate medians, ladder and Fanatics references. |
| 4.8 | Missing valuations are not interpreted as zero. | PASS | Scan.evaluate omits missing prices and assigns no trade without primary support. |
| 4.9 | Historical transaction counts are not misrepresented as recent sales. | PASS | Preview separates historical count from estimated recent sales. |
| 4.10 | Card-level sales velocity is not mistaken for PSA 10-specific liquidity. | PASS | normalize_grade takes dailyVolume7Day only from the PSA 10 bucket. |
| 4.11 | Valuation freshness and confidence are retained. | PASS | MarketData stores confidence, updated_at and retrieved_at. |
| 4.12 | Stale market data is clearly identified. | PASS | test_ranking_and_uncertainty sends stale primary data to review. |
| 4.13 | Anomalous valuations are flagged. | PASS | Outlier flag blocks smart price. A spread of 20 percent or more raises a separate warning. |
| 4.14 | Unsupported valuations do not produce misleading profitability estimates. | PASS | test_expired_or_unreliable confirms suppressed estimates. Stale primary benchmarks lack valuation ceilings. |
| 4.15 | Ranking is deterministic and explainable. | PASS | Candidate.sort_key orders markup, grade activity, confidence, recency and listing ID. |

### 5. Persistence and concurrency

| ID | Requirement | Status | Evidence or limit |
|---|---|---|---|
| 5.1 | Existing identity and valuation caches are reused. | PASS | Both jobs construct TrackerProvider using the same private TrackerCache keys. |
| 5.2 | Cache lookups are deduplicated within each execution. | PASS | test_private_cache_duplicate_cards_and_new_lookup_limit checks one cards request. |
| 5.3 | Cache expiration is configurable. | PASS | TrackerConfig supplies market_data_cache_ttl_hours, default auction value 24. |
| 5.4 | Cache state persists appropriately across executions. | PASS | Private storage tests and two provider instances demonstrate reuse. |
| 5.5 | Auction and Buy Now workflows safely share market data. | PASS | Shared identity and product variant grade keys include compatibility checks. |
| 5.6 | Concurrent workflow executions cannot corrupt shared state. | PARTIAL | Shared Actions queue and file locks protect cooperative writers. Hosted overlap was not exercised. |
| 5.7 | Concurrent executions cannot independently exceed the configured daily credit budget. | PARTIAL | Both concurrent reservation tests pass on shared storage. Independent working copies can overspend. |
| 5.8 | Lost updates and conflicting persistence operations are prevented. | PARTIAL | Identity comparison, newer snapshot protection and private SHA conflicts guard writes. Interrupted Git pushes can lose attempts. |
| 5.9 | Failed writes are handled appropriately. | PARTIAL | Atomic replace and explicit conflict errors avoid silent resets. No recovery journal for a failed ledger push. |
| 5.10 | Feature branch executions cannot modify production state. | PARTIAL | Preview suppresses history and cache updates. Shared accounting changes and a write-capable private token remain. |
| 5.11 | Auction results are not suppressed by Buy Now notification deduplication. | PASS | test_real_runs_can_send_same_lot_twice bypasses Buy Now notification state. |
| 5.12 | Restricted third-party data is not exposed in the public repository. | PASS | Private store visibility checks and synthetic fixtures keep provider snapshots outside tracked public files. |

### 6. Email presentation

| ID | Requirement | Status | Evidence or limit |
|---|---|---|---|
| 6.1 | Existing HTML email framework and visual styling are reused. | PASS | report imports layout, heading, card_header, tracker and comparison_bars. |
| 6.2 | Auction reports are visually distinguishable from Buy Now reports. | PASS | Weekly Auctions header and hammer metrics distinguish the report. |
| 6.3 | Current bid is prominently displayed. | PASS | First summary cell shows hammer or opening price. |
| 6.4 | Estimated all-in acquisition cost is prominently displayed. | PASS | Second cell shows acquisition with premium and expenses. |
| 6.5 | Effective maximum bid is prominently displayed. | PASS | Highlighted third cell shows effective max bid. test_repeated_preview_no_job_state checks the label. |
| 6.6 | Remaining theoretical bidding room is calculated correctly. | PASS | Bid room subtracts the known next bid or fallback basis from effective ceiling. |
| 6.7 | Estimated resale value and potential gross profit are displayed. | PASS | auction-success shows 42.50 resale and 16.10 potential profit. |
| 6.8 | Market valuation bars use a consistent scale. | PASS | comparison_bars receives acquisition and references together for a shared scale per lot. |
| 6.9 | Relevant liquidity and confidence metrics are displayed. | PASS | Tracker block shows grade history, recent volume and confidence when available. |
| 6.10 | Auction event and available closing information are displayed. | PASS | Event label and scheduled or extended close use Eastern time. |
| 6.11 | Stale bid and valuation information are distinguishable. | PARTIAL | Separate stale flags exist. Bid age measures retrieval time and cannot detect upstream lag. |
| 6.12 | Risk indicators are supported by actual data. | PASS | Scan.evaluate derives flags from trend, confidence, spread, age and next-bid availability. |
| 6.13 | Listing links point to the correct auction listings. | PARTIAL | UUID and weekly path are validated and rebuilt. Live destination was not opened. |
| 6.14 | Missing data does not break rendering. | PASS | auction-missing renders without a supported primary valuation. |
| 6.15 | Partial scan coverage is clearly indicated. | PASS | render prints partial reasons. Multi-card preview demonstrates missing coverage. |
| 6.16 | HTML and plain-text alternatives are provided. | PASS | Notification includes body and html. Existing preview MIME tests pass. |
| 6.17 | Email remains readable on mobile devices. | PARTIAL | 375 px Chrome rendering fits the sample. Gmail and native inboxes untested. |
| 6.18 | Local HTML previews are available without API calls or email transmission. | PASS | tools.preview_auction generated five HTML and text pairs offline. |
| 6.19 | Zero-result behavior follows the established notification preferences. | PASS | test_malformed_sibling_and_silent_zero confirms no real zero-result send. Explicit previews can show zero. |

### 7. GitHub Actions

| ID | Requirement | Status | Evidence or limit |
|---|---|---|---|
| 7.1 | A separate auction scanner workflow exists. | PASS | .github/workflows/auction-scanner.yml calls run-job.yml. |
| 7.2 | Workflow is discoverable and manually dispatchable once properly registered on the default branch. | PARTIAL | Manual trigger and branch condition inspected. Registration depends on default branch publication. |
| 7.3 | Workflow inputs are validated. | PASS | test_dispatch exercises typed inputs, invalid money and overrides. |
| 7.4 | Search terms can be overridden. | PASS | search_terms splits comma-separated input then validates each term. |
| 7.5 | Maximum acquisition cost can be overridden. | PASS | maximum_acquisition_cost is a required decimal string. |
| 7.6 | Minimum markup can be overridden. | PASS | minimum_markup_percent is bounded and divided by 100. |
| 7.7 | Auction selection mode can be overridden. | PASS | Choice options match Mode literals. |
| 7.8 | Result and API budget limits can be configured appropriately. | PASS | max_results plus four API and coverage controls flow through Dispatch.apply. |
| 7.9 | Required repository secrets are correctly referenced. | PARTIAL | Workflow maps provider, private store and SMTP secrets. Repository provisioning unverified. |
| 7.10 | Secrets cannot appear in logs. | PARTIAL | CLI sanitizes exceptions and summaries avoid raw payloads. Privileged branch code can bypass this. |
| 7.11 | Workflow permissions follow least-privilege principles. | PARTIAL | Preview uses read-only contents, isolated mail and usage jobs. Private storage credential still allows writes. |
| 7.12 | Dry-run behavior is preserved. | PASS | Repeated preview test verifies no notification history or direct SMTP send. Usage persists. |
| 7.13 | Non-default branch safeguards are correctly enforced. | PASS | Default branch guard and reusable workflow force preview on other branches. |
| 7.14 | Feature branch execution is supported without interference with production. | PARTIAL | Preview shares credits, queue and private credential. Only trusted revisions are safe. |
| 7.15 | Email preview behavior is explicit and intentional. | PASS | email_preview defaults true and gates separate delivery during dry runs. |
| 7.16 | Workflow failures produce understandable diagnostics. | PASS | Job summary includes partial reasons and outcome. CLI reports sanitized exception types. |
| 7.17 | Existing scheduled Buy Now execution remains unaffected. | PARTIAL | Caller and cron unchanged. Shared queue and allowances can delay or reduce enrichment. |

### 8. Software architecture

| ID | Requirement | Status | Evidence or limit |
|---|---|---|---|
| 8.1 | Job orchestration is separated from business logic. | PASS | AuctionJob orchestrates discovery, Scan, estimate and render. |
| 8.2 | HTTP communication is separated from response parsing and market analysis. | PASS | Client transport, weekly Pydantic models and ranking are separate. |
| 8.3 | Auction-specific financial calculations are isolated and reusable. | PASS | economics.py implements pure functions over Economics and Decimal. |
| 8.4 | Existing common components are reused rather than duplicated. | PASS | Registry, Services, storage, analysis, templates and notifications are reused. |
| 8.5 | Configuration is centralized. | PASS | AuctionConfig validates job YAML and dispatch values in one place. |
| 8.6 | Responsibilities between modules are clearly defined. | PASS | discovery selects and validates, ranking assesses, report presents. |
| 8.7 | Naming is consistent and meaningful. | PASS | capital_limit, valuation_limit and effective distinguish the ceilings. |
| 8.8 | Public interfaces are typed where appropriate. | PASS | Typed job, config, candidate, quote and estimate interfaces passed mypy. |
| 8.9 | Dependencies are injected or otherwise mockable. | PASS | Tests inject clock, HTTP transport, provider, storage and notifier. |
| 8.10 | Functions and classes are reasonably scoped. | PASS | Job splits execution, summary, scan, search and lot processing. |
| 8.11 | No unnecessary abstractions or dependencies were introduced. | PASS | No dependency changes. Existing storage transaction moved to common store. |
| 8.12 | Dead code and obsolete implementation paths are removed. | PARTIAL | Removed duplicate lock implementation. Legacy text preview support remains for older branches. No exhaustive dead code analysis. |
| 8.13 | Existing project engineering conventions are followed. | PASS | Registry, configuration and unittest style match the other job. |
| 8.14 | Future monitoring jobs can reuse relevant components. | PASS | Reusable transaction, request counters and email helpers have no weekly dependency. |

### 9. Security and reliability

| ID | Requirement | Status | Evidence or limit |
|---|---|---|---|
| 9.1 | API keys and email credentials are securely managed. | PARTIAL | Secrets come from environment and isolated mail job. Branch trust remains required. |
| 9.2 | Externally sourced HTML content is safely escaped. | PASS | report escapes event, labels, warnings and notice. Shared header handles titles. |
| 9.3 | Listing and image URLs are validated. | PASS | eligible validates HTTPS host, UUID and path. Shared thumbnail helper filters images. |
| 9.4 | Workflow inputs cannot introduce shell command injection. | PASS | Workflow transports toJSON inputs via environment and parses with Pydantic. |
| 9.5 | Request timeouts are configured. | PASS | Crawlora uses 20 second timeout and 10 second connect. Tracker timeout is configured in Services. |
| 9.6 | Retries are bounded. | PASS | Crawlora allows three attempts. Tracker retries a connection failure once. |
| 9.7 | Malformed API responses are handled without crashing unrelated processing. | PASS | test_malformed_sibling_and_silent_zero preserves a valid sibling beside a malformed row. |
| 9.8 | Missing timestamps, prices, and identifiers are handled defensively. | PASS | Auction.closing, eligible and check_bids reject insufficient or contradictory inputs. |
| 9.9 | Logs distinguish failed, skipped, and successfully completed executions. | PASS | execute logs failed, skipped_mail, sent or preview from finally with partial reasons. |
| 9.10 | No sensitive data or restricted third-party responses are committed. | PASS | Reviewed changed files and synthetic fixtures. No live responses or credentials added. |
| 9.11 | No automated bidding or marketplace purchasing functionality has been introduced. | PASS | Only read requests to marketplace endpoints. No purchase or bidding client. |

### 10. Observability

| ID | Requirement | Status | Evidence or limit |
|---|---|---|---|
| 10.1 | Execution identifier and timestamp. | PASS | Scan generates UUID and logs UTC start in _summary. |
| 10.2 | Selected auction events. | PASS | events contains selected URNs. |
| 10.3 | Listings discovered. | PASS | discovered counts returned rows, including invalid rows. |
| 10.4 | Duplicate listings removed. | PASS | duplicates verified by test_accounting. |
| 10.5 | Listings excluded by search criteria. | PASS | excluded_search counts local eligibility and term exclusions. |
| 10.6 | Listings excluded by acquisition budget. | PASS | excluded_budget records rejected quotes and hammer limits. |
| 10.7 | Unique card identities. | PARTIAL | unique_identities counts parsed tracker keys only when provider exists. |
| 10.8 | Successful and unsuccessful identity matches. | PARTIAL | matched and unmatched count tracker resolutions when enabled. Unsupported titles are unmatched. |
| 10.9 | Cache hits and misses. | PASS | cache_hits, cache_misses and cache_reuse are separate. test_accounting checks reuse. |
| 10.10 | Listings enriched. | PASS | details, evaluated and enriched distinguish detail attempts and usable tracker data. |
| 10.11 | Listings excluded by valuation. | PASS | excluded_valuation counts financial failures. Unsupported prices are uncertain. |
| 10.12 | Qualifying candidates. | PASS | qualified and uncertain are counted separately before report limits. |
| 10.13 | Crawlora credits consumed. | PARTIAL | crawlora_attempts and crawlora_estimated_credits are proxies for account charges. |
| 10.14 | Pokémon Price Tracker credits consumed. | PARTIAL | tracker_reported and tracker_estimated separate known and inferred billing. Lost responses retain reservations. |
| 10.15 | Remaining shared API budget. | PARTIAL | monthly_remaining and daily_remaining come from ledgers. No reservation can mean unknown. |
| 10.16 | Execution duration. | PASS | time.monotonic measures elapsed execution seconds. |
| 10.17 | Partial coverage or provider errors. | PASS | Partial reasons include truncation, unverified pricing, stale bids and provider failures. |

### 11. Regression testing and documentation

| ID | Requirement | Status | Evidence or limit |
|---|---|---|---|
| 11.1 | All existing tests pass. | PASS | 85 existing tests passed in full discovery. |
| 11.2 | All new tests pass. | PASS | 24 auction tests passed including six added during review. |
| 11.3 | Tests cover negative paths and boundary conditions. | PASS | Acceptance matrix, malformed rows, stale quotes, conflicting bids, expenses and concurrency are covered. |
| 11.4 | Applicable linting and static analysis pass. | PASS | ruff check . and mypy src passed. CLI sanitization and config validation have documented lint exceptions. |
| 11.5 | Existing Buy Now notifications remain functional. | PASS | Buy Now tests and offline preview passed. Live delivery was outside scope. |
| 11.6 | Existing configuration remains backward compatible. | PASS | All three YAML files validated. Existing Buy Now acquisition configuration unchanged. |
| 11.7 | README is updated. | PASS | README documents setup, costs, filters and offline commands. |
| 11.8 | Architecture documentation reflects the new job. | PASS | ARCHITECTURE documents auction job, shared locking and remaining risks. |
| 11.9 | Development status documentation is updated. | PASS | Weekly auction scanner status section records outstanding validation. |
| 11.10 | Deferred roadmap remains intact. | PASS | Architecture roadmap retains deferred work and adds live auction checks. |
| 11.11 | Local execution instructions are documented. | PASS | README covers offline preview and optional credit-consuming dry run. |
| 11.12 | Manual GitHub Actions instructions are documented. | PASS | GITHUB_SETUP documents inputs, branch controls, preview and real delivery. |
| 11.13 | API limitations and unverified assumptions are documented. | PASS | README explains unverified pricing, missing increments and vault caveats. |

