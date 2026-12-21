import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock

import httpx

from automation.clients.crawlora.budget import AttemptBudget
from automation.clients.crawlora.client import CrawloraClient
from automation.clients.crawlora.fanatics.client import FanaticsClient
from automation.core.exceptions import BudgetExceeded, DetailBudgetExceeded
from automation.storage.json_store import JsonStateStore


class DetailBudgetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = JsonStateStore(Path(tmp.name))

    def budget(self, day=1):
        return AttemptBudget(self.store, 1800, lambda: date(2026, 11, day))

    def test_shared_daily_allowance_preserves_searches_and_reserve(self):
        budget = self.budget()
        budget.reserve()
        for _ in range(37):
            budget.reserve_detail()
        with self.assertRaises(DetailBudgetExceeded):
            self.budget().reserve_detail()
        for _ in range(16):
            budget.reserve()
        self.assertEqual(self.store.read("crawlora_usage")["attempts"], 54)

    def test_quiet_day_redistributes_unused_capacity(self):
        for _ in range(17):
            self.budget().reserve()
        tomorrow = self.budget(2)
        # (1620 - 17) // 29 - 17 = 38
        for _ in range(38):
            tomorrow.reserve_detail()
        with self.assertRaises(DetailBudgetExceeded):
            tomorrow.reserve_detail()

    def test_legacy_ledger_and_extra_searches(self):
        self.store.write("crawlora_usage", {"month": "2026-11", "attempts": 1600})
        budget = self.budget(30)
        for _ in range(19):
            budget.reserve()
        budget.reserve_detail()
        with self.assertRaises(DetailBudgetExceeded):
            budget.reserve_detail()
        self.assertEqual(self.store.read("crawlora_usage")["attempts"], 1620)
        budget.reserve()  # Searches can draw on the safety reserve.

    def test_retry_stops_before_second_http_attempt(self):
        self.store.write("crawlora_usage", {"month": "2026-11", "attempts": 1602})
        budget = self.budget(30)
        handler = Mock(return_value=httpx.Response(503))
        with (
            CrawloraClient(
                "test",
                budget.reserve,
                reserve_detail=budget.reserve_detail,
                transport=httpx.MockTransport(handler),
                sleep=Mock(),
            ) as client,
            self.assertRaises(DetailBudgetExceeded),
        ):
            FanaticsClient(client).get_listing("example")
        handler.assert_called_once()
        self.assertEqual(self.store.read("crawlora_usage")["attempts"], 1603)

    def test_low_budget_and_month_rollover(self):
        budget = AttemptBudget(self.store, 1, lambda: date(2026, 10, 31))
        with self.assertRaises(DetailBudgetExceeded):
            budget.reserve_detail()
        budget.reserve()
        with self.assertRaises(BudgetExceeded):
            budget.reserve()
        self.budget().reserve_detail()
        self.assertEqual(self.store.read("crawlora_usage")["attempts"], 1)
