"""Offline competition contracts using the Search fixture and real transport."""

import json
import logging
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from pydantic import ValidationError

from automation.clients.crawlora.budget import AttemptBudget
from automation.clients.crawlora.client import CrawloraClient
from automation.clients.crawlora.fanatics.client import FanaticsClient
from automation.clients.crawlora.fanatics.models import Listing
from automation.competition.model import (
    Ask,
    CompetitionConfig,
    Observation,
    Reference,
    evaluate,
)
from automation.competition.search import identify, match
from automation.competition.service import CompetitionService, CompetitionStore
from automation.core.config import read_config
from automation.core.context import JobContext
from automation.core.services import Services
from automation.jobs.auction.config import AuctionConfig
from automation.jobs.auction.economics import (
    acquisition,
    competitive_bid,
    proceeds,
    resale_target,
)
from automation.jobs.fanatics.config import DealMonitorConfig
from automation.jobs.fanatics.deal_monitor import DealMonitorJob
from automation.notifications.competition import render_supply
from automation.storage.json_store import JsonStateStore
from automation.storage.private import LocalPrivateStore

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 20, 4, 59, tzinfo=UTC)
TITLE = "2025 Pokemon Mega Evolution IR Shedinja #144 PSA 10"
KEY = identify(TITLE, 2025, "PSA", D(10))
REF = Reference("Card Ladder", D(100))
BASE = json.loads((ROOT / "tests/fixtures/search.json").read_text())["data"]["results"][
    0
]


def listing(i, amount=100, **changes):
    price = {"amount": str(amount), "currency": "USD"}
    return {
        **BASE,
        "id": str(i),
        "year": 2025,
        "title": TITLE,
        "asking_price": price,
        "current_price": price,
        "url": f"https://www.fanaticscollect.com/buy-now/{i}?private=y",
        "great_price": False,
        "certified_seller": "Other",
        "seller_id": "any",
        **changes,
    }


def evaluate_prices(prices, target=100, ref=REF, complete=True, **cfg):
    rows = tuple(Ask(id=str(i), price=D(value)) for i, value in enumerate(prices))
    return evaluate(
        KEY,
        Observation(observed=NOW, listings=rows, complete=complete),
        "self",
        D(target),
        CompetitionConfig(**cfg),
        ref,
    )


