import json
import logging
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import UUID

import httpx
import yaml
from pydantic import ValidationError

from automation.clients.crawlora.budget import AttemptBudget
from automation.clients.crawlora.client import CrawloraClient
from automation.clients.crawlora.fanatics.auctions import (
    Auction,
    WeeklyDetail,
    WeeklyLot,
)
from automation.clients.crawlora.fanatics.client import FanaticsClient
from automation.clients.crawlora.fanatics.ladder import LadderCache
from automation.clients.crawlora.fanatics.models import SearchResponse
from automation.clients.pokemon_price_tracker.budget import DailyBudget
from automation.clients.pokemon_price_tracker.client import TrackerClient
from automation.clients.pokemon_price_tracker.identity import parse_title
from automation.clients.pokemon_price_tracker.provider import TrackerProvider
from automation.competition.service import CompetitionService
from automation.core.context import JobContext
from automation.core.deadline import RequestDeadline
from automation.core.exceptions import BudgetExceeded, DetailBudgetExceeded
from automation.core.services import Services
from automation.jobs.auction.config import AuctionConfig, Dispatch, Economics
from automation.jobs.auction.discovery import (
    check_bids,
    eligible,
    match_terms,
    query,
    select,
)
from automation.jobs.auction.economics import (
    acquisition,
    capital_limit,
    estimate,
    valuation_limit,
)
from automation.jobs.auction.job import AuctionJob
from automation.jobs.auction.report import render
from automation.market import MarketResult
from automation.registry import build_auction, resolve_job
from automation.storage.json_store import JsonStateStore
from automation.storage.private import LocalPrivateStore
from tools.preview_auction import fixture
from tools.preview_email import NOW, examples

ROOT = Path(__file__).resolve().parents[1]
TITLE = "2025 Pokemon Mega Evolution IR Shedinja #144 PSA 10"
CFG = AuctionConfig(id="weekly")
EVENT = Auction(
    id="one",
    urn="WEEKLY:one",
    marketplace="WEEKLY",
    status="LIVE",
    name="Weekly #1",
    starts_at=NOW - timedelta(days=2),
    ends_at=NOW + timedelta(hours=3),
)


def money(amount):
    return {"amount": str(amount), "currency": "USD"}


def lot(n=1, bid=100, **values):
    key = str(UUID(int=n))
    return {
        "id": key,
        "marketplace": "WEEKLY",
        "auction_urn": EVENT.urn,
        "status": "Live",
        "title": TITLE,
        "url": f"https://www.fanaticscollect.com/weekly/{key}",
        "current_price": money(bid),
        "category_parent": "Trading Card Games",
        "sub_categories": ["Trading Card Games > Pokémon (English)"],
        "grading_service": "PSA",
        "grade": 10,
        **values,
    }


def detail(n=1, bid=100, **values):
    return {
        "id": str(UUID(int=n)),
        "listing_type": "WEEKLY",
        "auction": EVENT.model_dump(mode="json"),
        "bid_count": 3,
        "current_bid": money(bid),
        "starting_price": money(5),
        "status": "STATUS_LIVE",
        "is_closed": False,
        "vault_item": {"id": "vault"},
        "card_ladder": {"estimated_value": money(150)},
        **values,
    }


class EconomicsTests(unittest.TestCase):
    def test_hard_cap(self):
        self.assertEqual(CFG.maximum_acquisition_cost, D("150.00"))
        for budget, premium, expenses, limit in [
            ("150", ".2", "0", "125"),
            ("150", ".2", "2", "123.33"),
            ("99.99", ".1", "3.50", "87.71"),
            ("20", "0", "0", "20"),
            ("100", ".25", "5", "76"),
            ("0.01", ".2", "0", "0"),
            ("10", ".2", "11", "0"),
        ]:
            with self.subTest(budget=budget):
                rules = Economics(
                    maximum_acquisition_cost=D(budget),
                    buyer_premium=D(premium),
                    additional_costs=D(expenses),
                )
                cap = capital_limit(rules)
                self.assertEqual(cap, D(limit))
                if cap:
                    self.assertLessEqual(acquisition(cap, rules), D(budget))
                self.assertGreater(acquisition(cap + D(".01"), rules), D(budget))
                self.assertEqual(estimate(D(5), D(999999), rules).effective, cap)

    def test_valuation_lower_and_rounding(self):
        rules = Economics(
            resale_fee_rate=D(".1"), resale_costs=D(2), additional_costs=D(3)
        )
        trade = estimate(D(40), D(100), rules)
        self.assertEqual(
            (trade.cost, trade.target, trade.net, trade.profit),
            (51, D("61.20"), 88, 37),
        )
        self.assertEqual(trade.effective, D("58.60"))
        self.assertEqual(trade.markup, D(37) / 51)
        for price in ("1.01", "9.99", "54.47", "150", "1000"):
            cap = valuation_limit(D(price), CFG)
            self.assertLessEqual(estimate(cap, D(price), CFG).target, D(price))
            self.assertGreater(estimate(cap + D(".01"), D(price), CFG).target, D(price))

    def test_bids(self):
        def quote(search, **kwargs):
            return check_bids(
                WeeklyLot.model_validate(lot(bid=search)),
                WeeklyDetail.model_validate(detail(**kwargs)),
                CFG,
            )

        self.assertEqual(quote(120).basis, 100)
        self.assertEqual(quote(100).minimum, None)
        self.assertEqual(quote(125, bid=125).basis, 125)
        self.assertIsNone(quote("125.01", bid="125.01"))
        self.assertIsNone(quote(100, next_minimum_bid=money("125.01")))
        self.assertEqual(quote(100, next_minimum_bid=money(125)).basis, 125)
        self.assertEqual(quote(0, bid_count=0, current_bid=None).basis, 5)
        for values in (
            {"current_bid": None},
            {"starting_price": None, "bid_count": 0, "current_bid": None},
            {"current_bid": money(101)},
            {"next_minimum_bid": money(80)},
        ):
            with self.assertRaises(ValueError):
                quote(100, **values)

    def test_verified_filter(self):
        for mode, expected in [
            ("unverified", None),
            ("hammer", 125),
            ("premium_included", 150),
        ]:
            cfg = AuctionConfig(id="test", verified_search_price=mode)
            self.assertEqual(query(EVENT, 1, cfg).max_price, expected)


