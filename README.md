# Marketplace Automation

A small, extensible Python 3.12 job runner for scheduled marketplace research.
The first job watches Fanatics Collect's Buy Now marketplace for English Pokémon
PSA 10s under $60 flagged as Great Deal. Alerts require vault metadata and
accept any seller. It emails new IDs and price drops of at
least 5% relative to the **last notified** price. It never purchases anything.

Each Buy Now card shows **New listing** for its first alert or **Price reduction**
with the previous alert price and current asking price. These prices exclude fees.
A first alert can be for a listing that was already on the marketplace.

**Start with [the GitHub setup guide](GITHUB_SETUP.md).** No personal account data or
credentials belong in this public repository.

For a one-time price change, open **Actions → Fanatics Pokemon Monitor →
Run workflow** and enter the maximum Buy Now listing price in USD without a
dollar sign. Both previews and live runs include listings at that price.
Scheduled runs keep the configured $59.99 maximum.

For development, start with [contributing](CONTRIBUTING.md) and the
[engineering audit](docs/DEVELOPMENT_STATUS.md). Coding agents must read
[AGENTS.md](AGENTS.md) before changes.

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

## Check comparable sales on eBay

In Buy Now and weekly auction emails, **View Recent eBay Sales** opens
[eBay Advanced Search](https://www.ebay.com/sch/ebayadvsearch) results for
the card with sold and completed filters. The link uses the
[public sold-search URL pattern](https://community.ebay.com/forum/selling-57920/topic/is-this-herbal-tea-manufacturing-in-other-countries-139489/).
eBay may require sign-in. Check dates manually for roughly the last 60 days,
then compare the same printing, language, grading service and grade before
using high sales as references. The link sets no date cutoff.

Searches use the character or card name, collector number and grade, for
example `Cynthia's Garchomp ex 215 PSA 10`. They omit the expansion,
rarity, language and set total to match more seller titles. Reports use
matched metadata when available and otherwise parse the listing title. Cards without useful search terms keep their Fanatics links
only. The plain-text version includes the same searches. Generating a link
makes no requests and has no effect on eligibility, valuations or rankings.

## Preview the email offline

From the checkout root, run the following command after the Python 3.12 setup above.
If your shell uses an older Python, the command automatically switches to the
project’s `.venv` when available.

```sh
python -m tools.preview_email
```

Open `.local-data/email-previews/index.html` or add `--open` to launch the gallery automatically.
Choose `single.html` for Dawn or `multiple.html`
for a digest. The same directory includes `positive`, `negative`,
`missing-market`, `unavailable-external` and `zero` examples. Each HTML file
has a matching plain-text file. These use fixture sales, illustrative tracker
data and placeholder listing paths. Generation uses no credentials, API
requests, SMTP or job state. Scheduled runs still skip empty alerts.

For a **live** dry run, use `--preview-report .local-data/live.html` for
the HTML version or a `.txt` file for text. GitHub Actions uses a private
JSON envelope containing both alternatives. Keep live reports private.

## Weekly auction scanner

The manual scanner is independent of scheduled Buy Now alerts. It reports
estimates and never places bids. Each run evaluates current lots again.
The auction price filter and capital limit live only in
[fanatics-weekly-auctions.yaml](configs/jobs/fanatics-weekly-auctions.yaml).

### Offline checks

From the project root with the Python 3.12 environment installed, run

```sh
python -m tools.preview_auction
python -m automation --config configs/jobs/fanatics-weekly-auctions.yaml --validate
python -m unittest discover -s tests -p 'test_auction.py'
```

Open `.local-data/email-previews/auction.html`. The companion text report and
HTML use synthetic prices and placeholder links. No credentials are needed.

### Live scans

Use the existing Crawlora and Pokémon Price Tracker credentials. Start with
a local copy of the auction YAML to change terms, budget or auction selection.

```sh
mkdir -p .local-data
cp configs/jobs/fanatics-weekly-auctions.yaml .local-data/auction.yaml
python -m automation --config .local-data/auction.yaml --dry-run \
  --preview-report .local-data/weekly.html
```

Live previews consume credits and update usage ledgers. They read cached
prices and skip snapshot, identity and alert writes. Use the same data
directory for both jobs, serialize local runs and avoid running locally
against an account in use by Actions. Local Crawlora ledgers cannot see
pending GitHub runs. To send a real report, configure email and omit both
`--dry-run` and `--preview-report`. Real reports include ranked opportunities, uncertain valuations and unverified search matches. Empty reports stay silent.
Explicit previews can show zero matches. The offline command also generates
`auction-success`, `auction-rejected`, `auction-missing`, `auction-limited` and `auction-zero` examples.
Live event scans show partial coverage until price semantics are verified.
A quote aged at least `bid_freshness_seconds` (300 by default) since retrieval
moves to review. This cannot detect provider-side lag. At the bid ceiling
with no confirmed next bid, the lot is also held for review. Set `notify: false` to suppress reports.

| Auction setting | Default | Meaning |
|---|---|---|
| `maximum_acquisition_cost` | 150.00 | Hard USD ceiling per card, including premium and expenses |
| `buyer_premium` | 0.20 | Fraction of hammer |
| `additional_costs` | 0.00 | All other acquisition expenses per card in USD. Include applicable taxes and fees conservatively |
| `minimum_markup` | 0.20 | Required profit divided by estimated all-in cost |
| `resale_fee_rate`, `resale_costs` | 0, 0 | Fraction of resale and fixed USD selling costs |
| `search_terms` | [IR, SIR, SAR, ALT ART, FULL ART] | Any matching title term. Accepts spelled-out aliases and other literal keywords |
| `auction_selection` | next_closing | Also accepts closing_soon (default 48 hours) or all_live |
| `benchmark` | ladder | Card Ladder. Alternatives are smart_price, median_7d, median or fanatics (90-day comparable median) |
| `max_crawlora_requests`, `max_details` | 0 manual / 125 local, 100 | Optional run cap including retries (0 disables it), and distinct fresh detail requests |
| `max_new_lookups` | 5 | Uncached tracker resolutions. Zero permits cache hits only. Shared credit limits still apply per attempt |
| `max_listings`, `max_results` | 2400, 100 | Search rows examined and maximum lots shown, ranked first |

Auction emails show up to 100 lots by default. Every evaluated lot uses
the full financial layout. Search-only matches show unverified prices.
Temporary feature-branch previews show five results. Images come from the
first listing photo or the primary search thumbnail. Secondary photos are
skipped because they may show the card back.
When a photo is unavailable, the report labels reference images as Catalog art.
Mega Evolution sets use [TCGdex](https://tcgdex.dev/) front artwork.
Other supported English sets use [Pokémon TCG set IDs](https://github.com/PokemonTCG/pokemon-tcg-data/blob/master/sets/en.json)
and the printed card number. External images load when the email is opened.
Missing or unsupported identities retain the numbered graphic.
The display limit does not increase provider request budgets.

When the detail status is unfamiliar, a live search match with an explicit
open flag, matching active auction and consistent affordable
quotes can receive reference prices. These lots remain outside ranking
and have no profit estimate. Their effective maximum is a theoretical ceiling.
If the configured benchmark is missing or unusable, a positive Card Ladder
valuation can supply that ceiling, subject to the same expenses, fees
and markup. This fallback alone never promotes a lot to the ranked list.
See `auction-ladder.html` for a sample. The report includes the
status code for troubleshooting. Closed or cancelled lots remain excluded.

Card Ladder is the primary auction benchmark. Both jobs contribute prices to
a private 24-hour cache for identifiable English PSA 10 cards, keyed by name,
set, full number and printing. A Buy Now detail retains its original observation
time even when the seven-day listing cache supplies it. Dry runs read this
cache without persisting new prices. Fresh auction details take precedence.
A missing price can use a cached reference, never a cached bid. Unchecked
lots with a cached reference stay outside ranking. The cache uses the existing
private tracker store and works without a tracker API key. Without private
storage in Actions it is limited to the current run.

The scanner sorts checked lots by estimated Card Ladder markup before spending
up to five new tracker lookups. In ladder mode, stale bids, missing valuations
and below-target lots only use cached tracker data. When the tracker is
unavailable, the scanner still evaluates Card Ladder prices. An absent
benchmark leaves the listing available for review. At five minutes, the live bid becomes stale. The report keeps the
valuation-based max bid, flags the lot for rechecking and removes it from
ranking and profit estimates.

Manual GitHub auction runs, including previews, skip the local daily detail
allowance. Competition card limits still apply. There is no weekly quota. Every attempt still counts toward
`CRAWLORA_MONTHLY_ATTEMPT_LIMIT` (default 1,800) and can reduce capacity
for scheduled scans. This ledger cannot read the account balance. Provider
limits and the separate Pokémon Price Tracker budget still apply.

Auction requests start at least 12.5 seconds apart, including retries.
This targets the [five requests per minute tier](https://crawlora.net/pricing).
A 511-row scan with 44 detail requests uses 51 attempts before competition or retries
and takes at least 10 minutes 25 seconds. At 125 attempts the pacing alone
takes about 26 minutes. Auction jobs have a 35-minute timeout. At 30 minutes from the
first workflow step, the scanner stops starting Crawlora and tracker requests.
It completes in-flight work, evaluates collected data, labels incomplete
reports as partial and preserves the normal email and usage-saving steps.
The remaining five minutes are a buffer, not a delivery guarantee.
Other consumers of the same key can still trigger throttling. Both live and preview emails fill remaining slots after ranked and uncertain
lots with unverified matches, even if every detail request fails. A missing
price is shown as unknown. Known over-budget lots are excluded. Search prices do not
establish all-in affordability. No extra requests are made for this list.

Discovery visits up to 24 pages per event and examines up to 2,400 rows
across selected events before requesting details. A full single-event scan
uses one discovery call, up to 24 searches and up to 100 details. Retries,
multiple events and shared allowances can reduce coverage. Set max_details
to zero for discovery only. Search matches are unique eligible lots that
pass title and preliminary budget filters. The lowest indicated next bids
(or search prices when unavailable) receive detail checks first. Unknown
prices sort last. Unverified search prices alone never disqualify a lot.
The final ranking uses verified detail checks and the selected valuation.

At the defaults a $125 hammer costs $150. With $5 extra expenses the
capital ceiling falls to $120.83. The displayed **Effective max bid** uses the resale
valuation and required markup, independent of the budget. At $240 resale with
20% markup and 20% premium it shows $166.66. The $125 budget ceiling still
limits eligibility for a $150 all-in budget. See `auction-palkia.html`. Alternative reference
ceilings are comparisons only. If a next bid is unavailable, current-bid
economics can overstate the remaining opportunity. Verify the actual next
increment, expenses and closing window on the lot.

### Price verification and coverage

[Crawlora Auctions](https://crawlora.net/docs/fanatics-collect/fanaticscollect-auctions)
provides event windows. [Search](https://crawlora.net/docs/fanatics-collect/fanaticscollect-search)
documents an inclusive price range. Its weekly premium treatment is
unspecified. The [Listing example](https://crawlora.net/docs/fanatics-collect/fanaticscollect-listing)
shows an $11 bid and $13.20 completed sale. This agrees with the
[Fanatics premium policy](https://support.fanaticscollect.com/frequently-asked-questions-r1I0QA7plg).
A paired authenticated live weekly sample was unavailable during development.

Leave `verified_search_price: unverified` until comparing same-lot live search
and detail responses against the marketplace. The scanner omits API
`max_price` in this mode. It uses the detail bid as hammer and requires the
search price to agree either directly or after one premium. It rejects
conflicts before tracker calls. With explicitly zero bids it uses the
starting price. The scanner recognizes explicit USD next-bid objects when
present. Field availability and actual bid increments remain unverified.

After verification, `hammer` sends the capital hammer ceiling to Search.
`premium_included` sends the cap less additional expenses. Both enforce
the selected interpretation and recheck affordability locally. The budget
covers configured expenses only. No taxes or shipping charges are inferred.
Weekly auctions have no seller certification or vault metadata requirement.
When present, vault transactions supply comparable sales. The Buy Now job
retains its separate vault filter.

## Project layout

```text
.github/workflows/
  run-job.yml                     # Shared job execution + state persistence
  fanatics-monitor.yml            # Scheduled trigger and manual preview
  auction-scanner.yml             # Weekly auction scan
  ci.yml                          # Engineering quality checks
configs/jobs/
  fanatics-pokemon-deals.yaml      # Initial strategy
  fanatics-weekly-auctions.yaml    # Auction strategy
  fanatics-charizard-example.yaml  # Disabled example
src/automation/
  __main__.py, runner.py, registry.py
  core/                           # Configuration, context, errors, composition
  clients/crawlora/               # Shared HTTP + budget
    fanatics/                     # Search query, DTOs, marketplace API
  jobs/auction/                   # Discovery, economics, ranking, reports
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
The Pokémon job reuses vault evidence and sales data for seven days. It
uses the current search price on every scan. Once evidence expires, previously
alerted listings drop out of vault tracking until a qualifying price drop
triggers verification. The default drop threshold is 5% from the last alert.

### Daily Crawlora allowance

Manual GitHub Actions runs of Buy Now and auctions, including previews,
skip the daily Crawlora allowance only. Competition card limits still apply. They still consume the shared monthly
budget and can reduce the remaining capacity for scheduled runs. The
optional Pokémon Price Tracker has its own credit budget.

For scheduled and other non-manual runs, each UTC day the monitor sets aside 10% of the monthly attempt limit,
subtracts attempts used before today from the remaining 90%, then divides
by the days left including today, rounding down. It protects 17 searches
per day for the scheduled job. With a 1,800 limit and a fresh 30-day month,
that leaves 37 detail attempts on day one. Quiet days increase the amount
available across the remaining days. A busy scan can use the entire daily
allowance. The limit tracks local attempts and cannot see provider usage
outside this ledger.

Only new listings and qualifying price drops can trigger fresh detail calls.
The job checks untried listings in search order before retrying failures.
Retries count individually. Once the allowance runs out, the digest still
includes all verified deals from completed calls and cache hits. Deferred
listings must still appear in a later search to qualify.

### Optional listing enrichment

Add this top-level block to a deal monitor YAML to enable
[FIXED listing details](https://crawlora.net/docs/fanatics-collect/fanaticscollect-listing).
The Pokémon job already enables enrichment. The example below shows other
alert filters. The legacy `enrichment.require_vault` applies only to alerts.

```yaml
enrichment:
  enabled: true
  cache_hours: 168
  max_requests_per_run: 100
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

HTML cards compare valuations against a shared zero-based scale per listing.
The 90-day hit rate is the share of returned Fanatics comps at or above the
target. Empty samples have no hit rate. One or fewer returned 30-day comps
in a nonempty 90-day sample triggers a liquidity note. Independent checks
never override the marketplace’s Great Deal designation or alert filters.
The header uses Eastern time, with daylight saving changes applied.

The plain-text alternative shows the highest returned comparable sale in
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

### Optional Pokémon Price Tracker

The Pokémon job enables `pokemon_price_tracker`. This
integration adds English PSA 10 market context to notification candidates
after Fanatics eligibility, vault checks and alert deduplication. A missing
match, cache error or provider outage leaves the Fanatics alert eligible.
Prices never change the monitor's filters or trigger a purchase.

**Check licensing first.** The [provider terms, section 6](https://www.pokemonpricetracker.com/terms)
allow private caching and personal, noncommercial use. Commercial decision
support requires Business or Enterprise. Keep reports and cached data private.
See the [API documentation](https://www.pokemonpricetracker.com/docs),
[full reference](https://www.pokemonpricetracker.com/llms-full.txt) and
[API reference](https://www.pokemonpricetracker.com/api-reference).

**Offline test** with `python -m unittest discover -s tests -p 'test_tracker.py' -v`.
To preview locally, add `POKEMON_PRICE_TRACKER_API_KEY` and `CRAWLORA_API_KEY`
to the ignored `.env`. Run from the checkout root. Make an ignored copy
of the job with only the tracker enabled for testing.

```sh
mkdir -p .local-data
cp configs/jobs/fanatics-pokemon-deals.yaml .local-data/preview.yaml
# Edit .local-data/preview.yaml to set pokemon_price_tracker.enabled to true.
python -m automation --config .local-data/preview.yaml --validate
python -m automation --config .local-data/preview.yaml --dry-run \
  --preview-report .local-data/preview.txt
```

Validation is offline. A dry run spends real credits, reads existing state,
and updates credit accounting only. If no new or repriced listings qualify,
there are no tracker requests. To test as a new monitor, supply an empty,
ignored `--data-dir .local-data/test-data` (this also separates Crawlora usage).
The production job config is unchanged. [GitHub setup](GITHUB_SETUP.md#private-market-data)
covers shared storage and feature previews.

Text searches use the set, name and collector number, for example
`Phantasmal Flames Mega Diancie Ex #41`. The monitor checks any supplied
rarity locally. Mega Promo First Partner Illustration series and Mega
Evolution Promo Box titles use the Mega Evolution Promo set. For Full Art
listings, the resolver also accepts the catalog rarity Ultra Rare for
expansions or Promo for that promo set. A conflicting set still blocks a
match, even if the name and number agree.

Without a rarity label it requires a verified set and name,
matching collector number and one normal or holofoil printing. Ungraded
market prices never substitute for missing PSA 10 sales.

Each lookup requests `includeEbay=true` and an initial limit of one.
The first verified search supplies both the TCGplayer ID and the graded
snapshot for two expected credits. Subsequent refreshes use the ID directly.
Only a truncated text search can trigger a second request, and only when
`search_result_limit` is increased to 2–5. That request costs another two
credits per requested result. No title parsing endpoint, raw history,
Cardmarket, population or individual sales are requested.

Historical counts span the provider's tracked PSA 10 sales across eBay and
Fanatics. The seven-day frequency estimate uses grade-specific daily volume
times seven, rounded to a whole sale. The smart estimate may include shipping
and Best Offer adjustments. Historical medians exclude shipping. The provider
update timestamp and local retrieval timestamp are independent. The default
24-hour TTL governs refresh and flags older provider updates as stale.
A failed refresh may return a clearly marked stale snapshot. Unknown provider
update times are shown explicitly.

Local private files live in `.local-data/ppt/`. To invalidate a mapping,
remove its entry from `identities.json` while jobs are idle. The next
eligible lookup repeats text resolution. To correct one, change its string
`id` and remove any corresponding stale snapshot before retesting. Avoid
editing `credits.json`. Local processes share the budget only when using
the same store. Configure the same private repository locally and in Actions
when using one account across machines.

### Add a new search without Python changes

Copy the disabled Charizard example, give it a **unique** ID, set enabled=true,
modify its filters, validate it, and create a small scheduled caller workflow
pointing to it. The generic `SearchQuery` supports the documented search fields,
including `q` for free text. The current **deal monitor job** deliberately only
accepts live FIXED listings; the weekly scanner handles auction lots separately. The current filter independently checks the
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

See [architecture notes](docs/ARCHITECTURE.md) for failure semantics, budgeting and
scalability tradeoffs.

## Validation

After [development setup](CONTRIBUTING.md#reproduce-ci), run
`bash tools/quality.sh`. Tests use simulated providers. A live dry run
consumes credits and is outside the engineering gate.

## Documentation

- [GitHub setup guide](GITHUB_SETUP.md)
- [Architecture and operational limits](docs/ARCHITECTURE.md)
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

## Competitive market intelligence

Buy Now alerts and weekly auction reports compare the proposed resale price
with active Fanatics Buy Now asks. An ask provides evidence of supply only.
The feature never places bids or changes alert eligibility. The two files
`configs/jobs/fanatics-{pokemon-deals,weekly-auctions}.yaml` enable it under
`competition`. Set `enabled: false` in either to restore its prior behavior.
Leave `filtering_enabled: false`. No migration is required.

| Setting | Buy Now | Weekly auction |
| --- | ---: | ---: |
| daily_cards, distinct searches per America/New_York calendar day | 5 | 20 |
| max_attempts per execution including retries | 10 | 40 |
| max_seconds for starting additional searches | 120 | 270 |
| max_pages per identity | 2 | 2 |

The 24-hour shared cache (`cache_hours`, zero disables it) can serve both jobs
without a slot. Expiry, refresh or failure can lead to another paid search for
the same identity. Reservations survive failure. A repeat identity on the same
day uses no extra card slot. A full first pass over 25 distinct cards costs
about 25 credits at one successful page each or 50 at two, in addition to
normal scans. These are examples, not daily ceilings. The
[Crawlora Search API](https://crawlora.net/docs/fanatics-collect/fanaticscollect-search)
charges one credit per successful page. Every attempted request counts
against local controls, including failed requests. Pacing, other workloads
and the shared monthly attempt limit can reduce coverage.

Default `display_limit` shows five competitors. Rank counts all cheaper asks
plus one. Three cheaper asks (`crowded_below`) take precedence over ties.
Strong requires at least a 10% advantage (`strong_advantage_pct`) and no
conflict with supported value. `overpriced_ratio` flags high asks at 1.25×
supported value. They stay in the distribution. `min_reference_sales` defaults
to three for sample-based valuations. No matches establish no demand signal.
Incomplete coverage cannot support a rank or bid.

Auction guidance aims to beat the cheapest ask by `undercut` ($1), capped
by independent value and the existing financial limits. Only set top-level
`bid_increment` when a fixed step is verified. Otherwise the amount is a
theoretical cent ceiling. Check the actual next bid, premium and fees.
See [setup and previews](GITHUB_SETUP.md#competition-verification).
