# Architecture

## Component boundaries

Both entry workflows call run-job.yml. The CLI in src/automation/__main__.py
loads environment settings and selects a mode. runner.run_job calls
core.config.read_config and registry.resolve_job, then builds the registered
factory with core.services.Services. ExitStack owns session lifetimes.
[Configuration precedence](ENGINEERING_STANDARDS.md#configuration-boundaries)
defines the dispatch contract.

| Boundary under src/automation | Responsibility |
| --- | --- |
| clients/crawlora and fanatics subpackage | Attempts, HTTP, query/response validation, pagination, lot details and ladder cache |
| market.py and clients/pokemon_price_tracker | Shared market contract, identity, normalized grade data, quota and private cache |
| jobs/fanatics | DealMonitorJob, eligibility, enrichment, analysis, sighting and alert state, text and HTML |
| jobs/auction | AuctionJob, discovery, bid checks, economics, ranking and report |
| notifications and storage | Message transport, JSON replacement and locking, conditional private writes |

See [current risks](DEVELOPMENT_STATUS.md) and [future work](ROADMAP.md).
## Decision summary

This is a modular monolith executed as a one-shot command, not a persistent
server. It separates orchestration, provider transport, provider-specific query
and response models, strategy code, storage, and delivery.

| Concern | Decision |
| --- | --- |
| Scheduler | GitHub Actions cron or manually dispatched workflow |
| Configuration | YAML, validated with Pydantic, unknown fields rejected |
| Job registry | Explicit factory registry, no dynamic plugins |
| Dependency injection | Lazy composition through Services; job constructor receives needed dependencies |
| HTTP | HTTPX, reusable session, fixed provider host, no redirect forwarding, bounded timeouts/retries |
| Budget | Shared per-UTC-month conservative attempted-call ledger |
| Monetary calculations | Decimal; upward cent rounding for targets |
| Deduplication | Per-job listing ID + last successfully notified price |
| Public data | Allowlisted projection, no raw upstream extras |
| Storage | Atomic JSON state; monthly event shards |
| Notification | Generic protocol, Gmail SMTP over validated TLS |
| Test tool | Standard-library unittest with HTTPX MockTransport and mock SMTP |
| Dependency controls | Pinned runtime/build dependency versions; SHA-pinned official Actions |
| CI | [Shared engineering gate](../CONTRIBUTING.md) |

## Buy Now contract and fixture assumptions

The documented request uses an x-api-key header and GET to
https://api.crawlora.net/api/v1/fanaticscollect/search with URL-encoded query
parameters. Free text is **q**, not query. The response envelope contains a
code, message, and data object. data.results contains listings. Current and
optional asking prices are nested amount/currency objects. A listing may have
missing optional properties. The English taxonomy is Pokémon (English);
the documented result category path is Trading Card Games > Pokémon (English).
See the Search and Categories API docs linked in README.

The fixture is authored from the schema, not a captured authenticated payload.
The first real preview is mandatory to confirm that the provider is returning
the assumed fields and types. Missing key metadata causes a listing to be
excluded; malformed DTOs/envelopes fail the run rather than fabricating data.

## Buy Now runtime flow

1. Scheduler invokes the reusable workflow. It checks out the latest default
   branch after entering a shared concurrency group.
2. CLI strictly validates a config, then constructs only the job's services.
3. Client reserves an attempt in the shared ledger before each network call.
4. FanaticsClient retrieves at most max_pages and deduplicates IDs across pages.
5. Job applies independent structured filters and a safe public URL policy.
6. Job compares each current price against last notified price, not last seen.
   Alert candidates can trigger fresh enrichment lookups.
   With search.require_vault, all matches require vault evidence before
   observation. The job shares these lookups with alert enrichment.
   Filters under enrichment affect alerts only.
   Fresh detail availability and price must agree with search when supplied.
   Individual failures defer that candidate. Rate limits and provider outages
   switch remaining candidates to cache-only processing. The daily detail
   limit applies outside manual GitHub dispatches. All searches and detail
   attempts, including retries, share the hard monthly limit. Completed cache entries survive these failures.
7. Price/sighting history and sampled active list are saved before email.
8. After SMTP accepts the digest, alert records are updated atomically.
9. Workflow commits only data/ even when execution fails; one rebase retry
   addresses unrelated concurrent human pushes. No force pushes.

Preview scans skip production delivery and job-state writes. Manual Actions
previews can export an encrypted report for a separate read-only job using the
default branch mail transport. Preview reports never advance alert history. Validation-only runs are offline and need neither API nor mail credentials.

## Optional external graded market data

The registry injects a `MarketProvider` through Services. Only notification
candidates reach this stage, after Fanatics checks. The transient Opportunity
holds a MarketResult. PublicListing, price history and Fanatics detail caches
never contain third-party prices. The private provider normalizes only
`ebay.salesByGrade.psa10` and grade-specific outlier flags. The jobs use separate report renderers and share the mail transport. GnuPG encrypts the preview job output with the
existing Crawlora secret before crossing runners, keeping the report out of
public step environment logs. The mail runner reads the secret to decrypt it.

The resolver searches by set, card name and collector number. It checks
recognized variants locally. For English PSA 10 titles without a rarity
delimiter, it compares the combined title text to the returned set and name
and requires a single normal or holofoil printing. It normalizes punctuation,
set prefixes, numbering and rarity aliases. The English request scope is
used when a card omits language. Conflicting metadata, multiple printings,
unresolved pagination and nonunique matches are rejected. Unknown formats
remain unenriched. IDs are learned from verified responses. A contradictory
ID refresh invalidates its mapping. Failed matches are memoized only for
the current job.

The private JSON store uses local file locks or the GitHub Contents API's
conditional blob SHA. A reservation must commit before each outbound
request, including the one permitted retry for connection failures.
Transactions never hold a lock during tracker network I/O. Reconciliation
uses the higher reported charge if metadata and headers disagree. Daily
exhaustion and retry delays persist across executions. A lost response or
a failed reconciliation leaves the reservation in place. Remote conflicts
fail closed. GitHub Actions concurrency still serializes workflow writers.
Private repository history contains market snapshots and should stay private.
The Contents API backend targets modest volumes. Shard the identity index
before it approaches the API's inline file size limit.

## Why these choices?

- An abstract storage contract and generic notifier remove infrastructure
  details from strategies without requiring a DI framework.
- One generic Crawlora HTTP client can support future marketplace client modules
  or separate jobs. Credentials are lazy, so unrelated jobs don't require them.
- The search model covers all documented query fields; fixed-price alerting
  intentionally restricts marketplace and status. The auction scanner owns its bid economics and report.
- The registry is explicit and intentionally small. A strategy change is a YAML
  change; a genuinely different workflow is a separate job type.
- SQLite is unnecessary for a handful of jobs and would add binary Git churn.
  Monthly history shards limit rewriting old data; the active state and
  sightings still grow over time and should be migrated when they become large.

## Files generated over time

- data/_shared/crawlora_usage.json: UTC month, total attempts, UTC day,
  opening total and daily detail attempts.
- data/{job-id}/listing_details.json (optional) stores public detail fields
  and fetch timestamps by listing ID. Enrichment prunes expired and future
  entries and recomputes metrics using current search prices and the job clock.
  Failed lookups store a timestamp and null detail for a 90-minute cooldown.
  Retry ordering retains these timestamps for up to seven days of active scans.
  The cache is independent of notification history and can be regenerated.
- data/{job-id}/state.json: versioned schema, latest search coverage, last
  sampled IDs, historical sighting map, last-notified prices/timestamps.
- data/{job-id}/price_history_YYYY_MM.json: first discoveries and changes
  in observed qualified listings for that month.

The price history is change-based, not a complete marketplace event stream.
An unchanged listing updates last_seen in state but does not generate an event.
Absence from the sample is not evidence of sale. The monitor only collects
matching listings, so it cannot observe a label becoming nonqualifying until a
broader search is implemented. Even a complete paginated search is not an atomic
snapshot because listings can change between pages. Once there are many
observations, Git history and state may become too large for efficient use.

## Known limitations and tradeoffs

- **Email delivery is at-least-once-ish, not exactly once.** SMTP and Git commits
  are not a distributed transaction. If a runner crashes after email acceptance
  but before the state push, or if acceptance is ambiguous, the next run may
  send a duplicate. If the SMTP server accepts a message it is considered sent;
  actual inbox delivery is not proven. A robust future solution would use a
  durable outbox and a delivery provider supporting idempotency keys.
- Atomic replacement protects each JSON file, not an entire history+state
  transaction. A process interruption may duplicate or omit a history event.
  Notification history is not advanced until SMTP acceptance.
- Shared Actions concurrency serializes repository writers with
  [queue: max](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)
  and up to 100 pending runs. Local reservations lock each shared ledger
  across processes on the same filesystem. Independent copies can diverge.
- The local monthly budget can drift from the account budget and is conservative.
  It counts attempts including nonbillable failures and does not know provider
  renewal dates or calls made outside the repository. Losing a state push or
  forcefully resetting data can also lose reservations.
- A one-page default limits each execution to the newest 100 results, so older
  repriced listings may be missed. Inspect the reported total; a future
  reconciliation mode could retrieve additional pages on a slower schedule.
- Search disappearance cannot confirm a sale. Optional enrichment uses
  guide prices and recent comparable sales as estimates. Great Deal is the provider flag, not guaranteed profit.
  Markup computation is illustrative, no purchase or withdrawal automation.
- A distinct job ID has separate notification history; overlapping jobs can
  duplicate alerts. Centralized cross-strategy dedup could be introduced later
  if required.
- The current fixed-price filter requires current price in USD, an HTTPS
  /buy-now/ URL on the documented domain, and consistency if asking price is
  present. Unexpected otherwise-valid upstream variations may be excluded.
  These are intentional fail-closed choices pending live validation.
- Actions are pinned to commit SHAs; Dependabot configuration proposes
  monthly Actions updates. Review and test dependency changes. Runtime pins
  are version locks, not hashes; if stronger supply-chain controls become
  necessary, generate a hash-locked dependency set in a trusted online environment.

## Weekly auction scanner flow

Implemented as `fanatics.auction_scanner` in the shared registry. This job
has no scheduler, bid submission, Buy Now history writes or alert suppression.
The manual workflow calls the same serialized runner and private tracker
store as Buy Now. Usage persists across previews. Every Crawlora attempt,
including retries, checks the per-run and shared limits. The tracker checks
its fresh cache before consuming a new lookup slot. Live data validation
and inbox rendering of real auction results remain outstanding.

1. Select UTC live weekly events. A past scheduled end requires an active
   extension window. Event deadlines are never promises about individual lots.
2. Page by URN in lot order, up to 100 rows per page and 24 pages per event.
   Local title matching avoids relying on undocumented OR syntax. Filter
   marketplace, UUID, English taxonomy, PSA 10 and listing status. Deduplicate
   before detail calls. Manual auction dispatches bypass daily detail allocation
   while recording every attempt against the shared monthly ledger. Push
   previews retain daily allocation. No seller or Great Deal restriction applies.
3. Require a current same-event detail and corroborate USD bid fields.
   Vault data is optional and supplies comparable sales when available.
   The private ladder_english_psa10 document stores only hashed card keys,
   amounts and observation times. Both jobs contribute original observations.
   Prices expire after 24 hours and never replace active lot checks.
   Collect details first, then allocate tracker refreshes by Card Ladder markup.
   Search-only matches may display cached references without bid guidance.
   Apply the all-in cap to the current or opening price and any higher known
   next minimum before calling the tracker. Unverified or incomplete scans
   surface coverage warnings. See README for live verification limitations.
4. Round estimated invoices and target proceeds up to cents. Round net resale
   proceeds and affordable all-in cost down. Subtract fixed acquisition costs
   before dividing by one plus premium and flooring hammer ceilings to cents.
   The email shows the markup-based ceiling separately from the budget ceiling.
   Eligibility still enforces both limits.
   A missing primary, stale primary or flagged smart-price outlier cannot
   enter the ranking. Compare references independently and flag a spread of
   20% or more relative to the lowest positive reference.
5. Sort by descending potential markup, daily PSA sales over seven days,
   confidence and freshness, then ascending lot UUID. Render ranked lots
   before uncertain lots through the existing multipart transport.

## Competitive supply

The registry supplies both jobs with a CompetitionService backed by their
existing paced Crawlora client and the private DocumentStore. Buy Now
prioritizes supported discounts then price and ID after alert selection.
Auctions use finalized ranked then uncertain candidates within report limits
and recheck event and bid freshness after I/O. Neither path changes acquisition
selection based on supply.

`competition/search.py` queries LIVE FIXED listings by name and number across
sellers without acquisition price ceilings. Lowest-price pages are validated
against the parsed identity, year, set, edition, language, grader and grade.
Ambiguous coverage, invalid prices and truncated pages cannot establish zero.
`service.py` checks run memory and scoped private observations before reserving
a daily identity. It bounds page attempts within the existing request budget.
`model.py` removes the subject ID and recomputes comparisons per target.
`notifications/competition.py` renders both formats. Only auction economics
converts an independently supported resale ceiling into a maximum hammer.
See [ADR 0002](decisions/0002-competition.md).
