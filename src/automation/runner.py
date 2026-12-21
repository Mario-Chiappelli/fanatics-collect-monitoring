import logging
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path

from automation.core.config import read_config
from automation.core.context import JobContext
from automation.core.services import Services
from automation.notifications.models import Notification
from automation.registry import resolve_job
from automation.storage.json_store import JsonStateStore


def run_job(
    config_path: Path,
    data_root: Path,
    *,
    dry_run: bool = False,
    validate_only: bool = False,
    preview_report: Callable[[str], None] | None = None,
    preview_notification: Callable[[Notification], None] | None = None,
) -> None:
    definition, config = resolve_job(read_config(config_path))
    logger = logging.getLogger(config.id)
    if validate_only:
        logger.info("Configuration is valid")
        return
    if not config.enabled:
        logger.info("Job disabled; no credentials or API calls required")
        return

    with ExitStack() as stack:
        services = Services(data_root, stack)
        job = definition.build(config, services, dry_run)
        context = JobContext(
            config.id,
            JsonStateStore(data_root / config.id),
            logger,
            dry_run,
            preview_report,
            preview_notification,
        )
        logger.info("Starting job (preview=%s)", dry_run)
        job.execute(context)
        logger.info("Job completed")
