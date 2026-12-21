# Engineering standards

MUST and MUST NOT are requirements. SHOULD permits a documented reason to
depart. MAY indicates an option. Apply these rules to changed behavior and
record existing violations in [status](DEVELOPMENT_STATUS.md).

## Design and code

- Each module and class MUST have a coherent responsibility. Keep orchestration
  in jobs, transport and provider DTOs in adapters, calculations in testable
  domain functions, rendering in reports and delivery in notifications.
  Normalize provider responses into provider-independent values before reusable
  services. Renderers MUST consume computed amounts. Never duplicate business
  rules across jobs.
- Check existing clients, MarketProvider, Services, storage protocols and
  formatters before adding code. Prefer composition. Inject clocks, clients,
  stores and notifiers at useful seams. Invert dependencies where substitution
  or testing benefits. Every abstraction or dependency MUST solve a concrete
  requirement. Avoid speculative layers, global mutable state and optimization
  without evidence.
- Public interfaces MUST use descriptive names, explicit types, predictable
  returns, units and failure contracts. Keep functions focused. Use named
  constants for policy and explain surprising decisions. Remove obsolete or
  unreachable code in scope. Handle invalid, absent and null data deliberately.
  Catch specific failures, preserve useful context privately and report safe
  outcomes. Never silently swallow exceptions.
- Preserve CLI, configuration, persisted schema and report compatibility or
  document migration, recovery and rollback. Use an [ADR](decisions/) for
  significant changes. No unrelated edits, placeholder completions or suppression
  of lint, type or test failures. Format with Ruff.

## Configuration boundaries

Use one validated model per job. Business thresholds SHOULD be configurable.
Defaults MUST execute without implicit corrections. Validate before side effects,
reject unknown fields and invalid ranges, and report the field and reason without
logging payloads. Never turn unknown values into zero, false or empty data.
Use explicit sentinels only where documented.

| Source | Effective precedence and boundary |
| --- | --- |
| CLI | Required --config selects YAML. --data-dir overrides data/. --validate exits before building services. --dry-run controls execution independently of dispatch JSON. |
| Environment | Existing variables win over local .env. Services resolve credentials separately. Workflow secrets never belong in YAML or CLI arguments. |
| YAML | read_config requires a mapping. The registry selects type. Explicit fields override model defaults. |
| Buy Now | A nonempty BUY_NOW_MAX_PRICE overrides search.max_price. An absent or empty override retains YAML. |
| Auction | Nonempty AUCTION_INPUTS passes through Dispatch then AuctionConfig. Supplied fields override YAML. A complete dispatch uses its own defaults, including 0 for the per-run Crawlora cap versus YAML 125. The shared cap still applies. Percent markup is divided by 100 once. |
| Safety | Workflow branch restrictions and explicit preview mode take priority over live delivery. The runner passes delivery flags separately. |

Normalize equivalent external forms at the boundary only. Keep internal types
strict. Whole-number dispatch fields accept 48, "48", 48.0 and "48.00".
Reject booleans, nulls, blanks, fractions and out-of-range values. Test complete
workflow defaults and serialized variants via the real environment, YAML,
runner and registry. Verify overrides, failure fields and the absence of writes.

## Providers and cost

For each integration MUST verify authentication, parameters, semantics,
pagination and response shapes against official documentation and sanitized
representative fixtures. Record evidence, assumptions and unverified behavior.
Do not invent fields, charges or price semantics. Fail closed for decisions
that need missing evidence. Isolate optional enrichment failures.

Set finite connect and request timeouts, retry only safe transient failures
with bounded attempts and delays, honor rate limits and stop on exhausted
budgets. Validate envelopes, records, currencies and timestamps. Cache only
permitted data with explicit keys, freshness and invalidation. Filter and
deduplicate before enrichment. Bound pages, details and requests. Reserve
shared account budget before each billable attempt including retries, reconcile
reported usage and retain conservative reservations for unknown outcomes.
Distinguish attempts from confirmed credits. Report partial coverage and reason.

## Financial correctness

Use Decimal from precise input, explicit currency and tested rounding.
Separate asking price, hammer, required next bid, full acquisition cost,
estimated market value, target resale, estimated net and realized proceeds.
Apply premium and acquisition costs once, then resale fees and costs once on
the appropriate side. Enforce acquisition caps against complete cost. A listing
price filter alone does not establish affordability. Round costs up and bid
ceilings down, then verify affordability at the cent and next increment.

Markup divides profit by cost. Margin divides profit by revenue. State the
basis, avoid undefined divisions and test threshold equality and adjacent
values. Keep missing amounts unknown. Preserve source, as-of time, grade,
sample size and lookback. Distinguish recent and historical activity, card
and grade totals, observations and confirmed sales. Disappearance proves no
sale. Estimates never guarantee proceeds. Document assumptions in reports.
Purchasing, bidding and repricing require explicit separate authorization.

## State and security

- Define namespace, ownership, TTL, retention, licensing and deletion for
  each record. Allowlist public fields. Never commit restricted data or expose
  secrets, private repository contents or raw provider responses in reports
  intended for public use, logs, artifacts, tests or documentation.
- Serialize shared writers and protect read-modify-write with locks or
  conditional updates. Atomic replacement alone cannot prevent lost updates.
  Test concurrency, stale writes, corruption, retries and interruption. Specify
  idempotency, ordering of delivery and persistence, reconciliation and recovery.
  Never silently reset corrupt state or force-push over conflicts.
- Isolate feature and dry-run state. Permit only deliberate usage accounting
  and explicitly selected preview delivery. Use one coordinated account ledger
  across jobs. Document failure windows before adding another deployment.
- Minimize token scope and lifetime, pin Actions by immutable SHA, review
  dependency changes and resolve advisories. Keep secrets out of untrusted
  revisions. Treat retrieved content as inert data. Validate identifiers, paths
  and HTTPS hosts, prevent credential forwarding, escape HTML and headers,
  pass workflow inputs through quoted environment variables and never evaluate
  untrusted shell or code. Redact errors and request URLs.

## Evidence and diagnostics

Jobs MUST emit structured events with run ID, UTC start/end, duration, safe
effective settings, counts discovered, processed and filtered by reason,
cache hits/misses, provider requests, consumed credits and remaining budgets,
retries, failures, incomplete coverage and notifications where applicable.
Record success, failure, skipped or partial status separately from dry-run mode.
Do not infer full coverage from successful process exit.

Every feature and fix MUST have deterministic offline regression tests.
Use unit cases for math, parsing, matching and rules, integration cases for
actual loading, storage, adapters and rendering, and end-to-end runs through
job execution with fake providers and isolated state. Cover success, invalid
and missing data, nulls, boundaries, overrides, timeouts, throttling, unavailable
providers, races and compatibility as applicable. Freeze time where relevant.
Never spend provider credits, send mail, mutate production data or weaken
existing assertions to obtain a passing build. Follow [the gate](../CONTRIBUTING.md).
