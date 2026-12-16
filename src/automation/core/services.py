"""Composition root for shared dependencies; credentials are resolved lazily."""

import os
from contextlib import ExitStack
from pathlib import Path

from automation.clients.crawlora.budget import AttemptBudget
from automation.clients.crawlora.client import CrawloraClient
from automation.clients.crawlora.fanatics.client import FanaticsClient
from automation.notifications.email import EmailNotifier
from automation.storage.json_store import JsonStateStore


class Services:
    def __init__(self, data_root: Path, stack: ExitStack):
        self.data_root = data_root
        self.stack = stack
        self._crawlora: CrawloraClient | None = None

    def crawlora(self) -> CrawloraClient:
        if self._crawlora is None:
            limit = int(os.environ.get("CRAWLORA_MONTHLY_ATTEMPT_LIMIT") or "1800")
            budget = AttemptBudget(JsonStateStore(self.data_root / "_shared"), limit)
            self._crawlora = self.stack.enter_context(
                CrawloraClient(os.environ["CRAWLORA_API_KEY"], budget.reserve)
            )
        return self._crawlora

    def fanatics(self) -> FanaticsClient:
        return FanaticsClient(self.crawlora())

    def email(self) -> EmailNotifier:
        return EmailNotifier(
            sender=os.environ["EMAIL_ADDRESS"],
            password=os.environ["EMAIL_APP_PASSWORD"],
            recipient=os.environ["EMAIL_RECIPIENT"],
        )
