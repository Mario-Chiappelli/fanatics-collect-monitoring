from collections.abc import Callable
from dataclasses import dataclass
from logging import Logger

from automation.storage.base import StateStore


@dataclass(frozen=True)
class JobContext:
    job_id: str
    storage: StateStore
    logger: Logger
    dry_run: bool = False
    preview_report: Callable[[str], None] | None = None
