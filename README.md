# Marketplace Automation

A small, extensible Python 3.12 job runner for scheduled marketplace research.
The first job watches Fanatics Collect's Buy Now marketplace for English Pokémon
PSA 10s under $60 flagged as Great Deal. Alerts require vault metadata and
accept any seller. It emails new IDs and price drops of at
least 5% relative to the **last notified** price. It never purchases anything.

**Start with [the GitHub setup guide](GITHUB_SETUP.md).** No personal account data or
credentials belong in this public repository.

## Quick start

At the repository root (Python 3.12):

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock
python -m pip install --no-deps --no-build-isolation -e .
python -m unittest discover -s tests -v
python -m automation --config configs/jobs/fanatics-pokemon-deals.yaml --validate
```

On Windows PowerShell, use `.venv\Scripts\Activate.ps1` instead of `source`.
Copy `.env.example` to `.env` for optional local live testing. Do not commit it.
`--validate` is offline. `--dry-run` makes live API calls and increments the
local budget but sends no email and writes no job state. Omit the flag to enable
normal job behavior. Manual GitHub Actions previews default to emailing a
separate [PREVIEW] report, including when no new alerts qualify. Uncheck
**Email preview results** to skip it. Never run two processes against the same data directory.

## Project layout

```text
.github/workflows/
  run-job.yml                     # Shared job execution + state persistence
  fanatics-monitor.yml            # Scheduled trigger and manual preview
  ci.yml                          # Offline tests; no production secrets
configs/jobs/
  fanatics-pokemon-deals.yaml      # Initial strategy
  fanatics-charizard-example.yaml  # Disabled example
src/automation/
  __main__.py, runner.py, registry.py
  core/                           # Configuration, context, errors, composition
  clients/crawlora/               # Shared HTTP + budget
    fanatics/                     # Search query, DTOs, marketplace API
  jobs/fanatics/                  # Business logic, filtering, alert formatting, state
  notifications/                  # Generic protocol + SMTP implementation
  storage/                        # Generic protocol + atomic JSON implementation
tests/                            # Offline unit and integration tests + fixture
data/                             # Public-only persisted state; generated at runtime
pyproject.toml
requirements.lock
.env.example
.gitignore
```

## Architecture and extension

- The CLI validates a YAML config, resolves its registered job type, then builds
  only the job's required services. Disabled jobs and offline validation do not
  require credentials.
- The common Crawlora HTTP client owns authentication, envelopes, timeouts,
  bounded transient retries, and a shared attempt budget. The Fanatics client
  owns API DTOs and bounded pagination. New provider clients can reuse transport.
- Job business logic uses dependency injection (structurally typed protocols).
  Notifications and state storage can be replaced without business-logic changes.
- Use Decimal for prices and markup. The formatter rounds minimum target prices
  upward to cents and labels them as hypothetical, not guaranteed.
- An allowlisted projection of returned fields is persisted. Upstream extras,
  credentials, seller data, and URL query strings are excluded.

### Vault-only search

The Pokémon job sets `search.require_vault: true`. Crawlora Search has no
documented vault filter. After the initial search, the monitor verifies
vault metadata via cached or fresh FIXED details before recording a match,
price event or alert. Missing, empty or unavailable metadata excludes a card.
Existing historical records remain intact. Verification runs even if email
or enrichment is disabled and shares the enrichment cache and lookup cap.
With a 24-hour cache, vault evidence can be up to 24 hours old.

### Optional listing enrichment

Add this top-level block to a deal monitor YAML to enable
[FIXED listing details](https://crawlora.net/docs/fanatics-collect/fanaticscollect-listing).
The Pokémon job already enables enrichment. The example below shows other
alert filters. The legacy `enrichment.require_vault` applies only to alerts.

```yaml
enrichment:
  enabled: true
  cache_hours: 24
  max_requests_per_run: 3
  lookback_days: 90
  require_card_ladder: false
  require_vault: false
  min_discount: 0.15  # example threshold, omitted by default
  min_sales: 2        # example threshold, defaults to 0
