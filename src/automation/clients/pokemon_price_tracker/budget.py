"""Reserve before sending. Lost responses retain their full conservative charge."""

import logging
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx
from pydantic import AwareDatetime, BaseModel, Field

from automation.storage.private import DocumentStore

LOG = logging.getLogger(__name__)


class Usage(BaseModel):
    day: str
    spent: int = Field(ge=0, default=0)
    remaining: int | None = Field(ge=0, default=None)
    resume: AwareDatetime | None = None


def integer(value: object) -> int | None:
    return int(str(value)) if str(value).isascii() and str(value).isdigit() else None


def retry_time(now: datetime, headers: httpx.Headers) -> datetime:
    retry = headers.get("retry-after", "")
    if integer(retry) is not None:
        return now + timedelta(seconds=max(1, int(retry)))
    if retry:
        try:
            return parsedate_to_datetime(retry).astimezone(UTC)
        except (ValueError, TypeError):
            pass
    reset = integer(headers.get("x-ratelimit-minute-reset"))
    if reset and reset > now.timestamp():
        return datetime.fromtimestamp(reset, UTC)
    return now + timedelta(minutes=1)


class DailyBudget:
    def __init__(self, store: DocumentStore, limit: int):
        self.store = store
        self.limit = limit
        self.reported = 0
        self.estimated = 0
        self.left: int | None = None

    def reserve(self, cost: int, now: datetime) -> bool:
        day = now.astimezone(UTC).date().isoformat()
        with self.store.transaction("credits") as raw:
            usage = Usage.model_validate(raw) if raw else Usage(day=day)
            if usage.day > day:
                return False
            if usage.day != day:
                usage = Usage(day=day)
            left = self.limit - usage.spent
            if usage.remaining is not None:
                left = min(left, usage.remaining)
            self.left = max(0, left)
            if cost > left or (usage.resume and usage.resume > now):
                LOG.info("ppt event=budget_block remaining=%d", max(0, left))
                return False
            usage.spent += cost
            if usage.remaining is not None:
                usage.remaining -= cost
            raw.update(usage.model_dump(mode="json"))
        self.estimated += cost
        self.left = left - cost
        return True

    def reconcile(
        self, now: datetime, cost: int, response: httpx.Response, metadata: dict
    ):
        headers = response.headers
        reported = metadata.get("apiCallsConsumed")
        if isinstance(reported, dict):
            reported = reported.get("total")
        charges = [integer(reported), integer(headers.get("x-api-calls-consumed"))]
        actual = max((n for n in charges if n is not None), default=cost)
        if any(n is not None for n in charges):
            self.estimated -= cost
            self.reported += actual
        remaining = integer(headers.get("x-ratelimit-daily-remaining"))
        limit = integer(headers.get("x-ratelimit-daily-limit"))
        minute = integer(headers.get("x-ratelimit-minute-remaining"))
        with self.store.transaction("credits") as raw:
            usage = Usage.model_validate(raw)
            if usage.day != now.astimezone(UTC).date().isoformat():
                return
            usage.spent = max(0, usage.spent + actual - cost)
            if usage.remaining is not None:
                usage.remaining = max(0, usage.remaining + cost - actual)
            if remaining is not None:
                if limit is not None:
                    usage.spent = max(usage.spent, limit - remaining)
                usage.remaining = (
                    min(remaining, usage.remaining)
                    if usage.remaining is not None
                    else remaining
                )
            if response.status_code == 429 or minute == 0:
                until = retry_time(now, headers)
                if remaining == 0 or (
                    remaining is None
                    and minute is None
                    and "retry-after" not in headers
                ):
                    until = now.astimezone(UTC).replace(
                        hour=0, minute=0, second=0, microsecond=0
                    ) + timedelta(days=1)
                usage.resume = max(usage.resume or now, until)
                LOG.warning(
                    "ppt event=rate_limit resume=%s daily_remaining=%s",
                    usage.resume,
                    remaining,
                )
            raw.update(usage.model_dump(mode="json"))
            self.left = max(0, self.limit - usage.spent)
            if usage.remaining is not None:
                self.left = min(self.left, usage.remaining)
            LOG.info(
                "ppt event=usage credits=%d estimated=%s remaining=%d daily_remaining=%s",
                actual,
                all(n is None for n in charges),
                max(0, self.limit - usage.spent),
                usage.remaining,
            )
