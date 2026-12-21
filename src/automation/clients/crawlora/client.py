"""Provider transport, authentication, bounded retries and response envelopes."""

import logging
import re
import time
from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any, Self

import httpx

from automation.core.deadline import RequestDeadline
from automation.core.exceptions import (
    BudgetExceeded,
    CrawloraError,
    CrawloraUnavailable,
)

LOG = logging.getLogger(__name__)


class CrawloraClient:
    BASE_URL = "https://api.crawlora.net/api/v1/"
    RETRYABLE = frozenset({429, 500, 502, 503, 504})

    def __init__(
        self,
        api_key: str,
        reserve_attempt: Callable[[], None],
        *,
        remaining_budget: Callable[[], int | None] = lambda: None,
        reserve_detail: Callable[[], None] | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_attempts: int = 3,
    ):
        if not api_key.strip() or max_attempts < 1:
            raise ValueError("API key and positive attempt count are required")
        self.remaining_budget = remaining_budget
        self.reserve_attempt = reserve_attempt
        self.reserve_detail = reserve_detail or reserve_attempt
        self.sleep = sleep
        self.max_attempts = max_attempts
        self.deadline: RequestDeadline | None = None
        self.min_interval_seconds = 0.0
        self._next_request = 0.0
        self.attempts = 0
        self.successes = 0
        self.remaining_requests: int | None = None
        self.session = httpx.Client(
            base_url=self.BASE_URL,
            headers={"x-api-key": api_key},
            timeout=httpx.Timeout(20.0, connect=10.0),
            follow_redirects=False,
            transport=transport,
            # Do not inherit untrusted proxy settings or send credentials via redirects.
            trust_env=False,
        )

    def get(
        self,
        endpoint: str,
        params: Mapping[str, Any] | None = None,
        *,
        retry_rate_limit: bool = True,
        listing_detail: bool = False,
    ) -> dict[str, Any]:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", endpoint):
            raise ValueError("Endpoint must be a relative provider path")

        reserve = self.reserve_detail if listing_detail else self.reserve_attempt
        for attempt in range(1, self.max_attempts + 1):
            if self.remaining_requests is not None and self.remaining_requests <= 0:
                raise BudgetExceeded("Run request limit reached")
            if self.min_interval_seconds:
                wait = self._next_request - time.monotonic()
                if wait > 0:
                    if self.deadline:
                        self.deadline.check(wait)
                    self.sleep(wait)
            if self.deadline:
                self.deadline.check()
            reserve()
            if self.remaining_requests is not None:
                self.remaining_requests -= 1
            if self.min_interval_seconds:
                self._next_request = time.monotonic() + self.min_interval_seconds
            self.attempts += 1
            delay = 2 ** (attempt - 1)
            try:
                response = self.session.get(endpoint, params=params)
            except httpx.TransportError:
                if attempt == self.max_attempts:
                    raise CrawloraUnavailable(
                        "Crawlora network request failed"
                    ) from None
            else:
                status = response.status_code
                if 200 <= status < 300:
                    try:
                        payload = response.json(parse_float=Decimal)
                    except ValueError:
                        raise CrawloraError("Crawlora returned invalid JSON") from None
                    if isinstance(payload, dict) and payload.get("code") in (
                        401,
                        402,
                        403,
                        429,
                    ):
                        raise CrawloraUnavailable("Crawlora denied the request")
                    if (
                        not isinstance(payload, dict)
                        or payload.get("code") != 200
                        or not isinstance(payload.get("data"), dict)
                    ):
                        raise CrawloraError("Unexpected Crawlora response envelope")
                    self.successes += 1
                    return payload["data"]
                if status == 429 and not retry_rate_limit:
                    raise CrawloraUnavailable("Crawlora rate limit reached")
                if status not in self.RETRYABLE or attempt == self.max_attempts:
                    if status in {401, 402, 403, 429} or status >= 500:
                        raise CrawloraUnavailable(f"Crawlora returned HTTP {status}")
                    raise CrawloraError(f"Crawlora returned HTTP {status}")
                retry_after = response.headers.get("Retry-After", "")
                # A long server-requested wait is left for the next scheduled run.
                # Honor numeric delays; defer on HTTP-date or malformed values.
                if retry_after:
                    if not retry_after.isdigit() or int(retry_after) > 30:
                        raise CrawloraUnavailable("Crawlora requested a deferred retry")
                    delay = max(delay, int(retry_after))
            if self.deadline:
                self.deadline.check(delay)
            LOG.warning(
                "Transient Crawlora failure; retrying (%d/%d)",
                attempt,
                self.max_attempts,
            )
            self.sleep(delay)

        raise AssertionError("Retry loop exhausted unexpectedly")

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
