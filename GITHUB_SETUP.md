# GitHub setup guide — Marketplace Automation

## What you are deploying

The Buy Now job runs hourly from 7:30 AM through 11:30 PM Eastern in GitHub
Actions. The weekly auction scanner is manual only. Buy Now searches Fanatics Collect through
Crawlora for available English Pokémon PSA 10 Buy Now cards under $60 that are
marked Great Deal. It sends one email per successful execution with new matches
or qualifying price decreases (at least 5%). It stores public listing data
in Git; no external database or home server is required.

The scheduled job is **off until you explicitly enable it** with
`MONITOR_ENABLED=true`. Manual preview is available first. The first real run
may email every match on the first returned page (up to 100). No automatic
purchases are performed.

## 1. Extract the project and prepare tools

Download and extract the ZIP. Enter the `marketplace-automation` folder. The
directory must contain `pyproject.toml`, `src/`, `configs/`, and the hidden
`.github/` directory.

You need Git and a GitHub account. Python 3.12 is only necessary on your computer
if you want to test locally. Verify:

```sh
git --version
python --version
```

On Windows where `python` is not available, use `py -3.12` locally instead.
The GitHub runner automatically provisions Python 3.12.

## 2. Create a public GitHub repository

1. Go to https://github.com/new and sign in.
2. Name the repository `marketplace-automation`.
3. Choose **Public** to use free standard GitHub-hosted runners, subject to
   GitHub's usage terms and limits. Do not publish confidential data.
4. Do not initialize a README, license or gitignore; the project already contains
   the README and gitignore. Add a license separately if you want one.
5. Click **Create repository**.

From a terminal in the extracted project directory:

```sh
git init -b main
git add .
git status
git diff --cached --stat
git commit -m "Initial marketplace automation"
git remote add origin https://github.com/YOUR_USERNAME/marketplace-automation.git
git push -u origin main
```

Replace YOUR_USERNAME with your actual GitHub username. Authenticate using your
normal GitHub CLI/browser/Git Credential Manager flow; don't put credentials in
the remote URL. If Git asks for author identity, set your preferred
`git config user.name` and `git config user.email` (a GitHub noreply address
can preserve privacy).

Before pushing, verify `git status` does not show a real `.env`, private data,
or credentials. After pushing, check GitHub's Code tab to verify that
`.github/workflows/` and `configs/jobs/` are present. The CI workflow can run
automatically without secrets.

## 3. Obtain your Crawlora API key

1. Open https://crawlora.net/ and create/sign in to your account.
2. Select the Free tier (2,000 monthly credits under the current documentation).
3. Open the Crawlora console/API key management page and create or copy an API key.
4. Save it temporarily in your password manager, not in GitHub source code.

