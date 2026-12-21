"""Composition root for shared dependencies; credentials are resolved lazily."""

import logging
import os
from contextlib import ExitStack
from pathlib import Path

import httpx

from automation.clients.crawlora.budget import AttemptBudget
from automation.clients.crawlora.client import CrawloraClient
from automation.clients.crawlora.fanatics.client import FanaticsClient
from automation.clients.crawlora.fanatics.ladder import LadderCache
from automation.clients.pokemon_price_tracker.budget import DailyBudget
from automation.clients.pokemon_price_tracker.client import TrackerClient
from automation.clients.pokemon_price_tracker.config import TrackerConfig
from automation.clients.pokemon_price_tracker.provider import (
    TrackerProvider,
    UnavailableTracker,
)
from automation.competition.model import CompetitionConfig
from automation.competition.service import CompetitionService, Job
from automation.market import MarketProvider
from automation.notifications.email import EmailNotifier
from automation.storage.json_store import JsonStateStore
from automation.storage.private import (
    DocumentStore,
    LocalPrivateStore,
    PrivateRepoStore,
)


class Services:
    def __init__(self, data_root: Path, stack: ExitStack):
        self.data_root = data_root
        self.stack = stack

    def fanatics(self) -> FanaticsClient:
        limit = int(os.environ.get("CRAWLORA_MONTHLY_ATTEMPT_LIMIT") or "1800")
        budget = AttemptBudget(
            JsonStateStore(self.data_root / "_shared"),
            limit,
            enforce_daily_limit=os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch",
        )
        transport = self.stack.enter_context(
            CrawloraClient(
                os.environ["CRAWLORA_API_KEY"],
                budget.reserve,
                reserve_detail=budget.reserve_detail,
                remaining_budget=lambda: budget.remaining,
            )
        )
        return FanaticsClient(transport)

    def competition(
        self,
        client: FanaticsClient,
        cfg: CompetitionConfig,
        job: Job,
        dry_run: bool,
        force: bool = False,
    ) -> CompetitionService | None:
        if not cfg.enabled:
            return None
        return CompetitionService(
            client, self.private_store(), cfg, job, dry_run=dry_run, force=force
        )

    def ladder(self, dry_run: bool) -> LadderCache:
        return LadderCache(self.private_store(), dry_run=dry_run)

    def private_store(self) -> DocumentStore | None:
        repo = os.getenv("PPT_STATE_REPOSITORY")
        token = os.getenv("PPT_STATE_TOKEN")
        if repo and token:
            try:
                http = self.stack.enter_context(
                    httpx.Client(
                        headers={"Authorization": f"Bearer {token}"},
                        timeout=15,
                        trust_env=False,
                    )
                )
                return PrivateRepoStore(http, repo)
            except ValueError:
                logging.getLogger(__name__).warning(
                    "Invalid private cache configuration"
                )
        if repo or os.getenv("GITHUB_ACTIONS"):
            return None
        return LocalPrivateStore(Path(".local-data/ppt"))

    def tracker(self, config: TrackerConfig, dry_run: bool) -> MarketProvider | None:
        if not config.enabled:
            return None
        key = os.getenv("POKEMON_PRICE_TRACKER_API_KEY", "").strip()
        repo = os.getenv("PPT_STATE_REPOSITORY", "")
        token = os.getenv("PPT_STATE_TOKEN", "")
        if (
            not key
            or (repo and not token)
            or (os.getenv("GITHUB_ACTIONS") and not repo)
        ):
            logging.getLogger(__name__).warning(
                "ppt event=unavailable reason=missing_settings"
            )
            return UnavailableTracker()
        try:

            def session(**kwargs) -> httpx.Client:
                return self.stack.enter_context(
                    httpx.Client(
                        timeout=config.request_timeout_seconds,
                        trust_env=False,
                        **kwargs,
                    )
                )

            store: LocalPrivateStore | PrivateRepoStore
            if repo:
                private = session(headers={"Authorization": f"Bearer {token}"})
                store = PrivateRepoStore(private, repo)
            else:
                store = LocalPrivateStore(Path(".local-data/ppt"))
            client = TrackerClient(
                session(), key, DailyBudget(store, config.daily_credit_budget)
            )
            return TrackerProvider(client, store, config, dry_run)
        except (ValueError, OSError):
            logging.getLogger(__name__).warning(
                "ppt event=unavailable reason=configuration"
            )
            return UnavailableTracker()

    def email(self) -> EmailNotifier:
        return EmailNotifier(
            sender=os.environ["EMAIL_ADDRESS"],
            password=os.environ["EMAIL_APP_PASSWORD"],
            recipient=os.environ["EMAIL_RECIPIENT"],
        )