class DiscoveryTests(unittest.TestCase):
    def test_modes_and_extension(self):
        later = EVENT.model_copy(
            update={
                "id": "two",
                "urn": "WEEKLY:two",
                "ends_at": NOW + timedelta(days=3),
            }
        )
        events = [later, EVENT, EVENT]
        self.assertEqual(select(events, NOW, CFG), [EVENT])
        self.assertEqual(
            select(events, NOW, AuctionConfig(id="x", auction_selection="all_live")),
            [EVENT, later],
        )
        self.assertEqual(
            select(
                events, NOW, AuctionConfig(id="x", auction_selection="closing_soon")
            ),
            [EVENT],
        )
        for values in [
            {"starts_at": NOW + timedelta(hours=1)},
            {"status": "PREVIEW"},
            {"status": "CLOSED"},
            {"ends_at": None},
            {"starts_at": None},
            {"ends_at": NOW},
            {"marketplace": "PREMIER"},
        ]:
            self.assertEqual(select([EVENT.model_copy(update=values)], NOW, CFG), [])
        extended = Auction.model_validate(
            {
                **EVENT.model_dump(),
                "ends_at": NOW,
                "timer": {"window_ends_at": NOW + timedelta(minutes=1)},
            }
        )
        self.assertEqual(select([EVENT, extended], NOW, CFG), [extended])
        self.assertEqual(select([extended], NOW + timedelta(minutes=2), CFG), [])

    def test_terms(self):
        for text, expected in [
            ("Special Illustration Rare", "SIR"),
            ("sir", "SIR"),
            ("sar", "SAR"),
            ("Special Art Rare", "SAR"),
            ("IR", "IR"),
            ("illustration rare", "IR"),
            ("Alt-Art", "ALT ART"),
            ("Full Art", "FULL ART"),
            ("Full-Art", "FULL ART"),
            ("alternate art", "ALT ART"),
            ("Alternative Art", "ALT ART"),
        ]:
            self.assertEqual(match_terms(text, CFG.search_terms), (expected,))
        self.assertFalse(match_terms("SIR Special Illustration Rare fair fire", ["IR"]))
        self.assertFalse(match_terms("sirens IRON", CFG.search_terms))
        self.assertTrue(match_terms("Pikachu #12", ["PIKACHU"]))

    def test_eligibility(self):
        search = query(EVENT, 1, CFG)
        self.assertTrue(
            eligible(WeeklyLot.model_validate(lot(great_price=False)), search)
        )
        for changes in [
            {"grade": 9},
            {"grading_service": "CGC"},
            {"sub_categories": ["Pokémon (Japanese)"]},
            {"marketplace": "FIXED"},
            {"status": "SOLD"},
            {"url": "https://example.com"},
        ]:
            self.assertFalse(eligible(WeeklyLot.model_validate(lot(**changes)), search))

    def test_opt_in_auction_push(self):
        workflows = ROOT / ".github/workflows"
        spec = yaml.safe_load((workflows / "auction-scanner.yml").read_text())
        runner = yaml.safe_load((workflows / "run-job.yml").read_text())
        self.assertEqual(
            spec[True]["push"],
            {
                "branches": ["feature/auction-monitor"],
                "paths": [".github/auction-preview.txt"],
            },
        )
        self.assertIn(
            "github.event_name == 'workflow_dispatch'", spec["jobs"]["scan"]["if"]
        )
        self.assertIn("github.event_name != 'push'", runner["jobs"]["execute"]["if"])
        preview = spec["jobs"]["feature_preview"]
        self.assertIn("refs/heads/feature/auction-monitor", preview["if"])
        guard = runner["jobs"]["branch_preview"]["if"]
        self.assertIn("refs/heads/feature/auction-monitor", guard)
        self.assertIn("inputs.dry_run && inputs.email_preview", guard)
        args = preview["with"]
        self.assertIs(args["dry_run"], True)
        self.assertIs(args["email_preview"], True)
        self.assertEqual(args["config"], "configs/jobs/fanatics-weekly-auctions.yaml")
        raw = yaml.safe_load((ROOT / args["config"]).read_text())
        cfg = Dispatch.model_validate_json(args["auction_inputs"]).apply(raw)
        self.assertEqual(
            (cfg.max_crawlora_requests, cfg.max_details, cfg.max_new_lookups),
            (12, 5, 3),
        )
        self.assertEqual((cfg.max_results, cfg.max_listings), (5, 600))
        self.assertEqual(cfg.maximum_acquisition_cost, D("150.00"))

    def test_manual_auction_after_daily_allowance_exhausted(self):
        env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "CRAWLORA_API_KEY": "test"}
        with tempfile.TemporaryDirectory() as root, ExitStack() as stack:
            stack.enter_context(patch.dict("os.environ", env, clear=True))
            stack.enter_context(
                patch(
                    "automation.core.services.AttemptBudget",
                    side_effect=lambda *a, **kw: AttemptBudget(
                        *a, today=lambda: date(2026, 12, 18), **kw
                    ),
                )
            )
            services = Services(Path(root), stack)
            ledger = JsonStateStore(Path(root) / "_shared")
            ledger.write(
                "crawlora_usage",
                {
                    "month": "2026-12",
                    "day": "2026-12-18",
                    "attempts": 207,
                    "opening_attempts": 111,
                    "detail_attempts": 94,
                },
            )
            cfg = AuctionConfig(id="weekly", max_crawlora_requests=0)
            manual = build_auction(cfg, services, True).client.client
            self.assertIsNone(manual.remaining_requests)
            for _ in range(7):
                manual.reserve_attempt()
            with (
                patch.dict("os.environ", GITHUB_EVENT_NAME="schedule"),
                self.assertRaises(DetailBudgetExceeded),
            ):
                services.fanatics().client.reserve_detail()
            for _ in range(44):
                manual.reserve_detail()
            usage = ledger.read("crawlora_usage")
            self.assertEqual((usage["attempts"], usage["detail_attempts"]), (258, 138))
            with (
                patch.dict("os.environ", GITHUB_EVENT_NAME="push"),
                self.assertRaises(DetailBudgetExceeded),
            ):
                build_auction(CFG, services, True).client.client.reserve_detail()
            ledger.write("crawlora_usage", {**usage, "attempts": 1799})
            manual.reserve_detail()
            for reserve in (manual.reserve_detail, manual.reserve_attempt):
                with self.assertRaisesRegex(BudgetExceeded, "Monthly Crawlora"):
                    reserve()
            self.assertEqual(ledger.read("crawlora_usage")["attempts"], 1800)

    def test_dispatch(self):
        text = (ROOT / ".github/workflows/auction-scanner.yml").read_text()
        spec = yaml.safe_load(text)
        runner = yaml.safe_load((ROOT / ".github/workflows/run-job.yml").read_text())
        arguments = spec["jobs"]["scan"]["with"]
        self.assertLessEqual(
            set(arguments), set(runner[True]["workflow_call"]["inputs"])
        )
        self.assertEqual(arguments["auction_inputs"], "${{ toJSON(inputs) }}")
        self.assertEqual(set(spec[True]), {"workflow_dispatch", "push"})
        self.assertIn(
            "github.ref_name != github.event.repository.default_branch",
            spec["jobs"]["scan"]["with"]["dry_run"],
        )
        raw = yaml.safe_load(
            (ROOT / "configs/jobs/fanatics-weekly-auctions.yaml").read_text()
        )
        args = {
            key: v["default"]
            for key, v in spec[True]["workflow_dispatch"]["inputs"].items()
        }
        self.assertEqual(args["search_terms"].split(","), CFG.search_terms)
        self.assertEqual(raw["search_terms"], CFG.search_terms)
        numbers = {k: v for k, v in args.items() if type(v) is int}
        for inputs in (
            {k: float(v) for k, v in numbers.items()},
            {k: f"{v}.00" for k, v in numbers.items()},
        ):
            cfg = Dispatch.model_validate_json(json.dumps(args | inputs)).apply(raw)
            for key, expected in numbers.items():
                self.assertIs(type(getattr(cfg, key)), int)
                self.assertEqual(getattr(cfg, key), expected)
        for value in (99.5, "99.5", True, "", 101.0, "101.00"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                payload = json.dumps(args | {"max_results": value})
                Dispatch.model_validate_json(payload).apply(raw)
        for key in (
            "max_listings",
            "max_details",
            "max_new_lookups",
        ):
            self.assertEqual(args[key], raw[key])
            self.assertEqual(args[key], getattr(CFG, key))
        self.assertEqual(args["max_crawlora_requests"], 0)
        args.update(
            maximum_acquisition_cost="99.95",
            minimum_markup_percent="25",
            max_new_lookups="0",
            search_terms="ir, SIR",
        )
        with patch.dict("os.environ", AUCTION_INPUTS=json.dumps(args)):
            cfg = resolve_job(raw)[1]
            self.assertEqual(cfg.max_crawlora_requests, 0)
            self.assertEqual(cfg.maximum_acquisition_cost, D("99.95"))
            self.assertEqual(cfg.minimum_markup, D(".25"))
            self.assertEqual(cfg.max_new_lookups, 0)
            self.assertEqual(cfg.search_terms, ["IR", "SIR"])
        for key, value in [
            ("maximum_acquisition_cost", "0"),
            ("maximum_acquisition_cost", "NaN"),
            ("maximum_acquisition_cost", "1.001"),
            ("maximum_acquisition_cost", "-1"),
            ("max_results", 0),
            ("closing_within_hours", -1),
            ("dry_run", "false"),
            ("minimum_markup_percent", -1),
            ("auction_selection", "other"),
            ("search_terms", "IR,,"),
        ]:
            with self.subTest(key=key), self.assertRaises(ValidationError):
                Dispatch.model_validate({**args, key: value}).apply(raw)


class ScanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pages = [[lot(2), lot(1)], [lot(1), lot(3)]]
        self.details = {i: detail(i) for i in range(1, 4)}
        self.calls = []
        self.reserve = Mock()
        self.client = CrawloraClient(
            "mock",
            self.reserve,
            transport=httpx.MockTransport(self.request),
            sleep=Mock(),
        )
        self.addCleanup(self.client.close)
        self.market = Mock()
        self.snapshot = examples()["positive"][0].market.data.model_copy(
            update={"smart_price": D(300), "card": parse_title(TITLE)}
        )
        self.market.lookup.return_value = MarketResult(
            provider="test", data=self.snapshot
        )
        self.mail = Mock()

    def request(self, request):
        self.calls.append(request)
        url = request.url
        if url.path.endswith("/auctions"):
            data = {"auctions": [EVENT.model_dump(mode="json")]}
        elif url.path.endswith("/search"):
            self.assertEqual(url.params["auction_urn"], EVENT.urn)
            self.assertNotIn("great_price", url.params)
            self.assertNotIn("certified_seller", url.params)
            self.assertNotIn("seller_id", url.params)
            page = int(url.params["page"])
            data = {
                "page": page,
                "total": sum(map(len, self.pages)),
                "total_pages": len(self.pages),
                "per_page": len(self.pages[0]),
                "results": self.pages[page - 1],
            }
        else:
            self.assertEqual(url.params["type"], "WEEKLY")
            data = self.details[UUID(url.path.split("/")[-1]).int]
        return httpx.Response(200, json={"code": 200, "data": data})

    def job(self, **values):
        return AuctionJob(
            AuctionConfig(id="test", **values),
            FanaticsClient(self.client),
            self.market,
            self.mail,
            clock=lambda: NOW,
        )

    def test_competition_is_advisory_and_shares_transport(self):
        job = self.job()
        job.market = None
        self.pages = [[lot(1, 50), lot(2, 60)]]
        self.details = {i: detail(i, price) for i, price in [(1, 50), (2, 60)]}
        job.competition = CompetitionService(
            job.client,
            LocalPrivateStore(self.root / "competition"),
            job.cfg.competition,
            "auction",
            dry_run=True,
            clock=lambda: NOW,
        )
        fixed = {
            "page": 1,
            "total": 1,
            "total_pages": 1,
            "per_page": 100,
            "results": [
                lot(
                    3,
                    120,
                    marketplace="FIXED",
                    auction_urn=None,
                    asking_price=money(120),
                    url="https://www.fanaticscollect.com/buy-now/example",
                )
            ],
        }
        original = job.client.search

        def search(query):
            if query.marketplace == "FIXED":
                return SearchResponse.model_validate(fixed)
            return original(query)

        reports = []
        with patch.object(job.client, "search", side_effect=search) as calls:
            job.execute(
                JobContext(
                    "test",
                    JsonStateStore(self.root),
                    logging.getLogger("test"),
                    True,
                    preview_notification=reports.append,
                )
            )
        self.assertEqual(calls.call_count, 2)
        for part in (reports[0].html, reports[0].body):
            self.assertEqual(part.count("Competition-adjusted max hammer $82.63"), 2)
            self.assertIn("Target $72.00", part)
            self.assertIn("Target $86.40", part)
            self.assertIn("$104.16", part)
        self.assertEqual(reports[0].html.count("View auction lot"), 2)

    def test_competition_cannot_extend_bid_freshness(self):
        job = self.job()
        job.market = None
        scan = job.scan()
        self.assertTrue(scan.ranked)
        service = CompetitionService(
            job.client, None, job.cfg.competition, "auction", dry_run=True
        )
        job.clock = lambda: NOW + timedelta(minutes=5)
        job._competition(scan, service)
        self.assertFalse(scan.ranked)
        self.assertTrue(all(row.adjusted_bid is None for row in scan.uncertain))
        self.assertIn("Recheck the stale lot price", render(scan, job.cfg, True).body)
        job._competition(scan, service)
        self.assertEqual(scan.uncertain[0].flags.count("Stale bid · recheck lot"), 1)

    def test_cutoff_delivers_checked_and_unchecked_lots_and_records_usage(self):
        store = JsonStateStore(self.root)
        budget = AttemptBudget(store, 1800, lambda: date(2026, 12, 18))
        self.client.reserve_attempt = budget.reserve
        self.client.reserve_detail = budget.reserve_detail
        context = JobContext("test", store, logging.getLogger("test"), False)
        # Setup took 100 seconds. The first detail finishes at minute 30.
        with (
            patch.dict("os.environ", AUCTION_JOB_STARTED_AT="1000"),
            patch("time.time", return_value=1100),
            patch(
                "time.monotonic",
                side_effect=lambda: 1700 if len(self.calls) >= 4 else 0,
            ),
        ):
            self.job().execute(context)
        self.mail.send.assert_called_once()
        report = self.mail.send.call_args.args[0]
        self.assertIn("Partial", report.subject)
        self.assertIn("30-minute auction scan cutoff reached", report.html)
        self.assertIn("Effective max bid", report.html)
        self.assertIn("Matching lots", report.body)
        self.assertIn("Showing 3 of 3", report.html)
        self.market.lookup.assert_not_called()
        usage = store.read("crawlora_usage")
        self.assertEqual((usage["attempts"], usage["detail_attempts"]), (4, 1))

    def test_cutoff_skips_pacing_wait_and_retry_without_spending(self):
        self.client.min_interval_seconds = 12.5
        self.client.deadline = RequestDeadline(10, "cutoff")
        with patch("time.monotonic", return_value=0):
            self.client.get("auctions")
            with self.assertRaisesRegex(BudgetExceeded, "cutoff"):
                self.client.get("auctions")
        self.client.sleep.assert_not_called()
        self.reserve.assert_called_once()
        self.client.deadline = RequestDeadline(1, "cutoff")
        self.client.min_interval_seconds = 0
        with (
            patch("time.monotonic", return_value=0),
            patch.object(self.client.session, "get", return_value=httpx.Response(503)),
            self.assertRaisesRegex(BudgetExceeded, "cutoff"),
        ):
            self.client.get("auctions")
        self.client.sleep.assert_not_called()
        self.assertEqual(self.reserve.call_count, 2)

    def test_limits_before_market(self):
        self.details[1]["next_minimum_bid"] = money("125.01")
        self.pages[0][0] = lot(2, bid=126)
        self.details[2] = detail(2, bid=126)
        self.details[3]["next_minimum_bid"] = money(125)
        scan = self.job(benchmark="smart_price").scan()
        self.assertEqual((scan.examined, scan.details, scan.evaluated), (4, 3, 1))
        self.market.lookup.assert_called_once()
        self.assertEqual(scan.ranked[0].estimate.effective, 125)
        self.assertEqual(scan.ranked[0].estimate.cost, 150)
        self.market.reset_mock()
        scan = self.job(benchmark="smart_price", additional_costs="0.01").scan()
        self.market.lookup.assert_not_called()
        self.assertFalse(scan.ranked)

    def test_repeated_preview_no_job_state(self):
        reports = []
        context = JobContext(
            "test",
            JsonStateStore(self.root),
            logging.getLogger("test"),
            True,
            preview_notification=reports.append,
        )
        job = self.job()
        job.execute(context)
        job.execute(context)
        self.assertEqual(len(reports), 2)
        self.assertIn("Effective max bid", reports[0].html)
        self.assertIn("$125.00", reports[0].body)
        self.assertIn("References differ", reports[0].html)
        self.assertIn("Next bid unknown", reports[0].html)
        self.assertEqual(reports[0].html.count("View auction lot"), 3)
        self.mail.send.assert_not_called()
        self.assertFalse(list(self.root.rglob("*.json")))
        self.assertIn("Weekly", fixture().html)
        limited = fixture("limited").body
        self.assertIn("prices unverified", limited)
        self.assertIn("Rapidash #189 PSA 10 GEM MINT · $15.00", limited)

    def test_multiple_next_quotes_use_highest_and_cap_prevents_lookups(self):
        self.pages = [[lot(1, next_bid=money(126)), lot(2), lot(3)]]
        self.details[2].update(next_minimum_bid=money(110), minimum_next_bid=money(130))
        self.details[3].update(bid_count=0, current_bid=None, starting_price=money(126))
        scan = self.job().scan()
        self.assertEqual(scan.details, 2)
        self.assertFalse(scan.ranked or scan.uncertain)
        self.market.lookup.assert_not_called()

    def test_markup_then_activity_before_identifier(self):
        self.pages = [[lot(1), lot(2), lot(3)]]
        self.market.lookup.side_effect = [
            MarketResult(
                provider="test",
                data=self.snapshot.model_copy(
                    update={"smart_price": D(price), "daily_volume_7d": D(volume)}
                ),
            )
            for price, volume in [(200, 100), (300, 1), (300, 2)]
        ]
        scan = self.job(benchmark="smart_price").scan()
        self.assertEqual(
            [c.item.listing.id for c in scan.ranked], [lot(n)["id"] for n in (3, 2, 1)]
        )

    def test_real_runs_can_send_same_lot_twice(self):
        context = JobContext(
            "test", JsonStateStore(self.root), logging.getLogger("test")
        )
        job = self.job()
        job.execute(context)
        job.execute(context)
        self.assertEqual(self.mail.send.call_count, 2)
        self.assertFalse(list(self.root.rglob("*.json")))

    def test_caps_and_partial(self):
        scan = self.job(max_listings=1).scan()
        self.assertEqual(scan.examined, 1)
        self.assertIn("Listing limit", scan.partial)
        self.assertIn("Partial", render(scan, CFG).html)
        self.assertEqual(self.job(max_details=1).scan().details, 1)
        self.client.remaining_requests = 3
        scan = self.job().scan()
        self.assertEqual(
            (scan.examined, scan.matched_lots, len(scan.ranked)), (4, 3, 0)
        )
        self.assertEqual(scan.details, 0)
        self.assertIn("Run request limit reached", scan.partial)
        self.assertIn("No live lot checks", render(scan, CFG).html)
        self.client.remaining_requests = 4
        scan = self.job().scan()
        self.assertEqual(len(scan.ranked), 1)
        self.assertTrue(scan.partial)
        self.client.remaining_requests = None
        self.reserve.side_effect = BudgetExceeded()
        self.assertTrue(self.job().scan().partial)

    def test_retry_counts_against_run_cap(self):
        handler = Mock(return_value=httpx.Response(503))
        with CrawloraClient(
            "mock", self.reserve, transport=httpx.MockTransport(handler), sleep=Mock()
        ) as transport:
            transport.remaining_requests = 1
            with self.assertRaises(BudgetExceeded):
                FanaticsClient(transport).auctions()
        handler.assert_called_once()

    def test_ranking_and_uncertainty(self):
        scan = self.job(benchmark="smart_price").scan()
        self.assertEqual(
            [row.item.listing.id for row in scan.ranked],
            [lot(n)["id"] for n in (1, 2, 3)],
        )
        self.market.lookup.return_value = MarketResult(
            provider="test", data=self.snapshot, stale=True
        )
        scan = self.job(benchmark="smart_price").scan()
        self.assertFalse(scan.ranked)
        self.assertEqual(len(scan.uncertain), 3)
        self.market.lookup.return_value = MarketResult(provider="test")
        scan = self.job(benchmark="smart_price").scan()
        self.assertTrue(scan.partial)
        self.assertIsNone(scan.uncertain[0].estimate)
        self.assertEqual(len(self.job(benchmark="ladder").scan().ranked), 3)
        self.details[1]["next_minimum_bid"] = money(110)
        self.assertEqual(len(self.job(benchmark="ladder").scan().ranked), 2)

    def test_auction_ignores_seller_and_optional_vault_metadata(self):
        self.pages = [
            [lot(1, certified_seller=False), lot(2, certified_seller=True), lot(3)]
        ]
        self.details[1].pop("vault_item")
        self.details[2]["vault_item"] = None
        self.details[3]["vault_item"] = {}
        scan = self.job().scan()
        self.assertEqual(len(scan.ranked), 3)
        self.assertEqual(self.market.lookup.call_count, 3)
        self.assertEqual(len(self.calls), 5)
        self.assertTrue(all(row.prices["ladder"] == 150 for row in scan.ranked))

    def test_closed_or_conflicting_without_vault(self):
        self.pages = [[lot(1), lot(2)]]
        self.details[1] = detail(is_closed=True, vault_item=None)
        self.details[2] = detail(2, bid=92, vault_item=None)
        scan = self.job().scan()
        self.assertFalse(scan.ranked)
        self.assertTrue(scan.partial)
        self.market.lookup.assert_not_called()

    def test_private_cache_duplicate_cards_and_new_lookup_limit(self):
        store = LocalPrivateStore(self.root / "private")
        client = Mock()
        client.clock.return_value = NOW
        client.cards.return_value = (
            [
                {
                    "tcgPlayerId": "654483",
                    "name": "Shedinja",
                    "cardNumber": "144/132",
                    "rarity": "Illustration Rare",
                    "setName": "ME01: Mega Evolution",
                    "printingsAvailable": ["Holofoil"],
                    "ebay": {
                        "salesByGrade": {"psa10": {"medianPrice": "250", "count": 3}}
                    },
                }
            ],
            False,
        )
        for limit in (1, 0):
            self.market = TrackerProvider(
                client, store, CFG.pokemon_price_tracker, False
            )
            self.market.remaining_lookups = limit
            scan = self.job(benchmark="median").scan()
            self.assertEqual(len(scan.ranked), 3)
        client.cards.assert_called_once()
        self.assertIsNone(
            self.market.lookup(TITLE.replace("Shedinja", "Pikachu"), NOW).data
        )
        client.cards.assert_called_once()

    def test_acceptance_matrix(self):
        for bid, resale, limit, uncertain in [
            ("100", 180, "125", False),
            ("125", 180, "125", True),
            ("125.01", 200, None, False),
            ("100", 130, None, False),
            ("30", 60, "41.66", False),
            ("40", 240, "125", False),
        ]:
            with self.subTest(bid=bid, resale=resale):
                self.pages = [[lot(1, bid)]]
                self.details[1] = detail(1, bid)
                self.market.reset_mock()
                self.market.lookup.return_value = MarketResult(
                    provider="test",
                    data=self.snapshot.model_copy(update={"smart_price": D(resale)}),
                )
                scan = self.job(benchmark="smart_price").scan()
                self.assertEqual(bool(scan.uncertain), uncertain)
                self.assertEqual(bool(scan.ranked), limit is not None and not uncertain)
                if limit:
                    self.assertEqual(
                        (scan.ranked + scan.uncertain)[0].estimate.effective, D(limit)
                    )
                if bid == "125.01":
                    self.market.lookup.assert_not_called()

    def test_expenses_and_invalid_money(self):
        rules = Economics(
            additional_costs=9 + 2, resale_fee_rate="0.10", resale_costs=3
        )
        result = estimate(D(100), D(180), rules)
        self.assertEqual(
            (result.cost, result.capital, result.net, result.profit),
            (131, D("115.83"), 159, 28),
        )
        for amount in ("NaN", "Infinity", "0", "-1", "1.001"):
            with self.assertRaises(ValueError):
                acquisition(D(amount), rules)
            with self.assertRaises(ValidationError):
                Economics(maximum_acquisition_cost=amount)
        for cents in range(5000, 5100):
            price = D(cents) / 100
            limit = valuation_limit(price, rules)
            at_limit = estimate(limit, price, rules)
            above = estimate(limit + D(".01"), price, rules)
            self.assertLessEqual(at_limit.target, at_limit.net)
            self.assertGreater(above.target, above.net)

    def test_expired_or_unreliable(self):
        self.pages = [[lot()]]
        job = self.job(benchmark="smart_price")
        job.clock = Mock(side_effect=[NOW, NOW, NOW + timedelta(seconds=301)])
        scan = job.scan()
        self.assertFalse(scan.ranked)
        self.assertIsNone(scan.uncertain[0].estimate)
        for change in ({"grade": 9}, {"outlier": True}):
            self.market.lookup.return_value = MarketResult(
                provider="test", data=self.snapshot.model_copy(update=change)
            )
            self.assertIsNone(
                self.job(benchmark="smart_price").scan().uncertain[0].estimate
            )

    def test_malformed_sibling_and_silent_zero(self):
        self.pages = [[{}, lot()]]
        scan = self.job().scan()
        self.assertEqual(len(scan.ranked), 1)
        self.assertIn("Malformed search rows", scan.partial)
        self.pages = [[lot()]]
        self.details[1] = detail(is_closed=True)
        self.job().execute(
            JobContext(
                "test", JsonStateStore(self.root), logging.getLogger("test"), False
            )
        )
        self.mail.send.assert_not_called()

    def test_accounting(self):
        store = LocalPrivateStore(self.root / "private")
        row = {
            "tcgPlayerId": "654483",
            "name": "Shedinja",
            "cardNumber": "144/132",
            "rarity": "Illustration Rare",
            "setName": "ME01: Mega Evolution",
            "printingsAvailable": ["Holofoil"],
            "ebay": {"salesByGrade": {"psa10": {"medianPrice": "250", "count": 3}}},
        }
        payload = {"data": [row], "metadata": {"apiCallsConsumed": {"total": 2}}}
        with httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
        ) as http:
            client = TrackerClient(
                http, "placeholder", DailyBudget(store, 90), lambda: NOW
            )
            self.market = TrackerProvider(
                client, store, CFG.pokemon_price_tracker, True
            )
            with self.assertLogs("test", level="INFO") as logs:
                self.job(benchmark="median").execute(
                    JobContext(
                        "test",
                        JsonStateStore(self.root),
                        logging.getLogger("test"),
                        True,
                    )
                )
            for token in (
                "tracker_reported=2",
                "cache_reuse=2",
                "qualified=3",
                "duplicates=1",
                "daily_remaining=88",
            ):
                self.assertIn(token, " ".join(logs.output))

    def test_shared_reservations(self):
        def reserve(i):
            budget = AttemptBudget(JsonStateStore(self.root), 7)
            try:
                budget.reserve()
            except BudgetExceeded:
                return False
            return True

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(reserve, range(32))), 7)
        workflow = yaml.safe_load((ROOT / ".github/workflows/run-job.yml").read_text())
        self.assertEqual(
            workflow["concurrency"],
            {
                "group": "fanatics-collect-monitoring-state-writer",
                "queue": "max",
                "cancel-in-progress": False,
            },
        )
        for name in ("auction-scanner", "fanatics-monitor"):
            self.assertIn(
                "./.github/workflows/run-job.yml",
                (ROOT / f".github/workflows/{name}.yml").read_text(),
            )

    def test_empty_preview_reports_exclusions_without_extra_requests(self):
        self.pages = [[lot(1, title="Pikachu <b> PSA 10"), lot(2, bid=126)]]
        self.details[2] = detail(2, bid=126)
        job = self.job()
        scan = job.scan()
        preview = render(scan, job.cfg, True)
        self.assertIn("Returned 2 · Evaluated 0", preview.body)
        self.assertIn("No matching title term", preview.html)
        self.assertIn("Over acquisition cap", preview.html)
        self.assertNotIn("Pikachu", preview.html)
        self.assertNotIn("Pikachu", render(scan, job.cfg).html)
        self.assertEqual(len(self.calls), 3)
        self.market.lookup.assert_not_called()

    def test_discovery_before_enrichment_across_2400_rows(self):
        self.pages = [
            [lot(page * 100 + i) for i in range(1, 101)] for page in range(24)
        ]
        self.pages[-1][-1] = lot(2400, 30)
        self.details = {i: detail(i) for i in range(1, 100)}
        self.details[2400] = detail(2400, 30)
        self.client.remaining_requests = CFG.max_crawlora_requests
        scan = self.job().scan()
        self.assertEqual(
            (scan.examined, scan.matched_lots, scan.details), (2400, 2400, 100)
        )
        self.assertEqual(
            [int(r.url.params["page"]) for r in self.calls[1:25]], list(range(1, 25))
        )
        self.assertTrue(self.calls[25].url.path.endswith(lot(2400)["id"]))
        self.assertEqual(len(self.calls), 125)
        self.assertEqual(len(scan.ranked), 100)
        self.assertIn("Detail limit", scan.partial)
        self.assertNotIn("Pagination limit", scan.partial)

    def test_discovery_only_still_paginates(self):
        scan = self.job(max_details=0).scan()
        self.assertEqual(
            (scan.examined, scan.duplicates, scan.matched_lots, scan.details),
            (4, 1, 3, 0),
        )
        self.assertEqual(len(self.calls), 3)
        self.market.lookup.assert_not_called()

    def test_compact_weekly_event_must_still_match(self):
        self.pages = [[lot()]]
        event = self.details[1]["auction"]
        event.pop("urn")
        event.pop("marketplace")
        event["type"] = "CollectWeeklyAuction"
        self.assertEqual(len(self.job().scan().ranked), 1)
        event["id"] = "another"
        self.assertFalse(self.job().scan().ranked)
        self.market.lookup.assert_called_once()

    def test_rate_limited_preview_preserves_search_matches(self):
        rows = [lot(n, title="Unrelated PSA 10") for n in range(1000, 1455)]
        rows += [lot(n, bid=20 + n, title=TITLE + " <Rare>") for n in range(1, 57)]
        self.pages = [rows[i : i + 100] for i in range(0, len(rows), 100)]
        self.details[1] = detail(1, 21)
        del self.details[1]["auction"]["status"]
        self.details[2] = detail(2, 25)

        def limited(request):
            if request.url.path.endswith(lot(3)["id"]):
                return httpx.Response(429)
            return self.request(request)

        with CrawloraClient(
            "mock", self.reserve, transport=httpx.MockTransport(limited), sleep=Mock()
        ) as client:
            client.min_interval_seconds = 12.5
            self.client = client
            job = self.job(max_results=5)
            scan = job.scan()
            self.assertEqual(
                (scan.examined, scan.matched_lots, scan.details, scan.evaluated),
                (511, 56, 3, 0),
            )
            self.assertEqual(client.attempts, 10)
            self.assertEqual(client.sleep.call_count, 9)
            report = render(scan, job.cfg, True)
            for phrase in (
                "Crawlora rate limit reached",
                "auction.status",
                "Search and detail disagree",
                "$23.00",
                "&lt;Rare&gt;",
            ):
                self.assertIn(phrase, report.html)
            self.assertNotIn("Unrelated", report.html)
            self.assertEqual(report.html.count("View lot"), 5)
            self.assertIn("Matching lots", render(scan, job.cfg).html)
            self.market.lookup.assert_not_called()

    def test_live_fallback_without_detail_or_market_price(self):
        self.pages = [[lot(1, current_price=None)]]
        self.details[1] = detail(current_bid=None)
        context = JobContext(
            "test", JsonStateStore(self.root), logging.getLogger("test"), False
        )
        self.job(benchmark="smart_price").execute(context)
        report = self.mail.send.call_args.args[0]
        self.assertIn("Matching lots", report.html)
        self.assertIn("Unknown", report.body)
        self.assertIn(lot(1)["url"], report.body)
        self.assertNotIn("Potential profit", report.html)
        self.details[1] = detail()
        self.pages = [[lot()]]
        self.market.lookup.return_value = MarketResult(provider="test")
        self.job(benchmark="smart_price").execute(context)
        self.assertEqual(self.mail.send.call_count, 2)
        self.assertIn(
            "Primary price unavailable", self.mail.send.call_args.args[0].body
        )

    def test_mixed_report_fills_slots_without_duplicates(self):
        cfg = AuctionConfig(id="test", max_details=1, max_results=2)
        scan = self.job(max_details=1, max_results=2).scan()
        for preview in (True, False):
            report = render(scan, cfg, preview)
            self.assertIn("Showing 2 of 3", report.body)
            self.assertLess(
                report.body.index("Ranked opportunities"),
                report.body.index("Matching lots"),
            )
            self.assertEqual(report.html.count("Compare Buy Now listings"), 2)
            self.assertEqual(report.body.count("Compare Buy Now listings"), 2)
            self.assertEqual(report.body.count("/weekly/"), 2)
            self.assertEqual(report.body.count(lot(2)["url"]), 1)

    def test_search_interruption_preserves_first_page(self):
        self.client.remaining_requests = 2
        scan = self.job().scan()
        self.assertEqual(len(scan.unchecked), 2)
        self.assertEqual(scan.details, 0)
        self.market.lookup.assert_not_called()

    def test_unverified_excludes_confirmed_failures(self):
        self.details[1]["current_bid"] = None
        self.details[2]["is_closed"] = True
        self.details[3]["next_bid"] = money("125.01")
        self.details[3]["status"] = "UNKNOWN"
        scan = self.job().scan()
        self.assertEqual([row.id for row in scan.unchecked], [lot(1)["id"]])
        self.assertEqual(scan.excluded_budget, 1)
        self.market.lookup.assert_not_called()

    def test_full_photo_digest_and_unfamiliar_status(self):
        lots = [
            lot(
                n,
                image_primary="https://unsafe.invalid/x",
                image_secondary=f"https://cdn-vault.fanaticscollect.com/{n}.jpg?secret=abc",
            )
            for n in range(1, 45)
        ]
        self.pages = [lots]
        self.details = {n: detail(n, status="STATUS_OTHER") for n in range(1, 11)}
        scan = self.job(max_details=10).scan()
        self.assertEqual(
            (scan.evaluated, scan.enriched, len(scan.uncertain), len(scan.unchecked)),
            (10, 10, 10, 34),
        )
        self.assertFalse(scan.ranked)
        for dry_run in (True, False):
            report = render(scan, CFG, dry_run)
            self.assertIn("Showing 44 of 44", report.html)
            self.assertEqual(report.html.count("<img "), 44)
            self.assertEqual(report.html.count("View lot"), 34)
            self.assertEqual(report.html.count("View auction lot"), 10)
            self.assertEqual(report.html.count("Effective max bid"), 10)
            self.assertIn("Smart price $300.00", report.body)
            self.assertIn("Verify lot status", report.html)
            self.assertNotIn("Potential profit", report.html)
            self.assertNotIn("unsafe.invalid", report.html)
            self.assertNotIn("secret=abc", report.html)

    def test_ambiguous_or_closed_status_never_triggers_market_lookup(self):
        self.details[1].update(status="STATUS_OTHER", is_closed=None)
        self.details[2].update(status="STATUS_CANCELLED")
        self.details[3].update(status="STATUS_OTHER", is_closed=True)
        scan = self.job().scan()
        self.market.lookup.assert_not_called()
        self.assertEqual([lot.id for lot in scan.unchecked], [lot(1)["id"]])

    def test_five_lot_preview_uses_detail_photos_and_full_financials(self):
        self.pages = [[lot(n) for n in range(1, 45)]]
        self.details = {
            n: detail(
                n,
                images=[
                    None,
                    {
                        "small": "https://untrusted.invalid/photo.jpg",
                        "medium": f"https://cdn-vault.fanaticscollect.com/front-{n}.jpg?secret=1",
                    },
                    {"small": "https://cdn-vault.fanaticscollect.com/back.jpg"},
                ],
            )
            for n in range(1, 6)
        }
        job = self.job(max_results=5, max_details=5)
        scan = job.scan()
        report = render(scan, job.cfg, True)
        self.assertEqual((scan.reportable, scan.details, len(self.calls)), (44, 5, 7))
        self.assertIn("Showing 5 of 44", report.html)
        self.assertEqual(report.html.count('width="76"'), 5)
        self.assertEqual(report.html.count("Effective max bid"), 5)
        self.assertEqual(report.html.count("cdn-vault.fanaticscollect.com/front-"), 5)
        self.assertNotIn("back.jpg", report.html)
        self.assertNotIn("secret=1", report.html)
        self.assertNotIn("untrusted.invalid", report.html)

    def test_photo_survives_failed_enrichment(self):
        self.pages = [
            [
                lot(1),
                lot(2, image_primary="https://images.fanaticscollect.com/search.jpg"),
            ]
        ]
        self.details[1].update(
            current_bid=None,
            images=[{"thumbnail": "https://images.fanaticscollect.com/front.jpg"}],
        )
        self.details[2].update(images=[{"small": {}}, None])
        scan = self.job().scan()
        report = render(scan, CFG, True)
        self.assertIn("front.jpg", report.html)
        self.assertIn("search.jpg", report.html)
        self.assertEqual(len(self.calls), 4)

    def test_ribombee_catalog_and_ladder_fallback(self):
        title = "2025 Pokemon Scarlet & Violet Journey Together IR Lillie's Ribombee #164 PSA 10 GEM MINT"
        self.pages = [[lot(1, 27, title=title)]]
        self.details[1] = detail(
            1,
            27,
            status="STATUS_OTHER",
            card_ladder={"estimated_value": money("91.35")},
        )
        self.market.lookup.return_value = MarketResult(provider="test")
        scan = self.job(benchmark="smart_price").scan()
        self.assertFalse(scan.ranked)
        self.assertEqual(scan.uncertain[0].effective_bid, D("63.43"))
        self.assertIsNone(scan.uncertain[0].estimate)
        for preview in (True, False):
            report = render(
                scan, CFG.model_copy(update={"benchmark": "smart_price"}), preview
            )
            self.assertIn("https://images.pokemontcg.io/sv9/164.png", report.html)
            self.assertIn("Catalog art", report.html)
            for part in (report.body, report.html):
                self.assertIn("Card Ladder fallback", part)
                self.assertIn("$63.43", part)
                self.assertIn("Verify lot status", part)
                self.assertNotIn("Potential profit", part)
        self.assertEqual(len(self.calls), 3)
        self.details[1]["card_ladder"] = None
        self.assertIsNone(
            self.job(benchmark="smart_price").scan().uncertain[0].effective_bid
        )

    def test_bid_source_precedence_and_cap(self):
        self.pages = [[lot()]]
        self.details[1]["card_ladder"] = {"estimated_value": money(800)}
        self.market.lookup.return_value = MarketResult(
            provider="test",
            data=self.snapshot.model_copy(update={"smart_price": D(150)}),
        )
        row = self.job(benchmark="smart_price").scan().ranked[0]
        self.assertEqual(
            (row.bid_source, row.effective_bid), ("smart_price", D("104.16"))
        )
        self.market.lookup.return_value = MarketResult(
            provider="test", data=self.snapshot, stale=True
        )
        row = self.job(benchmark="smart_price", additional_costs=6).scan().uncertain[0]
        self.assertEqual((row.bid_source, row.effective_bid), ("ladder", D("550.55")))

    def test_auction_uses_catalog_front_instead_of_secondary_photos(self):
        back = "https://images.fanaticscollect.com/back.jpg"
        self.pages = [
            [
                lot(
                    1,
                    title="2026 Pokemon Ascended Heroes #226/217 Psyduck Illustration Rare PSA 10",
                    image_secondary=back,
                ),
                lot(
                    2,
                    title="2025 Pokemon Mega Evolution Phantasmal Flames IR Mega Diancie Ex #41 PSA 10",
                    image_secondary=back,
                ),
            ]
        ]
        self.details[1]["images"] = [
            {"small": "https://unsafe.invalid/front.jpg"},
            {"small": back},
        ]
        self.details[2]["images"] = [{"side": "back", "small": back}]
        for limit in (0, 2):
            report = render(self.job(max_details=limit).scan(), CFG)
            self.assertNotIn("back.jpg", report.html)
            self.assertIn(
                "https://assets.tcgdex.net/en/me/me02.5/226/low.png", report.html
            )
            self.assertIn(
                "https://assets.tcgdex.net/en/me/me02/041/low.png", report.html
            )

    def test_catalog_safety_and_photo_precedence(self):
        from automation.jobs.auction.art import catalog_art

        self.assertIsNone(catalog_art(TITLE.replace("#144", "#144/999")))
        self.assertIsNone(catalog_art(TITLE.replace("Mega Evolution", "Unknown Set")))
        self.assertIsNone(catalog_art(TITLE.replace("#144", "#999")))
        self.pages = [
            [lot(image_primary="https://images.fanaticscollect.com/card.jpg")]
        ]
        report = render(self.job().scan(), CFG)
        self.assertIn("images.fanaticscollect.com/card.jpg", report.html)
        self.assertNotIn("Catalog art", report.html)

    def test_palkia_display_ignores_budget_but_eligibility_does_not(self):
        self.pages = [[lot(1, 27)]]
        self.details[1] = detail(
            1, 27, status="STATUS_OTHER", card_ladder={"estimated_value": money(240)}
        )
        self.market.lookup.return_value = MarketResult(provider="test")
        for budget in (60, 150, 300):
            job = self.job(maximum_acquisition_cost=budget)
            scan = job.scan()
            self.assertEqual(scan.uncertain[0].effective_bid, D("166.66"))
            report = render(scan, job.cfg, True)
            self.assertIn("Effective max bid $166.66", report.body)
            self.assertIn(f"Budget ceiling ${budget // 6 * 5}.00", report.html)
            self.assertIn("Bid basis · Card Ladder", report.html)
            self.assertIn("Verify lot status", report.html)
        self.market.reset_mock()
        self.details[1]["next_bid"] = money("125.01")
        self.assertEqual(self.job().scan().reportable, 0)
        self.market.lookup.assert_not_called()

    def test_primary_display_and_room_use_valuation(self):
        self.pages = [[lot()]]
        scan = self.job(benchmark="smart_price").scan()
        row = scan.ranked[0]
        self.assertEqual(row.estimate.effective, 125)
        self.assertEqual(row.effective_bid, D("208.33"))
        report = render(scan, CFG)
        self.assertIn("Effective max bid $208.33", report.body)
        self.assertIn("Room to markup limit $108.33", report.html)

    def test_production_ladder_coverage_and_tracker_priority(self):
        self.assertEqual(
            (
                CFG.benchmark,
                CFG.max_crawlora_requests,
                CFG.max_details,
                CFG.max_new_lookups,
            ),
            ("ladder", 125, 100, 5),
        )
        rows = [lot(i, title="Unrelated PSA 10") for i in range(1000, 1467)]
        rows += [lot(i, title=TITLE.replace("#144", f"#{i}")) for i in range(1, 45)]
        self.pages = [rows[i : i + 100] for i in range(0, len(rows), 100)]
        self.details = {
            i: detail(i, card_ladder={"estimated_value": money(150 + i)})
            for i in range(1, 45)
        }
        client = Mock()
        client.cards.return_value = ([], False)
        store = LocalPrivateStore(self.root / "private")
        self.market = TrackerProvider(client, store, CFG.pokemon_price_tracker, False)
        self.market.remaining_lookups = CFG.max_new_lookups
        job = self.job()
        job.ladder = LadderCache(store)
        scan = job.scan()
        self.assertEqual(
            (scan.examined, scan.details, len(scan.ranked), len(scan.ladder_prices)),
            (511, 44, 44, 44),
        )
        self.assertEqual(len(self.calls), 51)
        self.assertEqual(
            [c.args[0].split("#")[-1] for c in client.cards.call_args_list],
            ["44", "43", "42", "41", "40"],
        )
        self.assertEqual(scan.ranked[0].bid_source, "ladder")
        self.assertEqual(render(scan, job.cfg).body.count("Card Ladder $"), 44)
        self.assertEqual(
            LadderCache(store).read(TITLE.replace("#144", "#44"), NOW), 194
        )

    def test_ladder_cache_reuse_on_missing_price_only(self):
        store = LocalPrivateStore(self.root / "private")
        cache = LadderCache(store)
        cache.record(TITLE, D(220), NOW - timedelta(hours=23))
        cache.flush(NOW)
        self.pages = [[lot(2)]]
        self.details[2]["card_ladder"] = None
        job = self.job()
        job.ladder = LadderCache(store)
        scan = job.scan()
        self.assertEqual(scan.ranked[0].prices["ladder"], 220)
        self.assertIn("Card Ladder · cached", render(scan, job.cfg).html)
        self.assertEqual(scan.details, 1)
        self.assertEqual(scan.ranked[0].bids.current, 100)
        self.details[2] = detail(2)
        job.ladder = LadderCache(store, dry_run=True)
        self.assertEqual(job.scan().ranked[0].prices["ladder"], 150)
        self.assertEqual(LadderCache(store).read(TITLE, NOW), 220)
        self.assertIsNone(LadderCache(store).read(TITLE, NOW + timedelta(hours=1)))
        self.assertIsNone(LadderCache(store).read(TITLE.replace(" IR ", " SIR "), NOW))
        self.assertIsNone(LadderCache(store).read(TITLE.replace("10", "9"), NOW))

    def test_partial_results_keep_ladder_without_unverified_bid(self):
        store = LocalPrivateStore(self.root / "private")
        cache = LadderCache(store)
        cache.record(TITLE, D(220), NOW)
        cache.flush(NOW)
        job = self.job(max_details=0)
        job.ladder = LadderCache(store)
        scan = job.scan()
        self.assertEqual(len(scan.cached_ladder), 3)
        report = render(scan, job.cfg)
        self.assertIn("Card Ladder · cached $220.00", report.html)
        self.assertNotIn("Effective max bid", report.html)
        self.market.lookup.assert_not_called()

    def test_later_copy_supplies_missing_ladder_price(self):
        self.pages = [[lot(1, 20), lot(2, 25)]]
        self.details[1] = detail(1, 20, card_ladder=None)
        self.details[2] = detail(2, 25)
        scan = self.job().scan()
        self.assertEqual(scan.cached_ladder, {lot(1)["id"]})
        self.assertEqual(len(scan.ranked), 2)
        self.assertEqual(scan.ranked[0].prices["ladder"], 150)
        self.assertEqual(scan.ranked[0].bids.current, 20)

    def test_stale_hammer_preserves_valuation_ceiling_for_unconfirmed_lots(self):
        self.pages = [[lot(1, 31), lot(2, 60)]]
        self.details = {
            i: detail(
                i,
                bid,
                status="STATUS_OTHER",
                card_ladder={"estimated_value": money(price)},
            )
            for i, bid, price in [(1, 31, "51.20"), (2, 60, "98.10")]
        }
        job = self.job()
        job.clock = Mock(side_effect=[NOW, NOW, NOW, NOW + timedelta(minutes=5)])
        scan = job.scan()
        self.assertFalse(scan.ranked)
        self.assertEqual(
            [row.effective_bid for row in scan.uncertain], [D("35.55"), D("68.12")]
        )
        report = render(scan, job.cfg)
        for amount in ("35.55", "68.12"):
            self.assertIn(f"Effective max bid ${amount}", report.body)
            self.assertIn(f">${amount}</b>", report.html)
        self.assertEqual(report.html.count("Stale bid · recheck lot"), 2)
        self.assertNotIn("Potential profit", report.html)

    def test_long_scan_keeps_card_ladder_after_bid_expiration(self):
        self.pages = [[lot(i) for i in range(1, 45)]]
        self.details = {i: detail(i) for i in range(1, 45)}
        job = self.job()
        job.clock = Mock(
            side_effect=[NOW]
            + [NOW + timedelta(seconds=12.5 * i) for i in range(2, 47)]
        )
        scan = job.scan()
        self.assertEqual(scan.reportable, 44)
        self.assertIn("Stale bids", scan.partial)
        self.assertTrue(scan.ranked and scan.uncertain)
        self.assertTrue(all(row.estimate is None for row in scan.uncertain))
        report = render(scan, job.cfg)
        self.assertEqual(report.body.count("Card Ladder $150.00"), 44)
        self.assertEqual(report.body.count("Effective max bid $104.16"), 44)
        for label in ("Hammer", "Est. all-in", "Effective max bid"):
            self.assertEqual(report.html.count(f"{label}<br>"), 44)
        self.assertEqual(report.html.count("View auction lot"), 44)
        self.assertEqual(report.html.count("View Recent eBay Sales"), 44)
        self.assertEqual(report.body.count("View Recent eBay Sales"), 44)
