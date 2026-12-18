"""A shared monotonic cutoff for a job's external requests."""

import time
from dataclasses import dataclass

from automation.core.exceptions import BudgetExceeded


@dataclass
class RequestDeadline:
    expires_at: float
    reason: str
    stopped: bool = False

    def allows(self, delay: float = 0) -> bool:
        if time.monotonic() + delay >= self.expires_at:
            self.stopped = True
        return not self.stopped

    def check(self, delay: float = 0) -> None:
        if not self.allows(delay):
            raise BudgetExceeded(self.reason)