class MetricsTests(unittest.TestCase):
    def test_positions(self):
        for prices, label in [
            ([], "NO_COMPETITION"),
            ([120], "STRONG"),
            ([101], "COMPETITIVE"),
            ([100, 120], "TIED"),
            ([20, 30, 40, 100], "CROWDED"),
        ]:
            result = evaluate_prices(prices)
            self.assertEqual(result.position, label)
            self.assertEqual(result.total, len(prices))
        self.assertIsNone(evaluate_prices([]).lowest)
        self.assertEqual(evaluate_prices([125], target=110).position, "COMPETITIVE")
        self.assertEqual(evaluate_prices([80], crowded_below=1).position, "CROWDED")
        self.assertEqual(
            evaluate_prices([125], strong_advantage_pct=21).position, "COMPETITIVE"
        )

    def test_distribution_and_reference(self):
        r = evaluate_prices([125, 100, 80, 100, 160, 90])
        self.assertEqual(r.prices, (80, 90, 100, 100, 125, 160))
        self.assertEqual(
            (r.total, r.lowest, r.highest, r.median_price), (6, 80, 160, 100)
        )
        self.assertEqual((r.below, r.equal, r.above, r.rank), (2, 2, 2, 3))
        self.assertEqual((r.advantage, r.advantage_pct), (-20, -25))
        self.assertEqual((r.overpriced, r.realistic), (2, 4))
        self.assertEqual(evaluate_prices([125]).advantage_pct, 20)
        self.assertEqual(evaluate_prices([130], target=140).below, 1)
        for ref in (None, Reference("invalid", D(0))):
            r = evaluate_prices([200], ref=ref)
            self.assertIsNone(r.overpriced)
            self.assertIsNone(competitive_bid(r, AuctionConfig(id="test")))

    def test_bid_floor_and_fee_roundtrip(self):
        cfg = AuctionConfig(id="test")
        self.assertEqual(competitive_bid(evaluate_prices([90]), cfg), D("61.80"))
        self.assertEqual(competitive_bid(evaluate_prices([200]), cfg), D("69.44"))
        self.assertIsNone(competitive_bid(evaluate_prices([]), cfg))
        self.assertIsNone(competitive_bid(evaluate_prices([90], complete=False), cfg))
        self.assertIsNone(competitive_bid(evaluate_prices([1]), cfg))
        cfg = AuctionConfig(
            id="test",
            maximum_acquisition_cost=50,
            additional_costs=2,
            resale_costs=3,
            resale_fee_rate="0.10",
            bid_increment=5,
        )
        result = evaluate_prices([60])
        bid = competitive_bid(result, cfg, D(12))
        self.assertEqual(bid, D(32))
        self.assertLessEqual(acquisition(bid, cfg) * D("1.20"), proceeds(D(59), cfg))
        self.assertLessEqual(acquisition(bid, cfg), 50)
        self.assertEqual(competitive_bid(evaluate_prices([200]), cfg), 40)
        self.assertIsNone(competitive_bid(result, cfg, D(40)))
        self.assertEqual(resale_target(bid, cfg), D("57.20"))

    def test_identity_and_price(self):
        self.assertIsNotNone(match(KEY, Listing.model_validate(listing(1)))[0])
        for changes in [
            {"grade": 9},
            {"grading_service": "CGC"},
            {"status": "SOLD"},
            {"marketplace": "WEEKLY"},
            {"year": 2024},
            {"card_number": "143"},
            {"sub_categories": ["Pokémon (Japanese)"]},
            {"asking_price": None},
            {"asking_price": {"amount": 0, "currency": "USD"}},
            {"asking_price": {"amount": 100, "currency": "CAD"}},
            {"current_price": {"amount": 1, "currency": "USD"}},
            *(
                {"title": TITLE.replace(a, b)}
                for a, b in [
                    ("IR", "SIR"),
                    ("IR", "Reverse Holo"),
                    ("IR", "1st Edition IR"),
                    ("Mega Evolution", "Base Set"),
                    ("Shedinja", "Pikachu"),
                    ("144", "143"),
                    ("Pokemon", "Pokemon Japanese"),
                ]
            ),
        ]:
            with self.subTest(changes=changes):
                self.assertIsNone(
                    match(KEY, Listing.model_validate(listing(1, **changes)))[0]
                )
        self.assertIsNone(identify("PSA 10", 2025, "PSA", D(10)))

    def test_config(self):
        for value in ("5.0", 5.0, "5", 5):
            self.assertEqual(CompetitionConfig(daily_cards=value).daily_cards, 5)
        for values in (
            {"daily_cards": True},
            {"daily_cards": "5.1"},
            {"cache_hours": 25},
            {"timezone": "Bogus"},
            {"display_limit": 0},
            {"undercut": -1},
            {"filtering_enabled": True},
            {"enabled": "true"},
        ):
            with self.assertRaises(ValidationError):
                CompetitionConfig(**values)
        self.assertEqual(AuctionConfig(id="a").competition.daily_cards, 20)
        self.assertEqual(
            DealMonitorConfig.model_validate(
                read_config(ROOT / "configs/jobs/fanatics-pokemon-deals.yaml")
            ).competition.daily_cards,
            5,
        )


class SupplyTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.store = LocalPrivateStore(self.root / "private")
        self.ledger = JsonStateStore(self.root / "data")
        self.budget = AttemptBudget(self.ledger, 100, today=lambda: NOW.date())
        self.transport = stack.enter_context(
            CrawloraClient(
                "fixture",
                self.budget.reserve,
                transport=httpx.MockTransport(self.respond),
                sleep=lambda _: None,
            )
        )
        self.client = FanaticsClient(self.transport)
        self.requests = []
        self.pages = [[listing(1, 42), listing(2, 120)]]
        self.now = NOW

    def respond(self, request):
        params = request.url.params
        self.requests.append(params)
        if "q" in params:
            self.assertEqual(
                (params["marketplace"], params["status"], params["sort"]),
                ("FIXED", "LIVE", "lowest_price"),
            )
            self.assertTrue(
                {
                    "great_price",
                    "seller_id",
                    "certified_seller",
                    "max_price",
                }.isdisjoint(params)
            )
        page = int(params["page"])
        rows = self.pages[page - 1]
        if rows is None:
            raise httpx.ReadTimeout("timeout")
        if isinstance(rows, int):
            return httpx.Response(rows)
        return httpx.Response(
            200,
            json={
                "code": 200,
                "data": {
                    "page": page,
                    "total_pages": len(self.pages),
                    "total": sum(
                        len(p) if isinstance(p, list) else 1 for p in self.pages
                    ),
                    "per_page": 100,
                    "results": rows,
                },
            },
        )

    def service(self, job="buy_now", dry=False, force=False, **values):
        return CompetitionService(
            self.client,
            self.store,
            CompetitionConfig(**values),
            job,
            dry_run=dry,
            force=force,
            clock=lambda: self.now,
        )

    def run_card(self, service, listing_id="1", target=90, title=TITLE):
        return service.analyze(
            title=title,
            year=2025,
            grader="PSA",
            grade=D(10),
            listing_id=listing_id,
            target=D(target),
            reference=REF,
        )

    def test_cache_target_and_exclusion(self):
        first = self.service()
        a = self.run_card(first)
        b = self.run_card(first, "2", 50)
        self.assertEqual((a.lowest, b.lowest), (120, 42))
        self.assertEqual((a.rank, b.rank), (1, 2))
        self.now += timedelta(hours=23, minutes=59)
        c = self.run_card(self.service("auction"), "lot", 130)
        self.assertTrue(c.cached)
        self.assertEqual(c.observation.observed, NOW)
        self.assertEqual(c.rank, 3)
        self.assertFalse(
            (self.root / "private/competition_daily_auction.json").exists()
        )
        self.assertEqual(len(self.requests), 1)
        self.now += timedelta(minutes=1)
        stale = self.run_card(self.service("auction", daily_cards=0))
        self.assertEqual(stale.status, "expired")
        self.assertIsNone(stale.rank)
        self.assertIsNone(competitive_bid(stale, AuctionConfig(id="test")))
        self.assertFalse(self.run_card(self.service("auction")).cached)
        self.assertEqual(len(self.requests), 2)
        self.assertFalse(self.run_card(self.service("auction", force=True)).cached)
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(self.ledger.read("crawlora_usage")["attempts"], 3)

    def test_expiry_during_scan_and_search_cutoff(self):
        service = self.service(cache_hours=1)
        result = self.run_card(service)
        self.assertEqual(result.status, "complete")
        self.now += timedelta(hours=1)
        self.assertEqual(service.current(result).status, "expired")
        self.assertIsNone(self.run_card(service).rank)
        service.deadline.stopped = True
        self.assertEqual(
            self.run_card(service, title=TITLE.replace("144", "145")).status, "budget"
        )
        self.assertEqual(len(self.requests), 1)

    def test_budget_failure_and_conflict_fail_closed(self):
        with patch.object(self.store, "transaction", side_effect=OSError("private")):
            response = self.run_card(self.service())
            self.assertEqual(response.status, "unavailable")
            self.assertIsNone(response.total)
        self.assertFalse(self.requests)
        self.pages = [[listing(1), listing(2, asking_price=None)]]
        response = self.run_card(self.service())
        self.assertEqual(response.status, "partial")
        self.assertNotIn("0 active", render_supply(response)[0])

    def test_manual_refresh_respects_daily_cap(self):
        self.run_card(self.service("auction", daily_cards=1))
        service = self.service("auction", daily_cards=1, force=True)
        self.assertEqual(
            self.run_card(service, title=TITLE.replace("144", "143")).status, "budget"
        )
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.run_card(service).status, "complete")
        self.assertEqual(self.ledger.read("crawlora_usage")["attempts"], 2)

    def test_daily_concurrent_limits_and_rollover(self):
        for job, limit in (("buy_now", 5), ("auction", 20)):

            def reserve(i, job=job, limit=limit):
                state = CompetitionStore(
                    self.store, CompetitionConfig(daily_cards=limit), job
                )
                return state.reserve(
                    identify(TITLE.replace("144", str(i)), 2025, "PSA", D(10)), self.now
                )

            with ThreadPoolExecutor(8) as pool:
                self.assertEqual(sum(pool.map(reserve, range(30))), limit)
            self.assertFalse(reserve(100))
        self.now += timedelta(minutes=1)
        self.assertTrue(reserve(100))
        self.assertTrue(reserve(100))

    def test_dry_runs_charge_without_saving_observations(self):
        self.run_card(self.service(dry=True, daily_cards=1))
        second = self.run_card(
            self.service(dry=True, daily_cards=1), title=TITLE.replace("144", "2")
        )
        self.assertEqual(second.status, "budget")
        self.assertNotIn("0 active", render_supply(second)[1])
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(
            [p.name for p in (self.root / "private").glob("*.json")],
            ["competition_daily_buy_now.json"],
        )
        self.assertEqual(self.ledger.read("crawlora_usage")["attempts"], 1)
        self.assertFalse(self.run_card(self.service()).cached)
        self.assertFalse(self.run_card(self.service(cache_hours=0)).cached)

    def test_page_limit_partial_duplicate_and_empty(self):
        self.pages = [[listing(2, 100)], [listing(3, 125)]]
        partial = self.run_card(self.service(max_pages=1))
        self.assertEqual(partial.status, "partial")
        self.assertIsNone(partial.rank)
        self.assertIsNone(partial.total)
        self.assertEqual(self.run_card(self.service()).total, 2)
        self.pages[1] = [listing(2)]
        duplicate = self.run_card(self.service(cache_hours=0))
        self.assertEqual(len(duplicate.listings), 1)
        self.assertEqual(duplicate.status, "partial")
        self.pages = [[]]
        empty = self.run_card(self.service(cache_hours=0))
        self.assertEqual(empty.position, "NO_COMPETITION")
        self.assertIn("0 active", render_supply(empty)[0])

    def test_failure_and_request_limits(self):
        self.pages = [None]
        self.transport.remaining_requests = 6
        failed = self.run_card(self.service(max_attempts=2))
        self.assertIsNone(failed.total)
        self.assertEqual(self.transport.remaining_requests, 4)
        self.pages = [403]
        self.assertEqual(self.run_card(self.service()).status, "unavailable")
        self.pages = [[listing(2)], None]
        self.assertEqual(self.run_card(self.service()).status, "partial")
        self.assertEqual(self.transport.remaining_requests, 0)
        self.assertEqual(len(self.requests), 6)
        self.pages = [[]]
        self.transport.remaining_requests = None
        self.budget.limit = 6
        self.assertEqual(
            self.run_card(self.service("auction", force=True)).status, "budget"
        )
        self.assertEqual(len(self.requests), 6)

    def test_private_state_safety(self):
        with (
            ExitStack() as stack,
            patch.dict("os.environ", {"GITHUB_ACTIONS": "true"}, clear=True),
        ):
            services = Services(self.root, stack)
            self.assertIsNone(
                services.competition(
                    self.client, CompetitionConfig(enabled=False), "buy_now", False
                )
            )
            service = services.competition(
                self.client, CompetitionConfig(), "buy_now", True
            )
            self.assertEqual(self.run_card(service).status, "unavailable")
            self.assertFalse(self.requests)

    def test_monitor_integration(self):
        cfg = DealMonitorConfig.model_validate(
            read_config(ROOT / "configs/jobs/fanatics-pokemon-deals.yaml")
        )
        cfg.enrichment.enabled = False
        cfg.search.require_vault = False
        self.pages = [[listing(1, 42, great_price=True), listing(2, 120)]]
        mail = Mock()
        job = DealMonitorJob(
            cfg, self.client, mail, clock=lambda: NOW, competition=self.service()
        )
        job.execute(JobContext(cfg.id, self.ledger, logging.getLogger("test")))
        report = mail.send.call_args.args[0]
        for part in (report.html, report.body):
            self.assertIn("1 active", part)
            self.assertIn("Target $50.40", part)
            self.assertIn("Lowest $120.00", part)
        self.assertNotIn("competition", json.dumps(self.ledger.read("state")))

    def test_report_limit_and_safe_links(self):
        self.pages = [
            [listing(2, 90), listing(3, 100), listing(4, 140, url="javascript:bad")]
        ]
        report = self.run_card(self.service(display_limit=1))
        html, text = render_supply(report, D("52.34"))
        for part in (html, text):
            self.assertIn("3 active", part)
            self.assertIn("1 tied", part)
            self.assertIn("+2 more", part)
            self.assertIn("$52.34", part)
            self.assertNotIn("javascript", part)
        self.assertIn("buy-now/2", html)
        self.assertNotIn("private=y", html)
