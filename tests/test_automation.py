import json
import logging
import tempfile
import unittest
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import httpx
from pydantic import ValidationError

from automation.clients.crawlora.budget import AttemptBudget
from automation.clients.crawlora.client import CrawloraClient
from automation.clients.crawlora.fanatics.client import FanaticsClient, SearchBatch
from automation.clients.crawlora.fanatics.models import Listing, Money, SearchResponse
from automation.clients.crawlora.fanatics.queries import SearchQuery
from automation.core.config import read_config
from automation.core.context import JobContext
from automation.core.exceptions import AutomationError, BudgetExceeded, CrawloraError
from automation.jobs.fanatics.config import DealMonitorConfig
from automation.jobs.fanatics.deal_monitor import DealMonitorJob
from automation.jobs.fanatics.filters import matches, public_listing_url
from automation.jobs.fanatics.formatter import Opportunity, format_opportunities
from automation.jobs.fanatics.state import PublicListing
from automation.notifications.email import EmailNotifier
from automation.notifications.models import Notification
from automation.registry import resolve_job
from automation.runner import run_job
from automation.storage.json_store import JsonStateStore

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/jobs/fanatics-pokemon-deals.yaml"
FIXTURE = ROOT / "tests/fixtures/search.json"


def sample_payload() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def sample_listing(**updates: Any) -> Listing:
    data = sample_payload()["data"]["results"][0]
    data.update(updates)
    return Listing.model_validate(data)


def config() -> DealMonitorConfig:
    return DealMonitorConfig.model_validate(read_config(CONFIG))


def priced(amount: str) -> Listing:
    money = Money(amount=Decimal(amount), currency="USD")
    return sample_listing(current_price=money, asking_price=money)


class ConfigTests(unittest.TestCase):
    def test_manual_buy_now_ceiling(self):
        raw = read_config(CONFIG)
        with patch.dict("os.environ", BUY_NOW_MAX_PRICE="120.25"):
            cfg = resolve_job(raw)[1]
            self.assertEqual(cfg.search.to_params()["max_price"], "120.25")
            for price, expected in [("120.25", True), ("120.26", False)]:
                money = {"currency": "USD", "amount": price}
                item = sample_listing(current_price=money, asking_price=money)
                self.assertEqual(matches(item, cfg.search), expected)
        with patch.dict("os.environ", BUY_NOW_MAX_PRICE=""):
            self.assertEqual(resolve_job(raw)[1].search.max_price, Decimal("59.99"))
        for value in ("0", "-1", "10.001", "NaN", "$100"):
            with (
                patch.dict("os.environ", BUY_NOW_MAX_PRICE=value),
                self.assertRaises(ValueError),
            ):
                resolve_job(raw)

    def test_actual_yaml_and_request(self):
        params = config().search.to_params()
        self.assertEqual(params["sub_category"], "Pokémon (English)")
        self.assertEqual(params["great_price"], "true")
        self.assertEqual(params["max_price"], "59.99")
        self.assertEqual(params["per_page"], 100)

    def test_q_not_query(self):
        self.assertEqual(SearchQuery(q="Charizard").to_params()["q"], "Charizard")
        with self.assertRaises(ValidationError):
            SearchQuery.model_validate({"query": "Charizard"})

    def test_invalid_bounds(self):
        with self.assertRaises(ValidationError):
            SearchQuery(min_grade=Decimal(10), max_grade=Decimal(9))
        with self.assertRaises(ValidationError):
            SearchQuery(per_page=101)

    def test_unknown_config_and_unsafe_id(self):
        raw = read_config(CONFIG)
        for update in ({"id": "../test"}, {"unknown": True}):
            with self.subTest(update=update), self.assertRaises(ValidationError):
                DealMonitorConfig.model_validate({**raw, **update})

    def test_not_auction_or_sold(self):
        raw = read_config(CONFIG)
        for field, value in (("marketplace", "WEEKLY"), ("status", "SOLD")):
            raw2 = {**raw, "search": {**raw["search"], field: value}}
            with self.assertRaises(ValidationError):
                DealMonitorConfig.model_validate(raw2)