```

Without vault-only search, only new or sufficiently repriced matches with
notifications enabled qualify for lookup. Each successful lookup costs one credit. The cap counts distinct
lookups per run, with retries counted separately by the shared attempt budget.
Set the cap to zero for cache-only operation. A dry run can spend credits and
read the cache but never saves it. Listings beyond the cap remain eligible
on later scans. A fresh detail response that indicates closure, an unexpected
status, or a different asking price or currency defers the alert. Cached
valuations use the current search price and availability.

Individual lookup failures and conflicting details get a 90-minute cooldown.
Untried listings take priority over retries. A rate limit on a detail call
stops new lookups for the run. Cached matches can still produce alerts.

Discount is (reference value − estimated all-in cost) / reference value.
The first positive USD value wins in this order, Card Ladder estimate,
vault safe market value, then median comparable sale. Require Card Ladder
to exclude fallback valuations. Require vault to demand vault metadata.
The example requires at least a 15% discount and two comparable sales.
Missing valuation fails any configured discount threshold.

Preview and production emails show the highest returned comparable sale in
the last 7, 30 and 90 days and its UTC date (latest date for ties). Each row
counts how many returned sales reached or exceeded the target resale price,
calculated from the rounded all-in cost and configured markup. These rolling
windows use the same cached transactions and remain fixed when
`lookback_days` changes. They do not affect alert eligibility.

The digest reports the count, median and latest date of positive USD vault
comparables in the rolling window, including its endpoints. Dates without
a timezone are treated as UTC. These observations may be incomplete.
The listing’s own sales are kept separate. Neither the estimate nor the
observed sales guarantee a resale price or time to sell.

### Add a new search without Python changes

Copy the disabled Charizard example, give it a **unique** ID, set enabled=true,
modify its filters, validate it, and create a small scheduled caller workflow
pointing to it. The generic `SearchQuery` supports the documented search fields,
including `q` for free text. The current **deal monitor job** deliberately only
accepts live FIXED listings; the lower-level client also supports auction and
sold searches for future jobs. The current filter independently checks the
structured fields, but trusts Crawlora for free-text matching.

### Add a new job type

1. Create a Pydantic config derived from `JobConfig`, with a unique type literal.
2. Implement `execute(context: JobContext) -> None` and inject the services it needs
   in the constructor (not in the business logic).
3. Add a builder and register it in `registry.py` using `JobDefinition`.
4. Create a YAML config and small caller workflow. If the job has different
   credentials, declare them in the reusable workflow and inject them through the
   composition root; do not pass credentials into YAML.
5. Add tests using mocks or fixtures. CI should never call a billable endpoint.

See [architecture notes](ARCHITECTURE.md) for failure semantics, budgeting and
scalability tradeoffs.

## Validation

```sh
python -m compileall -q src tests
python -m unittest discover -s tests -v
python -m automation --config configs/jobs/fanatics-pokemon-deals.yaml --validate
python -m automation --config configs/jobs/fanatics-charizard-example.yaml --validate
```

Optional development tools are declared in pyproject.toml:

```sh
python -m pip install -e ".[dev]"
ruff check .
ruff format .
mypy src/
```

The delivered build uses Python's standard unittest instead of requiring pytest;
the production HTTP transport uses HTTPX. Runtime dependencies are pinned to
the tested environment in requirements.lock. A clean online dependency install,
external static tools and GitHub-hosted execution still need verification.

## Documentation

- [GitHub setup guide](GITHUB_SETUP.md)
- [Architecture, operational limits and senior review](ARCHITECTURE.md)
- [Crawlora Fanatics Search API](https://crawlora.net/docs/fanatics-collect/fanaticscollect-search)
- [Crawlora categories](https://crawlora.net/docs/fanatics-collect/fanaticscollect-categories)

## Direct API diagnostic (optional; consumes one credit on success)

After exporting CRAWLORA_API_KEY securely in your local shell, run:

```sh
curl -G "https://api.crawlora.net/api/v1/fanaticscollect/search" \
  -H "x-api-key: $CRAWLORA_API_KEY" \
  --data-urlencode "marketplace=FIXED" \
  --data-urlencode "category_parent=Trading Card Games" \
  --data-urlencode "sub_category=Pokémon (English)" \
  --data-urlencode "grading_service=PSA" \
  --data-urlencode "min_grade=10" \
  --data-urlencode "max_grade=10" \
  --data-urlencode "max_price=59.99" \
  --data-urlencode "great_price=true" \
  --data-urlencode "status=LIVE" \
  --data-urlencode "sort=recently_added" \
  --data-urlencode "per_page=100"
```

Do not save the raw output into the public repository. Direct diagnostic API
requests are not tracked by the shared GitHub attempt ledger.
