"""Integration test: real HTTP parsing, state, budget and job orchestration."""

import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import httpx

from automation.clients.crawlora.budget import AttemptBudget
from automation.clients.crawlora.client import CrawloraClient
from automation.clients.crawlora.fanatics.client import FanaticsClient
from automation.core.config import read_config
from automation.core.context import JobContext
from automation.jobs.fanatics.config import DealMonitorConfig
from automation.jobs.fanatics.deal_monitor import DealMonitorJob
from automation.storage.json_store import JsonStateStore

ROOT = Path(__file__).resolve().parents[1]


class IntegrationTests(unittest.TestCase):
    def test_successive_ephemeral_runs_share_persisted_state(self):
        payload = json.loads((ROOT / "tests/fixtures/search.json").read_text())
        cfg = DealMonitorConfig.model_validate(
            read_config(ROOT / "configs/jobs/fanatics-pokemon-deals.yaml")
        )
        data = payload["data"]
        listing = data["results"][0]
        data["results"].append(dict(listing, id="unvaulted", title="Unvaulted card"))
        data["total"] = 2
        listing["certified_seller"] = "Another seller"

        def respond(request):
            if request.url.path.endswith("/search"):
                self.assertNotIn("certified_seller", request.url.params)
                self.assertNotIn("require_vault", request.url.params)
                return httpx.Response(200, json=payload)
            key = request.url.path.split("/")[-1]
            vault = {"origin_type": "VAULT_SUBMISSION"} if key == "fixture-1" else None
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": {
                        "id": key,
                        "listing_type": "FIXED",
                        "vault_item": vault,
                    },
                },
            )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            notifier = Mock()

            def execute(price):
                listing["current_price"]["amount"] = price
                listing["asking_price"]["amount"] = price
                # Raw private-looking upstream extras must never be persisted.
                listing["extras"] = {"private": "DO-NOT-PERSIST"}
                listing["url"] += "?token=DO-NOT-PERSIST"
                budget = AttemptBudget(JsonStateStore(root / "_shared"), 10)
                store = JsonStateStore(root / cfg.id)
                with CrawloraClient(
                    "test-key", budget.reserve, transport=httpx.MockTransport(respond)
                ) as http:
                    job = DealMonitorJob(cfg, FanaticsClient(http), notifier)
                    job.execute(
                        JobContext(cfg.id, store, logging.getLogger("integration"))
                    )

            execute(42)
            execute(42)
            execute(39)
            self.assertEqual(notifier.send.call_count, 2)
            storage = JsonStateStore(root / cfg.id)
            state = storage.read("state")
            self.assertEqual(state["active_listing_ids"], ["fixture-1"])
            self.assertEqual(set(state["sightings"]), {"fixture-1"})
            self.assertEqual(state["last_scan"]["matching"], 1)
            history = state["notification_history"]
            self.assertEqual(set(history), {"fixture-1"})
            self.assertEqual(history["fixture-1"]["last_notified_price"], "39")
            self.assertEqual(
                JsonStateStore(root / "_shared").read("crawlora_usage")["attempts"], 5
            )
            for path in root.rglob("*.json"):
                self.assertNotIn("DO-NOT-PERSIST", path.read_text())
                self.assertNotIn("test-key", path.read_text())


if __name__ == "__main__":
    unittest.main()
