"""Explicit registration; adding a job never changes the CLI or workflow."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from automation.core.config import JobConfig
from automation.core.services import Services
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
    return DealMonitorJob(config, services.fanatics(), notifier, market=market)


JOB_REGISTRY: dict[str, JobDefinition] = {
    "fanatics.deal_monitor": JobDefinition(DealMonitorConfig, build_deal_monitor)
}


def resolve_job(raw: dict[str, Any]) -> tuple[JobDefinition, JobConfig]:
    job_type = raw.get("type")
    if not isinstance(job_type, str) or job_type not in JOB_REGISTRY:
        raise ValueError("Unknown or missing job type")
    definition = JOB_REGISTRY[job_type]
    return definition, definition.config_type.model_validate(raw)
