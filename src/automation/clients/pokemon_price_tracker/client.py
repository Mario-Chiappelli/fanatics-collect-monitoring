import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

import httpx

from automation.core.deadline import RequestDeadline

from .budget import DailyBudget

LOG = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(UTC)


class TrackerClient:
    def __init__(
        self,
        http: httpx.Client,
        key: str,
        budget: DailyBudget,
        clock: Callable[[], datetime] = utc_now,
    ):
        self.http = http
        self.key = key
        self.budget = budget
        self.clock = clock
        self.deadline: RequestDeadline | None = None
        self.paused = False

    def cards(
        self, search: str, product: str | None, limit: int = 1
    ) -> tuple[list[dict], bool]:
        if product:
            limit = 1
        if not 1 <= limit <= 5 or (not product and not 1 <= len(search) <= 100):
            raise ValueError("Invalid card search")
        params = (
            {"tcgPlayerId": product}
            if product
            else {"search": search, "language": "english"}
        )
        params.update(includeEbay="true", limit=str(limit))
        for attempt in range(2):
            if self.deadline:
                self.deadline.check()
            now = self.clock()
            if self.paused or not self.budget.reserve(2 * limit, now):
                raise RuntimeError("Tracker budget unavailable")
            start = time.monotonic()
            LOG.info(
                "ppt event=request limit=%d by_id=%s attempt=%d",
                limit,
                bool(product),
                attempt + 1,
            )
            try:
                response = self.http.get(
                    "https://www.pokemonpricetracker.com/api/v2/cards",
                    params=params,
                    headers={"Authorization": f"Bearer {self.key}"},
                    follow_redirects=False,
                )
            except httpx.ConnectError:
                if not attempt:
                    continue
                self.paused = True
                raise
            except httpx.HTTPError:
                self.paused = True
                raise
            LOG.info(
                "ppt event=response status=%d seconds=%.3f",
                response.status_code,
                time.monotonic() - start,
            )
            try:
                payload = response.json(parse_float=Decimal)
            except ValueError:
                payload = {}
            meta = payload.get("metadata") if isinstance(payload, dict) else None
            meta = meta if isinstance(meta, dict) else {}
            if (
                response.status_code in (401, 402, 403, 429)
                or response.status_code >= 500
            ):
                self.paused = True
            self.budget.reconcile(now, limit * 2, response, meta)
            response.raise_for_status()
            data = payload["data"]
            rows = [data] if isinstance(data, dict) else data
            if not isinstance(rows, list) or not all(
                isinstance(row, dict) for row in rows
            ):
                raise ValueError("Invalid card response")
            more = bool(meta.get("hasMore")) or int(meta.get("total") or 0) > len(rows)
            return rows, more
        raise AssertionError("Retry limit reached")
