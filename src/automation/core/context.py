from collections.abc import Callable
from dataclasses import dataclass
from logging import Logger

from automation.notifications.models import Notification
from automation.storage.base import StateStore


@dataclass(frozen=True)
class JobContext:
    job_id: str
    storage: StateStore
    logger: Logger
    dry_run: bool = False
    preview_report: Callable[[str], None] | None = None
    preview_notification: Callable[[Notification], None] | None = None

    def emit_preview(self, notification: Notification) -> None:
        if self.preview_report:
            self.preview_report(notification.body)
        if self.preview_notification:
            self.preview_notification(notification)
