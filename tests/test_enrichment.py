import logging
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import httpx
from pydantic import ValidationError
from test_automation import config, priced, sample_listing

from automation.clients.crawlora.client import CrawloraClient
from automation.clients.crawlora.fanatics.client import FanaticsClient, SearchBatch
from automation.clients.crawlora.fanatics.ladder import LadderCache
from automation.clients.crawlora.fanatics.models import ListingDetail
from automation.core.context import JobContext
from automation.core.exceptions import (
    BudgetExceeded,
    CrawloraError,
    CrawloraUnavailable,
    DetailBudgetExceeded,
)
from automation.jobs.fanatics.analysis import analyze
from automation.jobs.fanatics.config import EnrichmentConfig
from automation.jobs.fanatics.deal_monitor import DealMonitorJob
from automation.storage.json_store import JsonStateStore
from automation.storage.private import LocalPrivateStore

NOW = datetime(2026, 12, 15, tzinfo=UTC)


def money(amount, currency="USD"):
    return {"amount": amount, "currency": currency}


def sale(days, amount, currency="USD"):
    return {
        "sold_date": (NOW - timedelta(days=days)).isoformat(),
        "sold_for": money(amount, currency),
    }


def payload(key="fixture-1"):
    return {
        "id": key,
        "listing_type": "FIXED",
        "seller_id": "PRIVATE",
        "card_ladder": {"estimated_value": money(60), "estimated_min": money(45)},
        "vault_item": {
            "grading_service_url": "https://example.org/?token=PRIVATE",
            "safe_market_value": money(50),
            "similar_item_transactions": [
                sale(90, 40),
                sale(2, 55),
                sale(91, 100),
                sale(-1, 75),
                sale(3, 100, "EUR"),
                sale(0, 0),
                {},
            ],
        },
        "sale_history": [sale(1, 200)],
    }


class DetailTests(unittest.TestCase):
    def test_request_and_identity(self):
        reserve = Mock()
        handler = Mock(
            return_value=httpx.Response(200, json={"code": 200, "data": payload()})
        )
        with CrawloraClient(
            "key", reserve, transport=httpx.MockTransport(handler)
        ) as http:
            client = FanaticsClient(http)
            detail = client.get_listing("fixture-1")
            self.assertEqual(detail.card_ladder.estimated_min.amount, 45)
            self.assertEqual(detail.sale_history[0].sold_for.amount, 200)
            self.assertEqual(
                str(handler.call_args.args[0].url),
                "https://api.crawlora.net/api/v1/fanaticscollect/listing/fixture-1?type=FIXED",
            )
            with self.assertRaises(CrawloraError):
                client.get_listing("other")
            with self.assertRaises(CrawloraError):
                client.get_listing("bad/path")
            self.assertEqual(reserve.call_count, 2)

    def test_provider_wide_errors(self):
        for status in (401, 402, 403, 429, 503):
            handler = Mock(return_value=httpx.Response(status))
            with (
                self.subTest(status=status),
                CrawloraClient(
                    "key",
                    Mock(),
                    transport=httpx.MockTransport(handler),
                    max_attempts=1,
                ) as http,
                self.assertRaises(CrawloraUnavailable),
            ):
                FanaticsClient(http).get_listing("a")

    def test_highs_are_independent_of_filter_window(self):
        detail = ListingDetail.model_validate(
            {
                "id": "spiritomb",
                "vault_item": {
                    "similar_item_transactions": [
                        sale(7, 56),
                        sale(2, 56),
                        sale(1, 45),
                        sale(30, 58),
                        sale(90, 62),
                        sale(91, 100),
                        sale(-1, 99),
                        sale(1, 80, "CAD"),
                        sale(0, 0),
                        {},
                    ]
                },
                "sale_history": [sale(1, 200)],
            }
        )
        result = analyze(detail, Decimal(42), NOW, 1)
        self.assertEqual(result.sales, 1)
        self.assertEqual(result.median_price, 45)
        week, month, quarter = result.windows
        self.assertEqual(week.high, (56, NOW - timedelta(days=2)))
        self.assertEqual(month.high, (58, NOW - timedelta(days=30)))
        self.assertEqual(quarter.high, (62, NOW - timedelta(days=90)))
        self.assertEqual(
            [w.at_or_above(Decimal("50.40")) for w in result.windows], [2, 3, 4]
        )

    def test_sources_and_window(self):
        detail = ListingDetail.model_validate(payload())
        result = analyze(detail, Decimal(42), NOW, 90)
        self.assertEqual(result.discount, Decimal("0.30"))
        self.assertEqual(result.sales, 2)
        self.assertEqual(result.latest, NOW - timedelta(days=2))
        self.assertEqual(result.median_price, Decimal("47.5"))
        self.assertTrue(
            result.matches(EnrichmentConfig(min_discount="0.30", min_sales=2))
        )
        self.assertFalse(result.matches(EnrichmentConfig(min_sales=3)))
        detail.card_ladder.estimated_value.currency = "EUR"
        result = analyze(detail, Decimal(42), NOW, 90)
        self.assertEqual(result.source, "Vault")
        self.assertFalse(result.matches(EnrichmentConfig(require_card_ladder=True)))
        detail.vault_item.safe_market_value.amount = Decimal(0)
        self.assertEqual(analyze(detail, Decimal(42), NOW, 90).source, "Comp median")
        detail.vault_item = None
        result = analyze(detail, Decimal(42), NOW, 90)
        self.assertIsNone(result.discount)
        self.assertFalse(result.matches(EnrichmentConfig(min_discount=0)))
        self.assertFalse(result.matches(EnrichmentConfig(require_vault=True)))

    def test_validation(self):
        for field, value in (
            ("cache_hours", 0),
            ("min_discount", 2),
            ("min_sales", -1),
            ("lookback_days", -1),
            ("max_requests_per_run", -1),
            ("typo", 1),
        ):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                EnrichmentConfig.model_validate({field: value})
        with self.assertRaises(ValidationError):
            ListingDetail.model_validate(dict(payload(), listing_type="WEEKLY"))


class EnrichmentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = JsonStateStore(self.root)
        self.context = JobContext("test", self.store, logging.getLogger("test"))
        self.cfg = config()
        self.cfg.search.require_vault = False
        self.cfg.enrichment = EnrichmentConfig(enabled=True)
        self.client = Mock()
        self.client.get_listing.side_effect = lambda key: ListingDetail.model_validate(
            payload(key)
        )
        self.mail = Mock()

    def scan(self, *items, now=NOW, dry=False):
        self.client.collect.return_value = SearchBatch(items, 1, len(items), True)
        job = DealMonitorJob(self.cfg, self.client, self.mail, clock=lambda: now)
        job.execute(replace(self.context, dry_run=dry))

    def test_buy_now_seeds_private_ladder_without_resetting_age(self):
        title = "2025 Pokemon Mega Evolution IR Shedinja #144 PSA 10"
        listing = sample_listing(title=title)
        self.client.collect.return_value = SearchBatch((listing,), 1, 1, True)
        store = LocalPrivateStore(self.root / "private")
        self.cfg.search.require_vault = True
        for now in (NOW, NOW + timedelta(hours=20)):
            job = DealMonitorJob(
                self.cfg,
                self.client,
                self.mail,
                clock=lambda now=now: now,
                ladder=LadderCache(store),
            )
            job.execute(self.context)
        self.client.get_listing.assert_called_once()
        self.assertEqual(LadderCache(store).read(title, NOW + timedelta(hours=23)), 60)
        self.assertIsNone(LadderCache(store).read(title, NOW + timedelta(hours=24)))

    def test_filters_recomputed_on_price_change_and_expiry(self):
        self.cfg.enrichment.min_discount = Decimal("0.30")
        self.cfg.notifications.acquisition_fee_rate = Decimal("0.05")
        self.scan(priced("42"))
        self.mail.send.assert_not_called()
        self.assertIn("fixture-1", self.store.read("state")["sightings"])
        self.scan(priced("40"))
        body = self.mail.send.call_args.args[0].body
        for text in (
            "Card Ladder: $60.00",
            "30.0%",
            "Median: $47.50",
            "Vault market value: $50.00",
        ):
            self.assertIn(text, body)
        self.assertNotIn(
            "PRIVATE", (self.root / "listing_details.json").read_text() + body
        )
        self.scan(priced("40"), now=NOW + timedelta(days=1))
        self.client.get_listing.assert_called_once()
        self.scan(priced("38"), now=NOW + timedelta(days=1))
        self.assertEqual(self.client.get_listing.call_count, 2)
        self.assertIn(
            "Previous alert price: $40.00", self.mail.send.call_args.args[0].body
        )

    def test_search_requires_vault_even_without_email_enrichment(self):
        self.cfg.search.require_vault = True
        self.cfg.enrichment.enabled = False
        self.cfg.enrichment.max_requests_per_run = 3
        self.client.get_listing.side_effect = [
            ListingDetail(id="empty", vault_item={}),
            ListingDetail(id="missing"),
            ListingDetail.model_validate(payload("verified")),
        ]
        self.scan(
            *(
                sample_listing(id=k)
                for k in ("empty", "missing", "verified", "deferred")
            )
        )
        self.assertEqual(self.client.get_listing.call_count, 3)
        state = self.store.read("state")
        self.assertEqual(state["active_listing_ids"], ["verified"])
        self.assertEqual(set(state["notification_history"]), {"verified"})
        events = self.store.read("price_history_2026_12")
        self.assertEqual([event["listing"]["id"] for event in events], ["verified"])

    def test_pokemon_email_includes_every_new_deal_on_page(self):
        self.cfg = config()
        items = [
            sample_listing(id=f"deal-{i}", title=f"Card [{i}]")
            for i in range(self.cfg.search.per_page)
        ]
        self.scan(*items)
        self.mail.send.assert_called_once()
        body = self.mail.send.call_args.args[0].body
        for item in items:
            self.assertIn(item.title, body)

    def test_vault_refresh_only_for_actionable_alerts(self):
        self.cfg = config()
        self.scan(priced("42"))
        self.scan(priced("39"), now=NOW + timedelta(days=6))
        self.assertEqual(self.mail.send.call_count, 2)
        self.scan(priced("38"), now=NOW + timedelta(days=7))
        self.client.get_listing.assert_called_once()
        self.scan(priced("37"), now=NOW + timedelta(days=7))
        self.assertEqual(self.client.get_listing.call_count, 2)
        self.assertEqual(self.mail.send.call_count, 3)

    def test_daily_limit_keeps_fresh_and_cached_alerts(self):
        self.cfg = config()
        self.scan(priced("42"))
        self.client.get_listing.side_effect = [
            ListingDetail.model_validate(payload("new")),
            DetailBudgetExceeded(),
        ]
        self.scan(
            sample_listing(id="new", title="Fresh deal"),
            sample_listing(id="later"),
            sample_listing(id="also-later"),
            priced("39"),
        )
        self.assertEqual(self.client.get_listing.call_count, 3)
        body = self.mail.send.call_args.args[0].body
        self.assertIn("Fresh deal", body)
        self.assertIn("Previous alert price: $42.00", body)
        self.assertEqual(
            set(self.store.read("state")["notification_history"]), {"new", "fixture-1"}
        )

    def test_cap_and_retry(self):
        self.cfg.enrichment.max_requests_per_run = 1
        items = (
            sample_listing(great_price=False),
            sample_listing(id="a"),
            sample_listing(id="b"),
        )
        self.scan(*items)
        self.client.get_listing.assert_called_once_with("a")
        self.assertEqual(set(self.store.read("state")["notification_history"]), {"a"})
        self.scan(*items)
        self.client.get_listing.assert_called_with("b")
        self.assertEqual(self.mail.send.call_count, 2)

    def test_email_highs_use_rounded_fee_adjusted_target(self):
        self.cfg.notifications.acquisition_fee_rate = Decimal("0.05")
        self.cfg.notifications.target_markup = Decimal("0.25")
        self.client.get_listing.side_effect = [
            ListingDetail.model_validate(
                {
                    "id": "fixture-1",
                    "vault_item": {
                        "similar_item_transactions": [
                            sale(8, "55.12"),
                            sale(31, "55.13"),
                        ]
                    },
                }
            )
        ]
        self.scan(priced("42"))
        body = self.mail.send.call_args.args[0].body
        self.assertIn("25% markup target: $55.13", body)
        self.assertIn("7 days: no comparable USD sales returned", body)
        self.assertIn(
            "30-day high: $55.12 on 2026-12-07 | 0 of 1 at or above target", body
        )
        self.assertIn(
            "90-day high: $55.13 on 2026-11-14 | 1 of 2 at or above target", body
        )

    def test_preview_report_includes_enriched_findings_without_writes(self):
        reports = []
        self.context = replace(self.context, preview_report=reports.append)
        self.scan(sample_listing(), dry=True)
        self.assertIn("Card Ladder: $60.00", reports[0])
        self.assertIn("20% markup target: $50.40", reports[0])
        self.assertIn(
            "7-day high: $55.00 on 2026-12-13 | 1 of 1 at or above target", reports[0]
        )
        self.assertIn("Comparable USD sales (90 days): 2", reports[0])
        self.assertFalse(list(self.root.glob("*.json")))
        self.mail.send.assert_not_called()
        self.cfg.notifications.enabled = False
        self.scan(sample_listing(), dry=True)
        self.assertEqual(len(reports), 1)

    def test_preview_and_disabled_notifications(self):
        self.scan(sample_listing(), dry=True)
        self.assertFalse(list(self.root.glob("*.json")))
        self.cfg.notifications.enabled = False
        self.scan(sample_listing())
        self.client.get_listing.assert_called_once()
        self.mail.send.assert_not_called()

    def test_failure_does_not_advance_history(self):
        self.client.get_listing.side_effect = [
            CrawloraError(),
            ListingDetail(id="fixture-1"),
        ]
        self.scan(sample_listing())
        self.assertFalse(self.store.read("state")["notification_history"])
        self.scan(sample_listing(), now=NOW + timedelta(hours=1))
        self.client.get_listing.assert_called_once()
        self.mail.send.side_effect = RuntimeError()
        retry = NOW + timedelta(minutes=90)
        with self.assertRaises(RuntimeError):
            self.scan(sample_listing(), now=retry)
        self.mail.send.side_effect = None
        self.scan(sample_listing(), now=retry)
        self.assertEqual(self.client.get_listing.call_count, 2)
        self.assertIn("Valuation unavailable", self.mail.send.call_args.args[0].body)

    def test_fresh_detail_must_agree_with_search(self):
        updates = {
            "closed": {"is_closed": True},
            "sold": {"status": "BO_STATUS_SOLD"},
            "changed": {"asking_price": money(70)},
            "foreign": {"asking_price": money(42, "EUR")},
            "available": {
                "status": "BO_STATUS_LISTED",
                "is_closed": False,
                "asking_price": money(42),
            },
        }
        self.cfg.enrichment.max_requests_per_run = len(updates)
        self.client.get_listing.side_effect = lambda key: ListingDetail(
            id=key, **updates[key]
        )
        self.scan(*(sample_listing(id=key) for key in updates))
        self.assertEqual(
            set(self.store.read("state")["notification_history"]), {"available"}
        )
        self.assertNotIn(
            "asking_price", self.store.read("listing_details")["available"]["detail"]
        )

    def test_failed_lookup_does_not_block_other_ids(self):
        self.cfg.enrichment.max_requests_per_run = 1
        items = [sample_listing(id=k) for k in "abc"]
        self.client.get_listing.side_effect = [
            CrawloraError(),
            ListingDetail(id="b"),
            ListingDetail(id="c"),
        ]
        for hour in range(3):
            self.scan(*items, now=NOW + timedelta(hours=hour))
        self.assertEqual(
            [c.args[0] for c in self.client.get_listing.call_args_list], ["a", "b", "c"]
        )
        self.assertEqual(
            set(self.store.read("state")["notification_history"]), {"b", "c"}
        )

    def test_rate_limit_stops_network_but_keeps_cache_hits(self):
        self.cfg.enrichment.min_sales = 10
        self.scan(sample_listing(id="cached"))
        self.cfg.enrichment.min_sales = 0
        handler = Mock(return_value=httpx.Response(429, headers={"Retry-After": "1"}))
        with CrawloraClient(
            "key", Mock(), transport=httpx.MockTransport(handler), sleep=Mock()
        ) as http:
            self.client.get_listing.side_effect = FanaticsClient(http).get_listing
            self.scan(
                sample_listing(id="a"),
                sample_listing(id="b"),
                sample_listing(id="cached"),
            )
        handler.assert_called_once()
        self.assertEqual(set(self.store.read("listing_details")), {"cached"})
        self.assertEqual(
            set(self.store.read("state")["notification_history"]), {"cached"}
        )

    def test_budget_exhaustion_keeps_completed_fetches(self):
        self.client.get_listing.side_effect = [ListingDetail(id="a"), BudgetExceeded()]
        with self.assertRaises(BudgetExceeded):
            self.scan(sample_listing(id="a"), sample_listing(id="b"))
        self.assertEqual(set(self.store.read("listing_details")), {"a"})
        self.mail.send.assert_not_called()
