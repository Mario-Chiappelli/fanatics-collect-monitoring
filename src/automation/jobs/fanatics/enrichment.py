from collections.abc import Callable
from datetime import datetime, timedelta

from pydantic import AwareDatetime, BaseModel, TypeAdapter, ValidationError

from automation.clients.crawlora.fanatics.ladder import LadderCache
from automation.clients.crawlora.fanatics.models import ListingDetail
from automation.core.context import JobContext
from automation.core.exceptions import (
    CrawloraError,
    CrawloraUnavailable,
    DetailBudgetExceeded,
)

from .analysis import Analysis, acquisition_cost, analyze, usd
from .config import DealMonitorConfig
from .state import PublicListing

FAILURE_COOLDOWN = timedelta(minutes=90)


class CachedDetail(BaseModel):
    fetched_at: AwareDatetime
    detail: ListingDetail | None  # None records a listing-specific failure.


CACHE = TypeAdapter(dict[str, CachedDetail])


def check_fresh_detail(detail: ListingDetail, item: PublicListing) -> None:
    # Availability and price are volatile. Valuations and vault metadata are reused across scans.
    if detail.is_closed or (
        detail.status is not None
        and detail.status.strip().upper() not in {"BO_STATUS_LISTED", "LIVE", "LISTED"}
    ):
        raise CrawloraError("Listing no longer available")
    if detail.asking_price is not None and usd(detail.asking_price) != item.price:
        raise CrawloraError("Listing price changed")


def load_analyses(
    candidates: list[PublicListing],
    fetch: Callable[[str], ListingDetail],
    context: JobContext,
    config: DealMonitorConfig,
    now: datetime,
    actionable: set[str],
    ladder: LadderCache | None = None,
) -> dict[str, Analysis]:
    settings = config.enrichment
    ttl = timedelta(hours=settings.cache_hours)
    stored = CACHE.validate_python(context.storage.read("listing_details", default={}))
    cache = {}
    failures = {}
    for key, entry in stored.items():
        age = now - entry.fetched_at
        if age < timedelta(0):
            continue
        if entry.detail is None and age < timedelta(days=7):
            failures[key] = entry.fetched_at
            cache[key] = entry
        elif entry.detail is not None and key == entry.detail.id and age < ttl:
            cache[key] = entry

    requests = deferred = 0
    paused = False
    results = {}
    # Prioritize untried IDs, then retry the oldest failures first.
    ordered = sorted(
        candidates, key=lambda c: (c.id in failures, failures.get(c.id, now))
    )
    try:
        for item in ordered:
            current = cache.get(item.id)
            detail = current.detail if current else None
            if detail is None:
                if item.id not in actionable:
                    continue
                cooling = current and now - current.fetched_at < FAILURE_COOLDOWN
                if paused or cooling or requests >= settings.max_requests_per_run:
                    deferred += 1
                    continue
                requests += 1
                try:
                    detail = fetch(item.id)
                    check_fresh_detail(detail, item)
                except DetailBudgetExceeded:
                    context.logger.info(
                        "Daily listing allowance exhausted, using cached details"
                    )
                    paused = True
                    deferred += 1
                    continue
                except CrawloraUnavailable:
                    context.logger.warning(
                        "Provider unavailable, using cached details only"
                    )
                    paused = True
                    deferred += 1
                    continue
                except (CrawloraError, ValidationError):
                    context.logger.warning(
                        "Listing detail unavailable or changed, deferring alert"
                    )
                    cache[item.id] = CachedDetail(fetched_at=now, detail=None)
                    deferred += 1
                    continue
                cache[item.id] = CachedDetail(fetched_at=now, detail=detail)
            cost = acquisition_cost(
                item.price, config.notifications.acquisition_fee_rate
            )
            results[item.id] = analyze(detail, cost, now, settings.lookback_days)
            if (
                ladder
                and not context.dry_run
                and item.grade == 10
                and config.search.grading_service == "PSA"
                and config.search.sub_category == "Pokémon (English)"
            ):
                # Reusing a seven-day detail must not renew a 24-hour quote.
                ladder.record(
                    item.title, results[item.id].ladder, cache[item.id].fetched_at
                )
    finally:
        if ladder and not context.dry_run:
            ladder.flush(now)
        # Keep successful lookups even if the shared attempt budget runs out.
        if not context.dry_run and cache != stored:
            context.storage.write(
                "listing_details", CACHE.dump_python(cache, mode="json")
            )
    context.logger.info("Detail requests=%d deferred=%d", requests, deferred)
    return results
