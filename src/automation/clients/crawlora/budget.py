"""Conservative cross-job attempt limit (not a provider credit balance)."""

from collections.abc import Callable
from datetime import datetime, timezone

from pydantic import BaseModel, Field

from automation.core.exceptions import BudgetExceeded
from automation.storage.base import StateStore


class Usage(BaseModel):
    month: str
    attempts: int = Field(ge=0)


def utc_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


class AttemptBudget:
    def __init__(
        self, store: StateStore, limit: int, month: Callable[[], str] = utc_month
    ):
        if limit < 1:
            raise ValueError("Monthly attempt limit must be positive")
        self.store = store
        self.limit = limit
        self.month = month

    def reserve(self) -> None:
        month = self.month()
        previous = self.store.read("crawlora_usage")
        usage = Usage(month=month, attempts=0)
        if previous is not None:
            saved = Usage.model_validate(previous)
            if saved.month == month:
                usage = saved
        if usage.attempts >= self.limit:
            raise BudgetExceeded(f"Monthly Crawlora attempt limit reached ({self.limit})")
        # Count before every request, including retries and preview calls.
        usage.attempts += 1
        self.store.write("crawlora_usage", usage.model_dump(mode="json"))
