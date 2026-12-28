"""Explicit registration; adding a job never changes the CLI or workflow."""

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from automation.clients.pokemon_price_tracker.provider import TrackerProvider
from automation.core.config import JobConfig
from automation.core.services import Services
from automation.jobs.auction.config import AuctionConfig, Dispatch
from automation.jobs.auction.job import AuctionJob
from automation.jobs.base import Job
from automation.jobs.fanatics.config import DealMonitorConfig
from automation.jobs.fanatics.deal_monitor import DealMonitorJob


@dataclass(frozen=True)
class JobDefinition:
    config_type: type[JobConfig]
    build: Callable[[JobConfig, Services, bool], Job]


def build_deal_monitor(config: JobConfig, services: Services, dry_run: bool) -> Job:
    if not isinstance(config, DealMonitorConfig):
        raise TypeError("Wrong configuration for deal monitor")
    notifier = (
        services.email() if config.notifications.enabled and not dry_run else None
    )
    market = services.tracker(config.pokemon_price_tracker, dry_run)
    client = services.fanatics()
    return DealMonitorJob(
        config,
        client,
        notifier,
        market=market,
        competition=services.competition(
            client, config.competition, "buy_now", dry_run
        ),
        ladder=services.ladder(dry_run),
    )


def build_auction(config: JobConfig, services: Services, dry_run: bool) -> Job:
    if not isinstance(config, AuctionConfig):
        raise TypeError("Wrong configuration for auction scanner")
    client = services.fanatics()
    transport = client.client
    transport.remaining_requests = config.max_crawlora_requests or None
    transport.min_interval_seconds = (
        12.5  # Keep auction traffic below five starts per minute.
    )
    market = services.tracker(config.pokemon_price_tracker, dry_run)
    if isinstance(market, TrackerProvider):
        market.remaining_lookups = config.max_new_lookups
    notifier = services.email() if config.notify and not dry_run else None
    return AuctionJob(
        config,
        client,
        market,
        notifier,
        ladder=services.ladder(dry_run),
        competition=services.competition(
            client,
            config.competition,
            "auction",
            dry_run,
            config.force_competition_refresh,
        ),
    )


JOB_REGISTRY: dict[str, JobDefinition] = {
    "fanatics.auction_scanner": JobDefinition(AuctionConfig, build_auction),
    "fanatics.deal_monitor": JobDefinition(DealMonitorConfig, build_deal_monitor),
}


def resolve_job(raw: dict[str, Any]) -> tuple[JobDefinition, JobConfig]:
    job_type = raw.get("type")
    if not isinstance(job_type, str) or job_type not in JOB_REGISTRY:
        raise ValueError("Unknown or missing job type")
    definition = JOB_REGISTRY[job_type]
    if definition.config_type is AuctionConfig and (
        inputs := os.getenv("AUCTION_INPUTS")
    ):
        return definition, Dispatch.model_validate_json(inputs).apply(raw)
    if definition.config_type is DealMonitorConfig and (
        price := os.getenv("BUY_NOW_MAX_PRICE")
    ):
        price = price.strip()
        if not re.fullmatch(r"[0-9]+(?:[.][0-9]{1,2})?", price) or Decimal(price) <= 0:
            raise ValueError("Enter a positive Buy Now maximum in USD, such as 100.00")
        if isinstance(raw.get("search"), dict):
            raw = {**raw, "search": {**raw["search"], "max_price": price}}
    return definition, definition.config_type.model_validate(raw)
