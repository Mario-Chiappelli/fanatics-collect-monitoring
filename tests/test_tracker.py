import base64
import json
import logging
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from pydantic import ValidationError
from test_automation import config, sample_listing

from automation.clients.crawlora.fanatics.client import SearchBatch
from automation.clients.crawlora.fanatics.models import ListingDetail
from automation.clients.pokemon_price_tracker.budget import DailyBudget
from automation.clients.pokemon_price_tracker.cache import key_for
from automation.clients.pokemon_price_tracker.client import TrackerClient
from automation.clients.pokemon_price_tracker.config import TrackerConfig
from automation.clients.pokemon_price_tracker.identity import parse_title, resolve
from automation.clients.pokemon_price_tracker.normalize import normalize_grade
from automation.clients.pokemon_price_tracker.provider import TrackerProvider
from automation.core.context import JobContext
from automation.core.services import Services
from automation.jobs.fanatics.deal_monitor import DealMonitorJob
from automation.jobs.fanatics.formatter import market_lines
from automation.storage.json_store import JsonStateStore
from automation.storage.private import LocalPrivateStore, PrivateRepoStore

NOW = datetime(2026, 12, 16, 1, tzinfo=UTC)
TITLE = "2025 Pokemon Mega Evolution IR Shedinja #144 PSA 10 GEM MINT"
GRADE = json.loads((Path(__file__).parent / "fixtures/drakloak_grade.json").read_text())


def card(**changes):
    return {
        "tcgPlayerId": "654483",
        "name": "Shedinja - 144/132",
        "cardNumber": "0144/132",
        "setName": "ME01: Mega Evolution",
        "language": "english",
        "rarity": "Illustration Rare",
        "printingsAvailable": ["Holofoil"],
        "ebay": {"salesByGrade": {"psa10": {"count": 3, "medianPrice": "41.2345"}}},
        "unrelated": "PRIVATE-RAW",
        **changes,
    }


def response(rows=None, meta=None, headers=None):
    return httpx.Response(
        200,
        json={
            "data": [card()] if rows is None else rows,
            "metadata": meta or {},
        },
        headers=headers,
    )