class FilterTests(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(matches(sample_listing(), config().search))
        self.assertTrue(matches(priced("59.99"), config().search))

    def test_wrong_and_missing_fields_fail_closed(self):
        invalid = [
            priced("60"),
            sample_listing(grade=9),
            sample_listing(grade=None),
            sample_listing(grading_service="CGC"),
            sample_listing(sub_categories=["Trading Card Games > Pokémon (Japanese)"]),
            sample_listing(sub_categories=None),
            sample_listing(great_price=False),
            sample_listing(great_price=None),
            sample_listing(marketplace="WEEKLY"),
            sample_listing(status="Sold"),
            sample_listing(current_price=None),
            sample_listing(current_price={"amount": 42, "currency": "EUR"}),
            sample_listing(asking_price={"amount": 43, "currency": "USD"}),
            sample_listing(url="https://evil.example/buy-now/fixture-1"),
        ]
        for listing in invalid:
            with self.subTest(listing=listing):
                self.assertFalse(matches(listing, config().search))

    def test_url_sanitized(self):
        self.assertEqual(
            public_listing_url(
                "https://www.fanaticscollect.com/buy-now/abc?secret=123#x"
            ),
            "https://www.fanaticscollect.com/buy-now/abc",
        )
        self.assertIsNone(
            public_listing_url("https://user@fanaticscollect.com/buy-now/x")
        )


class StorageBudgetTests(unittest.TestCase):
    def test_round_trip_and_namespace(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = JsonStateStore(Path(tmp) / "a")
            b = JsonStateStore(Path(tmp) / "b")
            a.write("state", {"price": "42"})
            self.assertEqual(a.read("state"), {"price": "42"})
            self.assertIsNone(b.read("state"))
            with self.assertRaises(ValueError):
                a.write("../unsafe", {})
            (Path(tmp) / "a/state.json").write_text("{bad")
            with self.assertRaises(json.JSONDecodeError):
                a.read("state")

    def test_shared_budget_blocks_and_rolls_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = JsonStateStore(Path(tmp))
            a = AttemptBudget(store, 2, lambda: date(2026, 12, 31))
            b = AttemptBudget(store, 2, lambda: date(2026, 12, 31))
            a.reserve()
            b.reserve()
            with self.assertRaises(BudgetExceeded):
                a.reserve()
            AttemptBudget(store, 2, lambda: date(2027, 1, 1)).reserve()
            self.assertEqual(store.read("crawlora_usage")["attempts"], 1)


class ApiTests(unittest.TestCase):
    def client(self, handler, reserve=None, sleep=None):
        return CrawloraClient(
            "fake-api-key",
            reserve or Mock(),
            transport=httpx.MockTransport(handler),
            sleep=sleep or Mock(),
        )

    def test_documented_contract(self):
        def handler(request):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.path, "/api/v1/fanaticscollect/search")
            self.assertEqual(request.headers["x-api-key"], "fake-api-key")
            self.assertEqual(request.url.params["great_price"], "true")
            self.assertEqual(request.url.params["max_price"], "59.99")
            return httpx.Response(200, json=sample_payload())

        with self.client(handler) as client:
            result = FanaticsClient(client).search(config().search)
            self.assertEqual(result.results[0].current_price.amount, Decimal(42))

    def test_retry_counts_attempts(self):
        responses = iter([429, 503, 200])

        def handler(request):
            code = next(responses)
            return httpx.Response(
                code, json=sample_payload(), headers={"Retry-After": "1"}
            )

        reserve, sleep = Mock(), Mock()
        with self.client(handler, reserve, sleep) as client:
            client.get("fanaticscollect/search")
        self.assertEqual(reserve.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_auth_redirect_and_quota_fail_fast(self):
        for status in (401, 403, 302, 402):
            with self.subTest(status=status):
                handler = Mock(return_value=httpx.Response(status))
                with self.client(handler) as client, self.assertRaises(CrawloraError):
                    client.get("fanaticscollect/search")
                self.assertEqual(handler.call_count, 1)

    def test_invalid_envelope(self):
        with (
            self.client(lambda _: httpx.Response(200, json={"code": 500})) as client,
            self.assertRaises(CrawloraError),
        ):
            client.get("fanaticscollect/search")

    def test_network_retry_exhaustion(self):
        handler = Mock(side_effect=httpx.ReadTimeout("simulated timeout"))
        with self.client(handler) as client, self.assertRaises(CrawloraError):
            client.get("fanaticscollect/search")
        self.assertEqual(handler.call_count, 3)

    def test_provider_requested_long_delay_defers(self):
        handler = Mock(return_value=httpx.Response(429, headers={"Retry-After": "120"}))
        with self.client(handler) as client, self.assertRaises(CrawloraError):
            client.get("fanaticscollect/search")
        self.assertEqual(handler.call_count, 1)

    def test_invalid_response_listing_fails_schema(self):
        data = sample_payload()["data"]
        del data["results"][0]["id"]
        with self.assertRaises(ValidationError):
            SearchResponse.model_validate(data)

    def test_pagination_dedup_and_limit(self):
        def handler(request):
            page = int(request.url.params["page"])
            data = sample_payload()
            data["data"].update(page=page, total=3, total_pages=3)
            if page > 1:
                data["data"]["results"].append(
                    {**data["data"]["results"][0], "id": f"fixture-{page}"}
                )
            return httpx.Response(200, json=data)

        with self.client(handler) as transport:
            fanatics = FanaticsClient(transport)
            partial = fanatics.collect(config().search, 1)
            self.assertFalse(partial.complete)
            self.assertEqual(partial.pages_fetched, 1)
            full = fanatics.collect(config().search, 3)
            self.assertEqual(len(full.listings), 3)
            self.assertTrue(full.complete)

    def test_empty_first_page(self):
        payload = sample_payload()
        payload["data"].update(total=0, total_pages=0, results=[])
        with self.client(lambda _: httpx.Response(200, json=payload)) as transport:
            result = FanaticsClient(transport).collect(config().search)
            self.assertEqual(result.listings, ())
            self.assertTrue(result.complete)


class DealJobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = JsonStateStore(Path(self.temp.name))
        self.client = Mock()
        self.notifier = Mock()
        self.context = JobContext("test-job", self.store, logging.getLogger("test"))
        # Exercise legacy jobs without an enrichment block.
        raw = read_config(CONFIG)
        raw.pop("enrichment", None)
        raw["search"].pop("require_vault", None)
        self.job = DealMonitorJob(
            DealMonitorConfig.model_validate(raw),
            self.client,
            self.notifier,
            clock=lambda: datetime(2026, 12, 15, tzinfo=UTC),
        )

    def run_listings(self, *listings: Listing, context=None):
        self.client.collect.return_value = SearchBatch(
            tuple(listings), 1, len(listings), True
        )
        self.job.execute(context or self.context)

    def test_new_and_repeat_only_one_alert(self):
        self.run_listings(priced("42"))
        self.run_listings(priced("42"))
        self.assertEqual(self.notifier.send.call_count, 1)
        self.assertEqual(
            self.store.read("state")["notification_history"]["fixture-1"][
                "last_notified_price"
            ],
            "42",
        )
        self.assertEqual(len(self.store.read("price_history_2026_12")), 1)

    def test_relative_price_drop_and_reappearance(self):
        self.run_listings(priced("40"))
        self.run_listings(priced("39"))
        self.run_listings()
        self.run_listings(priced("39"))
        self.run_listings(priced("38"))
        self.run_listings(priced("50"))
        self.assertEqual(self.notifier.send.call_count, 2)
        self.assertEqual(len(self.store.read("price_history_2026_12")), 4)

    def test_email_failure_preserves_retry(self):
        self.notifier.send.side_effect = AutomationError("simulated email failure")
        with self.assertRaises(AutomationError):
            self.run_listings(priced("42"))
        self.assertEqual(self.store.read("state")["notification_history"], {})
        self.notifier.send.side_effect = None
        self.run_listings(priced("42"))
        self.assertEqual(self.notifier.send.call_count, 2)

    def test_preview_does_not_write_or_send(self):
        dry = JobContext("test-job", self.store, logging.getLogger("test"), True)
        self.run_listings(priced("42"), context=dry)
        self.notifier.send.assert_not_called()
        self.assertIsNone(self.store.read("state"))

    def test_preview_report_preserves_production_alert_history(self):
        self.run_listings(priced("50"))
        before = self.store.read("state")
        reports = []
        preview = JobContext(
            "test-job", self.store, self.context.logger, True, reports.append
        )
        self.run_listings(priced("50"), context=preview)
        self.run_listings(priced("42"), context=preview)
        self.assertIn("No new or repriced listings", reports[0])
        self.assertIn("Previous alert price: $50.00", reports[1])
        self.assertIn("Price: $42.00", reports[1])
        self.assertEqual(self.store.read("state"), before)
        self.notifier.send.assert_called_once()

    def test_no_matching_does_not_send(self):
        self.run_listings(sample_listing(great_price=False))
        self.notifier.send.assert_not_called()
        self.assertEqual(self.store.read("state")["active_listing_ids"], [])

    def test_failed_search_does_not_touch_state(self):
        self.run_listings(priced("42"))
        previous = self.store.read("state")
        self.client.collect.side_effect = CrawloraError("failed")
        with self.assertRaises(CrawloraError):
            self.job.execute(self.context)
        self.assertEqual(self.store.read("state"), previous)

    def test_disabled_notifications_still_collect(self):
        cfg = config()
        cfg.notifications.enabled = False
        cfg.search.require_vault = False
        self.job = DealMonitorJob(cfg, self.client, None)
        self.run_listings(priced("42"))
        self.assertEqual(self.store.read("state")["notification_history"], {})

    def test_target_rounded_up(self):
        item = PublicListing.from_listing(priced("42.01"))
        email = format_opportunities(
            "test", [Opportunity(item)], config().notifications
        )
        self.assertIn("$50.42", email.body)
        self.assertIn("not guaranteed", email.body)


class RunnerAndEmailTests(unittest.TestCase):
    def test_buy_now_manual_runs_share_monthly_limit_after_daily_exhaustion(self):
        env = {
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_ACTIONS": "true",
            "BUY_NOW_MAX_PRICE": "200",
            "CRAWLORA_API_KEY": "test",
            "CRAWLORA_MONTHLY_ATTEMPT_LIMIT": "346",
        }
        search = sample_payload()
        item = search["data"]["results"][0]
        for field in ("current_price", "asking_price"):
            item[field]["amount"] = 200
        detail = {"id": item["id"], "vault_item": {"origin_type": "VAULT"}}
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict("os.environ", env, clear=True),
            patch(
                "automation.core.services.AttemptBudget",
                side_effect=lambda *a, **kw: AttemptBudget(
                    *a, today=lambda: date(2026, 12, 18), **kw
                ),
            ),
            patch("automation.core.services.Services.email") as email,
            patch("httpx.Client.get") as get,
        ):
            root = Path(tmp)
            ledger = JsonStateStore(root / "_shared")
            ledger.write(
                "crawlora_usage",
                {
                    "month": "2026-12",
                    "day": "2026-12-18",
                    "attempts": 342,
                    "opening_attempts": 111,
                    "detail_attempts": 207,
                },
            )
            get.side_effect = [
                httpx.Response(200, json=payload)
                for payload in (search, {"code": 200, "data": detail})
            ] * 2
            previews = []
            run_job(CONFIG, root, dry_run=True, preview_notification=previews.append)
            self.assertIn(item["title"], previews[0].body)
            run_job(CONFIG, root)
            self.assertIn(item["title"], email.return_value.send.call_args.args[0].body)
            with self.assertRaisesRegex(BudgetExceeded, "Monthly Crawlora"):
                run_job(CONFIG, root, dry_run=True)
            self.assertEqual(get.call_count, 4)
            usage = ledger.read("crawlora_usage")
            self.assertEqual((usage["attempts"], usage["detail_attempts"]), (346, 209))

    def test_disabled_job_and_validate_do_not_need_credentials(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict("os.environ", {}, clear=True),
        ):
            root = Path(tmp)
            run_job(CONFIG, root, validate_only=True)
            run_job(ROOT / "configs/jobs/fanatics-charizard-example.yaml", root)
            self.assertFalse(list(root.iterdir()))

    @patch("automation.notifications.email.smtplib.SMTP_SSL")
    def test_smtp_delivery(self, smtp):
        connection = smtp.return_value.__enter__.return_value
        connection.send_message.return_value = {}
        notifier = EmailNotifier(
            "sender@example.com", "fake-password", "recipient@example.com"
        )
        notifier.send(Notification("Subject", "Body"))
        connection.login.assert_called_once_with("sender@example.com", "fake-password")
        message = connection.send_message.call_args.args[0]
        self.assertEqual(message["To"], "recipient@example.com")
        self.assertEqual(message["Subject"], "Subject")


if __name__ == "__main__":
    unittest.main()
