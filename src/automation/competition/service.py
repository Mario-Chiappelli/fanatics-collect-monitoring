"""Private cross-job observations, separate daily reservations, per-run deduplication."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from pydantic import Field

from automation.clients.crawlora.fanatics.client import FanaticsClient
from automation.core.config import StrictConfig
from automation.core.deadline import RequestDeadline
from automation.core.exceptions import (
    BudgetExceeded,
    CrawloraError,
    CrawloraUnavailable,
)
from automation.storage.private import DocumentStore

from .model import (
    Competition,
    CompetitionConfig,
    Identity,
    Observation,
    Reference,
    evaluate,
)
from .search import identify, query_for, search

LOG = logging.getLogger(__name__)
Job = Literal["buy_now", "auction"]


class Reservations(StrictConfig):
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    cards: set[str] = Field(default_factory=set)


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


class CompetitionStore:
    def __init__(self, store: DocumentStore, cfg: CompetitionConfig, job: Job):
        self.store = store
        self.cfg = cfg
        self.job = job

    def reserve(self, key: Identity, now: datetime) -> bool:
        day = now.astimezone(ZoneInfo(self.cfg.timezone)).date().isoformat()
        token = digest(key.model_dump_json())
        with self.store.transaction("competition_daily_" + self.job) as raw:
            usage = Reservations.model_validate(raw) if raw else Reservations(day=day)
            if usage.day > day or not self.cfg.daily_cards:
                return False
            if usage.day < day:
                usage = Reservations(day=day)
            if token not in usage.cards and len(usage.cards) >= self.cfg.daily_cards:
                return False
            usage.cards.add(token)
            raw.update(day=day, cards=sorted(usage.cards))
        return True

    def document(self, key: Identity) -> str:
        scope = f"v1:USD:{self.cfg.max_pages}:{query_for(key).model_dump_json()}"
        return "competition_" + digest(scope + key.model_dump_json())

    def read(self, key: Identity) -> Observation | None:
        with self.store.transaction(self.document(key)) as raw:
            return Observation.model_validate(raw) if raw else None

    def write(self, key: Identity, obs: Observation) -> None:
        with self.store.transaction(self.document(key)) as raw:
            if not raw or Observation.model_validate(raw).observed < obs.observed:
                raw.update(obs.model_dump(mode="json"))


@dataclass(frozen=True)
class Lookup:
    observation: Observation | None = None
    cached: bool = False
    error: str = ""
    budget: bool = False


class CompetitionService:
    def __init__(
        self,
        client: FanaticsClient,
        store: DocumentStore | None,
        cfg: CompetitionConfig,
        job: Job,
        *,
        dry_run: bool,
        force: bool = False,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.client = client
        self.cfg = cfg
        self.state = CompetitionStore(store, cfg, job) if store else None
        self.dry_run = dry_run
        self.force = force and job == "auction"
        self.clock = clock
        self.memo: dict[str, Lookup] = {}
        self.attempts = 0
        self.paused = False
        self.exhausted = False
        self.deadline: RequestDeadline | None = None

    def _lookup(self, key: Identity) -> Lookup:
        state = self.state
        if not state:
            return Lookup(error="Private competition storage unavailable")
        transport = self.client.client
        if not self.deadline:
            end = time.monotonic() + self.cfg.max_seconds
            if transport.deadline:
                end = min(end, transport.deadline.expires_at)
            self.deadline = RequestDeadline(end, "Competitive search cutoff")
        if not self.deadline.allows():
            return Lookup(error="Competitive search time limit reached", budget=True)
        saved = state.read(key) if self.cfg.cache_hours and not self.force else None
        now = self.clock()
        if saved and timedelta(0) <= now - saved.observed < timedelta(
            hours=self.cfg.cache_hours
        ):
            return Lookup(saved, True)
        if self.paused:
            return Lookup(error="Search service unavailable")
        remaining = self.cfg.max_attempts - self.attempts
        if (
            self.exhausted
            or remaining <= 0
            or transport.remaining_requests == 0
            or (transport.deadline and not transport.deadline.allows())
        ):
            return Lookup(
                saved, bool(saved), "Request budget or time limit reached", True
            )
        if not state.reserve(key, now):
            return Lookup(saved, bool(saved), "Daily competition budget reached", True)
        original_deadline = transport.deadline
        transport.deadline = self.deadline
        before = transport.attempts
        original = transport.remaining_requests
        transport.remaining_requests = (
            min(original, remaining) if original is not None else remaining
        )
        try:
            obs = search(self.client, key, self.cfg.max_pages, now)
        except BudgetExceeded:
            self.exhausted = True
            return Lookup(saved, bool(saved), "Crawlora budget reached", True)
        except CrawloraUnavailable:
            self.paused = True
            return Lookup(error="Marketplace search unavailable")
        finally:
            transport.deadline = original_deadline
            spent = transport.attempts - before
            self.attempts += spent
            transport.remaining_requests = (
                original - spent if original is not None else None
            )
        if obs.reason == "Pagination interrupted":
            self.paused = True
        if obs.complete and self.cfg.cache_hours and not self.dry_run:
            state.write(key, obs)
        return Lookup(obs)

    def current(self, result: Competition) -> Competition:
        """Recheck the original observation at delivery after other lookups."""
        obs = result.observation
        if obs and result.status == "complete" and self.cfg.cache_hours:
            age = self.clock() - obs.observed
            if not timedelta(0) <= age < timedelta(hours=self.cfg.cache_hours):
                return Competition(
                    result.target,
                    result.identity,
                    "expired",
                    "Observation expired during scan",
                    result.cached,
                    obs,
                )
        return result

    def analyze(
        self,
        *,
        title: str,
        year: int | None,
        grader: str | None,
        grade: Decimal | None,
        listing_id: str,
        target: Decimal,
        reference: Reference | None = None,
    ) -> Competition:
        key = identify(title, year, grader, grade)
        if not key:
            return Competition(target, None, "unavailable", "Card identity unconfirmed")
        token = key.model_dump_json()
        if token not in self.memo:
            try:
                self.memo[token] = self._lookup(key)
            except (
                httpx.HTTPError,
                ValueError,
                RuntimeError,
                OSError,
                CrawloraError,
                KeyError,
                TypeError,
            ) as exc:
                LOG.warning(
                    "competition event=unavailable reason=%s", type(exc).__name__
                )
                self.memo[token] = Lookup(error="Search or private storage unavailable")
        result = self.memo[token]
        obs = result.observation
        LOG.info(
            "competition event=lookup cached=%s attempts=%d status=%s",
            result.cached,
            self.attempts,
            result.error or (obs.reason if obs and obs.reason else "complete"),
        )
        if result.error or not obs:
            return Competition(
                target,
                key,
                "expired" if obs else "budget" if result.budget else "unavailable",
                result.error,
                result.cached,
                obs,
            )
        return self.current(
            evaluate(
                key, obs, listing_id, target, self.cfg, reference, cached=result.cached
            )
        )