The application calls
`GET https://api.crawlora.net/api/v1/fanaticscollect/search` with the
`x-api-key` header. Search parameters and the response envelope follow the
[official documentation](https://crawlora.net/docs/fanatics-collect/fanaticscollect-search).
No separate API URL secret is required.

The first deployment is a contract test: the documented response has been
modeled and tested with a synthetic fixture, but a live authenticated response
has not been obtained yet. Confirm the actual result counts and validation logs.

## 4. Set up the sending email account

The supplied delivery implementation supports Gmail SMTP. A separate Gmail
account dedicated to automation is preferable to exposing access to your normal
personal mailbox. You can skip this for previews with email unchecked.

1. Enable 2-Step Verification for the sending Google account.
2. Go to https://myaccount.google.com/apppasswords.
3. Create an app password, with a descriptive name such as Marketplace Automation.
4. Copy the generated 16-character app password without display spaces.

Google explains app password availability at
https://support.google.com/accounts/answer/185833. Some Google Workspace,
Advanced Protection, or security-key-only configurations do not permit app
passwords. If unavailable, use a dedicated supported Gmail account or implement
another Notifier (such as a supported email API). Never enter your normal
Google password into the project.

## 5. Add GitHub Actions secrets

On the repository page:

**Settings → Secrets and variables → Actions → Secrets → New repository secret**

Create these four repository secrets, one at a time. Values shown here are
instructions, not literal values to paste.

| Secret name | Value |
| --- | --- |
| CRAWLORA_API_KEY | The real Crawlora key from your console |
| EMAIL_ADDRESS | Sending Gmail address |
| EMAIL_APP_PASSWORD | Google-generated app password, not regular password |
| EMAIL_RECIPIENT | Address that should receive your deal alerts |

The two email addresses can be identical. Secrets are injected as temporary
environment variables into the workflow execution step. Secret names are public
in workflow code; values are not intentionally published. Anyone who can edit
and run trusted workflows can potentially exfiltrate them, so restrict write
access. Avoid untrusted pull-request execution contexts, do not print secrets,
and inspect workflow edits and dependency updates carefully. No personal access
token is necessary; GitHub supplies a repository-scoped GITHUB_TOKEN for writes.

GitHub documentation:
https://docs.github.com/en/actions/security-guides/using-secrets-in-github-actions

## 6. Configure Actions and repository variables

1. In **Settings → Actions → General**, confirm Actions are enabled and that
   GitHub's checkout and setup-python actions and your local reusable workflow
   are allowed. Leave the default GITHUB_TOKEN permissions read-only if possible.
   The scheduled workflow explicitly requests contents: write for its state push;
   CI explicitly requests read-only access.
2. Verify the default branch is `main` (or your chosen default branch). Only
   the default branch may send production alerts and persist listing state. Manual branch
   previews can update the shared attempt ledger. If an
   organization policy or branch protection prevents the bot from writing data,
   adjust the appropriate rules to permit the intended state writes or migrate
   state to a separate writable branch/storage provider. Do not force-push or
   broadly weaken protections.
3. Navigate to **Settings → Secrets and variables → Actions → Variables**.
4. Optionally create `CRAWLORA_MONTHLY_ATTEMPT_LIMIT` with value `1800`.
   That is also the default if the variable is unset. It is not a secret.
5. **Do not create MONITOR_ENABLED=true yet.** A missing or false variable
   causes scheduled runs to skip the actual job.

GitHub's workflow settings:
https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository

## 7. Run CI and review the code before using credentials

Open the **Actions** tab and select **Continuous Integration**. Its first push
run should pass [Engineering quality](CONTRIBUTING.md#reproduce-ci).
Review the [state writer requirements](CONTRIBUTING.md#required-checks-for-maintainers)
before requiring this check. It does not use your
production secrets.

If CI fails, open the failed step and resolve it before continuing. If the
failure is an unavailable pinned package, see Troubleshooting. Do not
automatically replace pins with unbounded versions.

## Private market data

Pokémon Price Tracker is optional and enabled in both active job configurations.
Leave these settings unset when using only Fanatics. Read the
[usage and licensing notes](README.md#optional-pokémon-price-tracker) first.

1. Create a dedicated **private** GitHub repository initialized with a README.
   Keep it private. Its default branch must allow direct writes to `ppt/`.
2. Create a fine-grained token restricted to that repository with
   **Contents → Read and write**. The monitor repository token cannot write
   a different repository. Limit access to trusted workflow authors.
3. In the monitor repository under **Settings → Secrets and variables →
   Actions**, add secrets `POKEMON_PRICE_TRACKER_API_KEY` and `PPT_STATE_TOKEN`.
   Set the repository **variable** `PPT_STATE_REPOSITORY` to `owner/repo`.
   Missing credentials or inaccessible private storage disable enrichment
   without preventing Fanatics alerts. The application never falls back to
   the public checkout for tracker storage.
4. On a trusted feature branch confirm `pokemon_price_tracker.enabled: true` in
   the Pokémon YAML. Push the workflows and code with the branch. Select it
   in **Actions → Fanatics Pokemon Monitor → Run workflow**, leaving both
   preview options checked. The workflow must already exist on the default
   branch. Confirm the run logs show credit and match events, and inspect
   the private preview email. No production enablement is needed.
5. A branch preview reads snapshots and updates the shared daily credit
   ledger. It does not update identity mappings, market snapshots or listing
   history. Branch code receives the API keys and private storage token, so
   only run reviewed revisions. The storage token has write capability even
   though the preview code restricts writes to the ledger. A separate runner
   decrypts the preview report and sends it using the default branch email
   transport. Never upload the decrypted report as a public artifact.
6. With the integration enabled, scheduled runs persist verified identities
   and normalized snapshots in the private repo. The first successful
   production lookup populates the cache. Set enabled to false before merging
   if you want testing only.

The daily budget defaults to 90 credits at midnight UTC. Account-level
remaining headers can reduce available capacity. Unreported charges and
timeouts retain the full reservation. Each connection retry reserves again.
Conflicts, unavailable storage or a denied reservation skip paid calls.
Use a single shared store for concurrent jobs. Separate stores, other clients,
or unexpectedly higher provider charges can affect account usage.

## 8. Manually preview the monitor

1. Open **Actions → Fanatics Pokemon Monitor**.
2. Select **Run workflow**, choose the branch to test, and keep `dry_run` checked.
   On a feature branch, the workflow always forces a preview. Use a trusted
   branch containing these workflow changes because the preview uses the live
   Crawlora key. Tags are excluded. Manual runs do not require MONITOR_ENABLED.
3. Leave **Email preview results** checked for a report at EMAIL_RECIPIENT,
   including scans with zero new alerts. Uncheck it for a silent preview.
   Click the green **Run workflow** button.
4. Open **Preview selected branch (forced dry run)**. When email is enabled,
   check **Send preview to configured recipient** for delivery status.
5. Look for output like:

```text
INFO [fanatics-pokemon-deals] Starting job (preview=True)
INFO [fanatics-pokemon-deals] Returned=12 matched=3 opportunities=3 pages=1 reported_total=12 complete=True
INFO [fanatics-pokemon-deals] Preview only: no job state changes
```

Numbers above are illustrative. Preview performs a real Crawlora search and up to
100 uncached detail lookups. Manual runs and previews bypass the local daily
Crawlora allowance and share the monthly attempt limit with scheduled jobs. Each request reserves an attempt and may
consume a credit. The shared budget file
`data/_shared/crawlora_usage.json` should be committed by the persistence step.
A manual preview runs the selected commit with read-only repository access,
without mail secrets, against a disposable snapshot of default-branch data.
A read-only job sends the HTML report with a plain-text alternative and a
[PREVIEW] subject. If the default branch still has the older text-only
mailer, the workflow builds the multipart message using Python's standard
library on the isolated mail runner. Check for `Preview delivered as
multipart/alternative` in the send step. This does not advance notification history.
The job and its notifications must be enabled for a report to be produced.
A separate runner checks out the default branch and records only the validated
attempt count, even if the preview fails. It cannot push branch code or listing
history through that step. Review the accounting job if a push fails.

If returned count is greater than matched count, defensive filters excluded
some data. If an authenticated API response fails validation, inspect it locally
using the Crawlora Playground, remove all sensitive fields, and compare to the
documented schema. Do not post credentials or raw private payloads in issues.

If `complete=False` or reported total exceeds 100, the first-page query is
partial. That is expected for larger searches; no sale is inferred.

## 9. Run a real test and verify persistence

Select the default branch and run with `dry_run` **unchecked**. This is a real email
run, with no purchasing action. If there are matching unseen listings, you
should get an email with titles, direct listing links, prices, target resale
and hypothetical target profit. The first real run can include up to 100 matches.

Open the repository's Code tab and look under:

```text
data/
  _shared/crawlora_usage.json
  fanatics-pokemon-deals/
    state.json
    price_history_YYYY_MM.json
```

The state file records public sightings, the latest sampled listing IDs,
search coverage, and the last notified price/time. Monthly price-history shards
are created only when observations change. If there are no matches, no alert
is sent. The scan state still updates.

Now manually run a second real test. Any unchanged listing IDs already
successfully alerted should be suppressed. New IDs or prices at least 5%
below their last alert price will generate an email. Because this is live,
new notifications between tests are possible. The automated integration test
also demonstrates deterministic deduplication with fixed fixtures.

GitHub state pushes use the built-in GITHUB_TOKEN, not a personal token.
Run logs and committed data are public. Verify the generated files contain
only intended public marketplace observations.

## 10. Enable recurring monitoring

Create the repository variable:

**Settings → Secrets and variables → Actions → Variables → New repository variable**

- Name: `MONITOR_ENABLED`
- Value: `true` (lowercase)

The workflow schedule is already in `.github/workflows/fanatics-monitor.yml`:

```yaml
on:
  schedule:
    - cron: "30 7-23 * * *"
      timezone: "America/New_York"
```

This runs hourly from 7:30 AM through 11:30 PM Eastern every day, including
both endpoints. Local times follow daylight saving changes. GitHub
scheduled executions are best-effort; delays and dropped runs are possible.
Set MONITOR_ENABLED=false to pause billable scheduled execution (manual runs
remain available). Alternatively use the workflow's disable option in Actions
to stop even the scheduled workflow from being triggered.

GitHub's public repositories may have scheduled workflows disabled after
60 days without repository activity. Check the Actions tab periodically and
re-enable a workflow if needed.

Schedule reference:
https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule

## 11. Credit and compute budgeting

| Schedule | Attempts/month (30 days, one call/run) | Attempts/month (31 days) |
| --- | ---: | ---: |
| 17 hourly runs per day (default) | 510 | 527 |
| Every hour | 720 | 744 |
| Every 30 minutes | 1,440 | 1,488 |
| Every 15 minutes | 2,880 | 2,976 |

With 1,800 local attempts per UTC calendar month, the default schedule leaves
1,110 attempts in 30 days or 1,093 in 31 days for details after protecting
10% for unexpected usage. Detail retries count toward the daily share.
Searches can use the reserve up to the hard monthly limit. Branch previews
conservatively charge their full attempt increase against daily details.
If you change the schedule, update DAILY_SEARCHES in
src/automation/clients/crawlora/budget.py to match the daily search volume. The documented Free plan offers 2,000 credits/month.
Crawlora charges successful requests; the application conservatively reserves
an attempt for **every actual outgoing call**, including retries.

The budget is a guardrail, **not a guaranteed spending limit**. The provider's
billing cycle may differ, other clients can consume your credits, and an
interrupted runner or failed state push can lose the local reservation. Check
Crawlora's own usage dashboard and enforce provider-side limits if available.
Do not assume the guard covers standalone runs from different local data dirs.

Default max_pages=1 keeps credit use predictable and fetches the newest 100
results per poll. Each additional page may consume another credit. If you want
regular broader reconciliation, allocate a separate less-frequent schedule
or adjust your page cap and budget carefully. Older cards repriced into the
qualifying range can be missed by first-page monitoring when >100 listings match.

Standard GitHub-hosted runners in public repositories are generally free under
GitHub's usage policies. API and email provider costs and limits are separate.

## 12. Customize your searches

Edit `configs/jobs/fanatics-pokemon-deals.yaml`:

```yaml
search:
  marketplace: FIXED
  category_parent: Trading Card Games
  sub_category: Pokémon (English)
  grading_service: PSA
  min_grade: 10
  max_grade: 10
  max_price: 59.99
  great_price: true
  status: LIVE
  sort: recently_added
  per_page: 100
execution:
  max_pages: 1
notifications:
  enabled: true
  price_drop_threshold: 0.05
  target_markup: 0.20
  acquisition_fee_rate: 0.00
```

Markup is on estimated acquisition cost, not sale revenue. If you know the
applicable buyer-side fee rate, adjust acquisition_fee_rate; taxes and other
transaction-specific charges are not automatically modeled. The 20% target is an
estimate assuming fee-free FanCash payout, not a signal that resale at that
price is likely.

Set notifications.enabled=false to collect data silently. Existing
notifications remain recorded when email is re-enabled.

Use `q: Charizard` for a free-text search. The supplied
`configs/jobs/fanatics-charizard-example.yaml` is disabled and not scheduled.
To add it, change its enabled flag to true, and copy
`.github/workflows/fanatics-monitor.yml` as `fanatics-charizard.yml`.
Change name, config path and cron schedule. For instance:

```yaml
name: Fanatics Charizard Monitor
on:
  schedule:
    - cron: "17 12,23 * * *"
  workflow_dispatch:
    inputs:
      dry_run:
        description: "Preview"
        type: boolean
        default: true
permissions:
  contents: write
jobs:
  monitor:
    if: github.ref_name == github.event.repository.default_branch && (github.event_name == 'workflow_dispatch' || vars.MONITOR_ENABLED == 'true')
    uses: ./.github/workflows/run-job.yml
    with:
      config: configs/jobs/fanatics-charizard-example.yaml
      dry_run: ${{ github.event_name == 'workflow_dispatch' && inputs.dry_run }}
    secrets:
      CRAWLORA_API_KEY: ${{ secrets.CRAWLORA_API_KEY }}
      EMAIL_ADDRESS: ${{ secrets.EMAIL_ADDRESS }}
      EMAIL_APP_PASSWORD: ${{ secrets.EMAIL_APP_PASSWORD }}
      EMAIL_RECIPIENT: ${{ secrets.EMAIL_RECIPIENT }}
```

That example runs twice daily (12:17 and 23:17 UTC), adding at most 62 initial
calls in a 31-day month, before retries. No new Python code or API keys are
needed. Distinct job IDs have independent histories; overlapping jobs may send
separate alerts for the same card. Stagger jobs to reduce waiting in the shared writer queue.

## 13. Optional local development

From the repository root:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock
python -m pip install --no-deps --no-build-isolation -e .
python -m unittest discover -s tests -v
python -m automation --config configs/jobs/fanatics-pokemon-deals.yaml --validate
```

Windows PowerShell activation: `.venv\Scripts\Activate.ps1`.

For a locally authenticated preview, copy .env.example to .env (the ignore file
excludes it) and set CRAWLORA_API_KEY. Then execute:

```sh
python -m automation --config configs/jobs/fanatics-pokemon-deals.yaml --dry-run --data-dir .local-data
```

The .local-data directory is ignored by Git. This has an independent ledger
from GitHub, so count local API calls separately in the Crawlora dashboard.
For a local real run add the three email variables from
the .env template, and omit --dry-run. Local and GitHub state are not synced by
this approach; do not run a real local monitor and GitHub monitor
simultaneously unless you accept independent deduplication.

## 14. Troubleshooting

| Symptom | Action |
| --- | --- |
| No workflow shown | Verify hidden .github directory and workflow files were pushed to the default branch; enable Actions. |
| Scheduled job skipped | Check MONITOR_ENABLED=true, default branch, and whether the workflow is disabled. |
| Missing setting / empty credential | Check exact secret names and whether the account/key/password is valid. |
| HTTP 401 or 403 | Verify Crawlora API key and authorization. |
| HTTP 402 or budget exhausted | Check provider usage and the shared attempt ledger; pause or wait for reset. |
| HTTP 429 or 5xx | Transient errors are retried only within bounds; later scheduled runs can recover. |
| Validation failed | Compare sanitized response in Playground with official DTO schema; adjust types explicitly. |
| No cards in email | Check matching count; no new or repriced opportunities means no email. |
| No email despite matches | Check dry_run, notifications.enabled, spam, app-password support and SMTP logs. |
| SMTP authentication failure | Recreate the app password or switch to a supported sending account/provider. |
| State push blocked | Check branch rules and contents: write policy; review push/rebase error, never force-push. |
| Duplicate alerts | Check whether a prior email succeeded but state commit failed, whether a second independent job overlaps, or whether local state and GitHub state differ. |
| Installation failure | Verify the exact pinned releases in requirements.lock are obtainable for Python 3.12 on PyPI; update pins deliberately, run CI again. |
| API results exceed 100 | Increase max_pages only with budget capacity, narrow the search, or plan periodic reconciliation. |

If a secret is accidentally committed, revoke it immediately rather than merely
deleting a line from the current file; Git history and public forks may retain
the value. Replace the affected repository secret and review your account
activity. See GitHub's secure-use reference:
https://docs.github.com/en/actions/reference/security/secure-use

## 15. Deployment checklist

- [ ] Public repository created; extracted files pushed including hidden workflows.
- [ ] CI passes.
- [ ] Crawlora API key generated.
- [ ] Gmail app password and four repository secrets configured.
- [ ] Default branch and state-write permissions confirmed.
- [ ] Manual dry run passes; actual API schema and counts verified.
- [ ] Manual real run delivers email if qualifying results exist.
- [ ] State commit verified; second run confirms deduplication.
- [ ] MONITOR_ENABLED=true enabled.
- [ ] First scheduled run observed.
- [ ] Crawlora dashboard checked periodically.

No authenticated external API call, real email, or GitHub deployment was completed
during project construction. These checks are the remaining commissioning steps.

## Auction Opportunity Scanner

This workflow is manual only. GitHub requires the workflow file to exist
on the default branch before [manual dispatch](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow).
Before rollout, run the offline preview and mocked tests in README.

1. Reuse the existing Crawlora key, tracker secrets, private repository
   variable and email credentials. The shared state writer serializes this
   workflow with Buy Now. No additional token or schedule is needed.
2. Open **Actions → Auction Opportunity Scanner → Run workflow** and
   select a reviewed revision. Choose `next_closing`, `all_live` or
   `closing_soon` with a positive hour window. Set comma-separated terms,
   e.g. `IR,SIR,SAR,ALT ART,FULL ART,Pikachu`. Enter markup as a percent (20),
   the all-in per-card maximum in USD (150.00) and a result count (100).
   Leave the request cap at 0 for monthly accounting only. The defaults
   allow 100 detail checks, 5 new tracker lookups and 2,400 search rows.
   Auction requests stop at 30 minutes, leaving about five minutes for
   reporting and usage persistence before the 35-minute timeout. Card Ladder supplies the primary
   valuation. The existing private repository stores 24-hour Card Ladder
   quotes. No additional secrets are needed. Manual auction runs skip local daily
   pacing and count toward CRAWLORA_MONTHLY_ATTEMPT_LIMIT (default 1,800).
   Match this repository variable to your monthly attempt budget. Crawlora
   may enforce additional account limits.
   For a small first probe use 3/1/0/100. A dry run can spend credits.
   Update the auction YAML for expenses and premium before running.
3. Keep dry run and email preview checked to receive the preview. Non-default
   branches always use the preview path. Uncheck email preview for logs only.
   These runs still spend credits and update accounting. They leave production
   listing history, identity mappings and price snapshots untouched. Only use
   trusted revisions because the preview receives provider credentials.
4. For a production report choose the default branch and uncheck dry run.
   This allows tracker cache writes and real mail. Every run can show the
   same lots again. Review partial coverage and uncertain lots separately.

### Temporary auction feature preview

On the trusted `feature/auction-monitor` branch only, a push changing
`.github/auction-preview.txt` requests a dry-run auction email. Ordinary
code pushes skip the scanner. After committing the workflow changes, run

```bash
date -u +%FT%TZ > .github/auction-preview.txt
git add .github/auction-preview.txt
git commit -m "Request auction preview"
git push origin feature/auction-monitor
```

The preview scans the next closing event with up to 12 Crawlora attempts,
5 details, 600 listings, 3 new tracker lookups and up to 5 results. It can spend
credits. The existing accounting jobs record usage in the default branch
ledger and private tracker store. No Buy Now scan is requested.
Before merging, remove the marker, push trigger, feature_preview job and
temporary push guard in branch_preview. Update the corresponding workflow tests.

## Competition verification

1. From the repository root with dependencies installed, run
   `PYTHONPATH=src python -m tools.preview_email` and
   `PYTHONPATH=src python -m tools.preview_auction`. Open
   `.local-data/email-previews/competition.html` and
   `auction-competition.html` and compare their .txt siblings. These fixtures
   use no credentials. Inspect the sorted prices, highlighted target, links,
   partial example and the theoretical $25.69 hammer in the auction example.
2. For hosted use, follow **Private market data** above for the private
   repository variable PPT_STATE_REPOSITORY and secret PPT_STATE_TOKEN.
   Grant contents read/write only on that private repository. Competition
   uses the existing CRAWLORA_API_KEY and needs no tracker API key.
   Missing private storage leaves competition unavailable.
3. After approval on a trusted revision, check the job's competition.enabled
   and run a manual dry run with a small result limit. Confirm the lookup
   status and attempt counts in logs. Real previews spend credits and
   reserve daily slots but do not publish cached observations. Keep branch
   guards in place. Compare one result with current active asks, excluding
   the subject listing. Check the auction minimum and premium independently.
4. After an authorized normal run, repeat within 24 hours for the same card
   with the same search scope. Expect a cache hit. The auction checkbox
   force_competition_refresh defaults off. Select it only to request a
   fresh search within existing budgets. Verify that a budget skip still
   leaves the candidate in the report. Disable competition per job to roll back.