class ParsingTests(unittest.TestCase):
    def test_identity(self):
        identity = parse_title(TITLE)
        self.assertEqual(
            identity,
            parse_title(
                "2025 Pokémon Mega Evolution #0144 Shedinja Illustration Rare PSA 10"
            ),
        )
        self.assertEqual(
            resolve(identity, [card(name="Unknown"), card()], None)["tcgPlayerId"],
            "654483",
        )
        self.assertIsNone(resolve(identity, [card(), card(tcgPlayerId="2")], None))
        self.assertIsNone(resolve(identity, [card()], "2"))
        for changes in (
            {"name": "Shedinja ex"},
            {"setName": "Wrong"},
            {"cardNumber": "145"},
            {"language": "Japanese"},
            {"rarity": "Special Illustration Rare"},
            {"printing": "Reverse Holofoil"},
            {"tcgPlayerId": None},
            {"printingsAvailable": ["Holofoil", "Normal"]},
            {"cardNumber": "144/133"},
        ):
            with self.subTest(changes=changes):
                self.assertIsNone(resolve(identity, [card(**changes)], None))
        for title in (
            "Unknown",
            TITLE.replace("10", "9"),
            TITLE.replace("PSA", "CGC"),
            TITLE.replace("Pokemon", "Pokemon Japanese"),
        ):
            self.assertIsNone(parse_title(title))

    def test_drakloak_grade(self):
        identity = parse_title(
            "2026 Pokemon Mega Evolution Ascended Heroes IR Drakloak #248/217 PSA 10"
        )
        row = card(
            name="Drakloak",
            setName="ME: Ascended Heroes",
            cardNumber="248/217",
            ebay={
                "salesByGrade": {"psa10": GRADE},
                "salesVelocity": {"weeklyAverage": 100},
                "smartPriceOutlierByGrade": {"psa10": True},
            },
        )
        snapshot = normalize_grade(row, identity, NOW)
        self.assertEqual(snapshot.count, 83)
        self.assertEqual(snapshot.sources, {"ebay": 76, "fanatics": 7})
        self.assertEqual(snapshot.median, 42)
        self.assertEqual(snapshot.median_7d, 38)
        self.assertEqual(snapshot.smart_price, 39)
        self.assertTrue(snapshot.outlier)
        self.assertEqual(snapshot.method, "14day_filtered_weighted")
        self.assertEqual(snapshot.window_days, 14)
        self.assertEqual(snapshot.last_sale.tzinfo.utcoffset(None), timedelta(0))
        self.assertEqual(snapshot.retrieved_at, NOW)

    def test_null_and_missing(self):
        for payload in [
            None,
            {},
            {"psa9": GRADE},
            {"psa10": None},
            {"psa10": {"count": None}},
        ]:
            self.assertIsNone(
                normalize_grade(
                    card(ebay={"salesByGrade": payload}), parse_title(TITLE), NOW
                )
            )
        snapshot = normalize_grade(
            card(
                ebay={
                    "salesByGrade": {
                        "psa10": {
                            "count": 0,
                            "smartMarketPrice": None,
                            "salesBySource": {"ebay": None},
                        }
                    }
                }
            ),
            parse_title(TITLE),
            NOW,
        )
        self.assertEqual(snapshot.count, 0)
        self.assertIsNone(snapshot.median_7d)
        self.assertIsNone(snapshot.daily_volume_7d)
        self.assertIsNone(snapshot.sources)

    def test_services_missing_settings_and_disabled(self):
        with (
            patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=True),
            ExitStack() as stack,
        ):
            services = Services(Path("data"), stack)
            self.assertIsNone(services.tracker(TrackerConfig(), False))
            unavailable = services.tracker(TrackerConfig(enabled=True), False)
            self.assertIsNone(unavailable.lookup(TITLE, NOW).data)
            os.environ["POKEMON_PRICE_TRACKER_API_KEY"] = "test"
            self.assertIsNone(
                services.tracker(TrackerConfig(enabled=True), True)
                .lookup(TITLE, NOW)
                .data
            )

    def test_configuration(self):
        self.assertFalse(TrackerConfig().enabled)
        self.assertTrue(TrackerConfig(enabled=True).enabled)
        for invalid in (
            {"daily_credit_budget": -1},
            {"market_data_cache_ttl_hours": 0},
            {"request_timeout_seconds": 0},
            {"search_result_limit": 6},
        ):
            with self.assertRaises(ValidationError):
                TrackerConfig(**invalid)


class TrackerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = LocalPrivateStore(self.root / "private")
        self.now = NOW
        self.handler = Mock(return_value=response())
        self.settings = TrackerConfig(enabled=True)
        http = httpx.Client(transport=httpx.MockTransport(self.handler))
        self.addCleanup(http.close)
        self.http = http

    def provider(self, dry=False):
        budget = DailyBudget(self.store, self.settings.daily_credit_budget)
        client = TrackerClient(self.http, "secret-api-key", budget, lambda: self.now)
        return TrackerProvider(client, self.store, self.settings, dry)

    def lookup(self):
        return self.provider().lookup(TITLE, self.now)

    def test_packaging_and_full_art_searches(self):
        cases = [
            (
                "2026 Pokemon Mega Promo First Partner Illustration S1 Full Art Popplio #45",
                "Mega Evolution Promo Popplio #45",
                "ME: Mega Evolution Promo",
                "Popplio",
                "045",
                "Promo",
                "684469",
            ),
            (
                "2025 Pokemon Mega Evolution Phantasmal Flames Full Art Dawn #118",
                "Phantasmal Flames Dawn #118",
                "ME02: Phantasmal Flames",
                "Dawn",
                "118/094",
                "Ultra Rare",
                "662149",
            ),
            (
                "2026 Pokemon Mega Evolution Promo Box Mega Emboar Ex #35",
                "Mega Evolution Promo Mega Emboar Ex #35",
                "ME: Mega Evolution Promo",
                "Mega Emboar ex",
                "035",
                "Promo",
                "692119",
            ),
        ]
        for title, query, expansion, name, number, rarity, product in cases:
            with self.subTest(title=title):
                row = card(
                    setName=expansion,
                    name=f"{name} - {number}",
                    cardNumber=number,
                    rarity=rarity,
                    tcgPlayerId=product,
                )
                self.handler.reset_mock()
                self.handler.return_value = response([row])
                result = self.provider().lookup(title + " PSA 10 GEM MINT", NOW)
                self.handler.assert_called_once()
                self.assertEqual(
                    self.handler.call_args.args[0].url.params["search"], query
                )
                self.assertEqual(result.data.tcgplayer_id, product)
                self.assertEqual(result.data.card.name, name.lower())
                self.assertEqual(result.data.median, Decimal("41.2345"))

    def test_full_art_conflicting_set_or_rarity(self):
        title = "2025 Pokemon Scarlet & Violet Perfect Order Full Art Empoleon EX #114 PSA 10 GEM MINT"
        identity = parse_title(title)
        self.assertEqual(identity.set_name, "perfect order")
        self.assertEqual(identity.name, "empoleon ex")
        self.assertEqual(identity.number, "114")
        row = card(
            name="Empoleon ex - 114/094",
            cardNumber="114/094",
            setName="ME02: Phantasmal Flames",
            rarity="Ultra Rare",
        )
        self.assertIsNone(resolve(identity, [row], None))
        corrected = parse_title(
            title.replace("Scarlet & Violet Perfect Order", "Phantasmal Flames")
        )
        self.assertIsNotNone(resolve(corrected, [row], None))
        for rarity in ("Special Illustration Rare", "Promo", "Double Rare"):
            self.assertIsNone(resolve(corrected, [dict(row, rarity=rarity)], None))

    def test_diancie_without_rarity(self):
        title = "2025 Pokemon Mega Evolution Phantasmal Flames Mega Diancie Ex #41 PSA 10 GEM MINT"
        row = {
            "tcgPlayerId": "660379",
            "setName": "ME02: Phantasmal Flames",
            "name": "Mega Diancie ex",
            "cardNumber": "041/094",
            "rarity": "Double Rare",
            "printingsAvailable": ["Holofoil"],
            "prices": {"market": 0.56, "primaryPrinting": "Holofoil"},
        }
        identity = parse_title(title)
        self.assertEqual(resolve(identity, [row], None), row)
        for changes in (
            {"name": "Diancie ex"},
            {"setName": "Mega Evolution"},
            {"cardNumber": "042/094"},
            {"printingsAvailable": ["Normal", "Holofoil"]},
            {"prices": {}, "printingsAvailable": []},
        ):
            with self.subTest(changes=changes):
                self.assertIsNone(resolve(identity, [dict(row, **changes)], None))
        self.handler.return_value = response([row])
        self.assertIsNone(self.provider(dry=True).lookup(title, NOW).data)
        params = self.handler.call_args.args[0].url.params
        self.assertEqual(params["search"], "Phantasmal Flames Mega Diancie Ex #41")
        self.assertEqual(params["includeEbay"], "true")
        self.handler.assert_called_once()

        row["ebay"] = {"salesByGrade": {"psa10": {"medianPrice": "32.50"}}}
        self.handler.return_value = response([row])
        result = self.provider().lookup(title, NOW)
        self.assertEqual(result.data.median, Decimal("32.50"))
        self.assertEqual(self.provider().lookup(title, NOW), result)
        self.assertEqual(self.handler.call_count, 2)

    def test_request_cache_refresh_and_invalidation(self):
        provider = self.provider()
        result = provider.lookup(TITLE, self.now)
        self.assertEqual(result.data.median, Decimal("41.2345"))
        self.assertEqual(provider.lookup(TITLE, self.now), result)
        self.assertEqual(
            provider.lookup(TITLE.replace("#144", "#0144/132"), self.now), result
        )
        self.assertEqual(self.lookup(), result)
        self.handler.assert_called_once()
        request = self.handler.call_args.args[0]
        self.assertEqual(request.headers["Authorization"], "Bearer secret-api-key")
        self.assertEqual(request.url.path, "/api/v2/cards")
        self.assertEqual(
            dict(request.url.params),
            {
                "search": "Mega Evolution Shedinja #144",
                "language": "english",
                "limit": "1",
                "includeEbay": "true",
            },
        )
        self.now += timedelta(hours=24)
        self.handler.return_value = response(card())
        self.assertIsNotNone(self.lookup().data)
        self.assertEqual(
            dict(self.handler.call_args.args[0].url.params),
            {"tcgPlayerId": "654483", "includeEbay": "true", "limit": "1"},
        )
        with self.store.transaction("identities") as mappings:
            del mappings[key_for(parse_title(TITLE))]
        self.lookup()
        self.assertIn("search", self.handler.call_args.args[0].url.params)
        for path in self.root.rglob("*.json"):
            self.assertNotIn("PRIVATE-RAW", path.read_text())
            self.assertNotIn("secret-api-key", path.read_text())

    def test_ambiguous_bounded_and_no_permanent_negative_cache(self):
        self.settings.search_result_limit = 3
        self.handler.side_effect = [
            response(meta={"hasMore": True}),
            response([card(), card(tcgPlayerId="4")]),
            response([card(name="Other")]),
            response(),
        ]
        provider = self.provider()
        for _ in range(2):
            self.assertIsNone(provider.lookup(TITLE, self.now).data)
        self.assertIsNone(self.lookup().data)
        self.assertIsNotNone(self.lookup().data)
        self.assertEqual(
            [c.args[0].url.params["limit"] for c in self.handler.call_args_list],
            ["1", "3", "1", "1"],
        )
        self.assertEqual(self.store.read("credits")["spent"], 12)

    def test_cached_snapshot_during_exhaustion(self):
        self.lookup()
        self.settings.market_data_cache_ttl_hours = 2
        self.settings.daily_credit_budget = 2
        self.now += timedelta(hours=2)
        stale = self.lookup()
        self.assertTrue(stale.stale)
        self.assertEqual(stale.data.median, Decimal("41.2345"))
        self.handler.assert_called_once()

    def test_contradiction_invalidates_id(self):
        self.lookup()
        self.now += timedelta(days=2)
        self.handler.return_value = response(card(tcgPlayerId="4"))
        self.assertIsNone(self.lookup().data)
        self.assertEqual(self.store.read("identities"), {})
        self.assertEqual(self.lookup().data.tcgplayer_id, "4")

    def test_budget_reconciliation_and_midnight(self):
        self.settings.daily_credit_budget = 5
        self.handler.side_effect = [
            response(meta={"apiCallsConsumed": {"total": 3}}),
            response(
                headers={
                    "X-API-Calls-Consumed": "2",
                    "X-RateLimit-Daily-Remaining": "0",
                }
            ),
            response(),
        ]
        self.provider(True).lookup(TITLE, self.now)
        self.assertEqual(self.store.read("credits")["spent"], 3)
        self.provider(True).lookup(TITLE, self.now)
        self.assertEqual(self.store.read("credits")["spent"], 5)
        self.assertIsNone(self.lookup().data)
        self.now += timedelta(hours=23)
        self.assertIsNotNone(self.lookup().data)
        self.assertEqual(self.store.read("credits")["spent"], 2)

    def test_concurrent_reservations(self):
        def reserve(_):
            return DailyBudget(LocalPrivateStore(self.store.directory), 10).reserve(
                2, self.now
            )

        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(reserve, range(24))), 5)
        self.assertEqual(self.store.read("credits")["spent"], 10)

    def test_rate_limit_persists(self):
        self.handler.return_value = httpx.Response(
            429,
            headers={
                "Retry-After": "60",
                "X-RateLimit-Daily-Remaining": "0",
                "X-API-Calls-Consumed": "0",
            },
        )
        self.assertIsNone(self.lookup().data)
        self.now += timedelta(hours=1)
        self.assertIsNone(self.lookup().data)
        self.handler.assert_called_once()
        self.now += timedelta(days=1)
        self.handler.return_value = response()
        self.assertIsNotNone(self.lookup().data)

    def test_transient_error_and_timeout(self):
        self.handler.side_effect = [
            httpx.ConnectError("PRIVATE"),
            response(),
            httpx.ReadTimeout("PRIVATE"),
            httpx.Response(401),
            httpx.Response(503),
            httpx.Response(200, text="bad json"),
        ]
        with self.assertLogs("automation", "INFO") as logs:
            self.assertIsNotNone(self.provider(True).lookup(TITLE, self.now).data)
            for _ in range(4):
                self.assertIsNone(self.lookup().data)
        self.assertNotIn("PRIVATE", str(logs.output))
        self.assertNotIn("secret-api-key", str(logs.output))
        self.assertEqual(self.handler.call_count, 6)

    def test_stale_and_freshness(self):
        self.assertFalse(self.lookup().stale)
        self.now += timedelta(hours=25)
        self.handler.return_value = httpx.Response(500)
        stale = self.lookup()
        self.assertEqual(stale.data.retrieved_at, NOW)
        self.assertIn("STALE", market_lines(stale)[0])
        self.handler.return_value = response(
            card(ebay={"salesByGrade": {"psa10": GRADE}})
        )
        result = self.lookup()
        self.assertTrue(result.stale)
        body = "\n".join(market_lines(result))
        for text in (
            "$39.00",
            "high confidence",
            "Historical median: $42.00",
            "Trend: down",
            "7-day median: $38.00",
            "Historical sales: 83",
            "eBay: 76",
            "Fanatics: 7",
            "last 7 days: 2",
            "Last sale: 2026-12-11",
            "Retrieved:",
        ):
            self.assertIn(text, body)

    def test_integration_and_preview_isolation(self):
        cfg = config()
        cfg.pokemon_price_tracker = self.settings
        search = Mock()
        search.collect.return_value = SearchBatch(
            tuple(
                sample_listing(title=TITLE, id=k, great_price=k != "reject")
                for k in ("one", "two", "reject")
            ),
            1,
            3,
            True,
        )
        search.get_listing.side_effect = lambda k: ListingDetail(
            id=k, vault_item={"origin_type": "VAULT_SUBMISSION"}
        )
        store = JsonStateStore(self.root / "public")
        reports = []
        mail = Mock()
        for dry in (True, False, False):
            job = DealMonitorJob(
                cfg, search, mail, lambda: self.now, market=self.provider(dry)
            )
            job.execute(
                JobContext(
                    cfg.id, store, logging.getLogger("test"), dry, reports.append
                )
            )
            if dry:
                self.assertFalse(store.directory.exists())
                self.assertIsNone(self.store.read("identities"))
                self.assertEqual(self.store.read("credits")["spent"], 2)
        self.assertEqual(self.handler.call_count, 2)
        mail.send.assert_called_once()
        self.assertEqual(
            mail.send.call_args.args[0].body.count("Historical sales: 3"), 2
        )
        self.assertIn("Historical sales: 3", reports[0])
        for path in store.directory.glob("*.json"):
            self.assertNotIn("41.2345", path.read_text())

    def test_failure_keeps_alert_and_public_state(self):
        cfg = config()
        cfg.pokemon_price_tracker = self.settings
        search = Mock()
        search.collect.return_value = SearchBatch(
            (sample_listing(title=TITLE),), 1, 1, True
        )
        search.get_listing.return_value = ListingDetail(
            id="fixture-1", vault_item={"origin_type": "VAULT_SUBMISSION"}
        )
        self.handler.return_value = httpx.Response(429, headers={"Retry-After": "60"})
        store = JsonStateStore(self.root / "public")
        mail = Mock()
        context = JobContext(cfg.id, store, logging.getLogger("test"))
        DealMonitorJob(
            cfg, search, mail, lambda: self.now, market=self.provider()
        ).execute(context)
        self.assertIn("market data unavailable", mail.send.call_args.args[0].body)
        self.assertIn("fixture-1", store.read("state")["notification_history"])
        self.now += timedelta(days=1)
        DealMonitorJob(
            cfg, search, mail, lambda: self.now, market=self.provider()
        ).execute(context)
        self.handler.assert_called_once()

    def test_retry_after_and_account_consumption(self):
        self.handler.side_effect = [
            httpx.Response(
                429, headers={"Retry-After": "120", "X-RateLimit-Daily-Remaining": "80"}
            ),
            response(
                headers={
                    "X-RateLimit-Daily-Limit": "100",
                    "X-RateLimit-Daily-Remaining": "10",
                }
            ),
        ]
        self.assertIsNone(self.lookup().data)
        self.now += timedelta(seconds=119)
        self.assertIsNone(self.lookup().data)
        self.handler.assert_called_once()
        self.now += timedelta(seconds=1)
        self.assertIsNotNone(self.provider(True).lookup(TITLE, self.now).data)
        self.assertIsNone(self.lookup().data)
        self.assertEqual(self.handler.call_count, 2)

    def test_private_storage_across_runs(self):
        files = {}

        def github(request):
            key = request.url.path.split("/")[-1]
            if request.method == "PUT":
                data = json.loads(request.content)
                self.assertEqual(data.get("sha"), files.get(key, {}).get("sha"))
                files[key] = {"content": data["content"], "sha": str(len(files))}
                return httpx.Response(200)
            if key == "state":
                return httpx.Response(
                    200, json={"private": True, "visibility": "private"}
                )
            if key not in files:
                return httpx.Response(404)
            return httpx.Response(200, json=files[key])

        with httpx.Client(transport=httpx.MockTransport(github)) as http:
            for dry in (True, False, False):
                private = PrivateRepoStore(http, "owner/state")
                tracker = TrackerClient(
                    self.http, "key", DailyBudget(private, 90), lambda: NOW
                )
                provider = TrackerProvider(tracker, private, self.settings, dry)
                self.assertEqual(
                    provider.lookup(TITLE, NOW).data.median, Decimal("41.2345")
                )
                if dry:
                    self.assertEqual(set(files), {"credits.json"})
        self.assertEqual(self.handler.call_count, 2)
        self.assertEqual(
            json.loads(base64.b64decode(files["credits.json"]["content"]))["spent"], 4
        )

    def test_private_store_visibility_and_conflict(self):
        for private in (False, True):
            handler = Mock(
                side_effect=[
                    httpx.Response(
                        200,
                        json={
                            "private": private,
                            "visibility": "private" if private else "public",
                        },
                    ),
                    httpx.Response(
                        200,
                        json={
                            "sha": "old",
                            "content": base64.b64encode(b"{}").decode(),
                        },
                    ),
                    httpx.Response(409),
                ]
            )
            with httpx.Client(transport=httpx.MockTransport(handler)) as http:
                shared = PrivateRepoStore(http, "owner/state")
                client = TrackerClient(
                    self.http, "key", DailyBudget(shared, 90), lambda: NOW
                )
                with self.assertRaises((ValueError, httpx.HTTPStatusError)):
                    client.cards("Shedinja", None)
            self.assertEqual(handler.call_count, 3 if private else 1)
        self.handler.assert_not_called()
