"""Shared UTC attempt ledger. Counts requests, not the provider credit balance."""

import logging
from calendar import monthrange
from collections.abc import Callable
from datetime import UTC, date, datetime

from pydantic import BaseModel, Field

from automation.core.exceptions import BudgetExceeded, DetailBudgetExceeded
from automation.storage.json_store import JsonStateStore

# One search per hourly run, 07:30–23:30 in fanatics-monitor.yml.
DAILY_SEARCHES = 17
RESERVE_PERCENT = 10
LOG = logging.getLogger(__name__)


class Usage(BaseModel):
    month: str
    attempts: int = Field(ge=0)
    day: date | None = None
    opening_attempts: int = Field(default=0, ge=0)
    detail_attempts: int = Field(default=0, ge=0)


def utc_today() -> date:
    return datetime.now(UTC).date()


class AttemptBudget:
    def __init__(
        self,
        store: JsonStateStore,
        limit: int,
        today: Callable[[], date] = utc_today,
        *,
        enforce_daily_limit: bool = True,
    ):
        if limit < 1:
            raise ValueError("Monthly attempt limit must be positive")
        self.store = store
        self.limit = limit
        self.today = today
        self.enforce_daily_limit = enforce_daily_limit
        self.remaining: int | None = None

    def reserve(self) -> None:
        self._reserve(detail=False)

    def reserve_detail(self) -> None:
        self._reserve(detail=True)

    def _reserve(self, *, detail: bool) -> None:
        with self.store.transaction("crawlora_usage") as raw:
            usage = self._next(raw, detail)
            raw.update(usage.model_dump(mode="json"))
        self.remaining = self.limit - usage.attempts

    def _next(self, previous: dict, detail: bool) -> Usage:
        today = self.today()
        month = today.strftime("%Y-%m")
        usage = Usage(month=month, attempts=0)
        if previous:
            saved = Usage.model_validate(previous)
            if saved.month > month or (saved.day and saved.day > today):
                raise BudgetExceeded("Crawlora ledger is ahead of UTC clock")
            if saved.month == month:
                usage = saved

        if usage.day != today:
            # Also migrates ledgers that only recorded a monthly total.
            usage.day = today
            usage.opening_attempts = usage.attempts
            usage.detail_attempts = 0
        spent = usage.attempts - usage.opening_attempts
        if spent < usage.detail_attempts:
            raise ValueError("Inconsistent Crawlora daily usage")

        self.remaining = max(0, self.limit - usage.attempts)
        if not self.remaining:
            raise BudgetExceeded(
                f"Monthly Crawlora attempt limit reached ({self.limit})"
            )
        if detail and self.enforce_daily_limit:
            days = monthrange(today.year, today.month)[1] - today.day + 1
            usable = self.limit * (100 - RESERVE_PERCENT) // 100
            daily = (usable - usage.opening_attempts) // days
            # Protect scheduled searches. Extra searches and retries also
            # consume today's share. Never reset the allowance between scans.
            searches = spent - usage.detail_attempts
            allowance = max(0, daily - max(DAILY_SEARCHES, searches))
            if usage.detail_attempts >= allowance:
                raise DetailBudgetExceeded("Daily listing allowance exhausted")
            LOG.info(
                "Crawlora detail attempts today=%d allowance=%d",
                usage.detail_attempts + 1,
                allowance,
            )

        if detail:
            usage.detail_attempts += 1
        usage.attempts += 1
        return usage
