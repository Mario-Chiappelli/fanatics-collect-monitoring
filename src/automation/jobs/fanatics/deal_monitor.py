"""Business logic: qualify, observe, deduplicate and notify."""

import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Protocol

from pydantic import TypeAdapter

from automation.clients.crawlora.fanatics.client import SearchBatch
from automation.clients.crawlora.fanatics.queries import SearchQuery
from automation.core.context import JobContext
from automation.market import MarketProvider, MarketResult
from automation.notifications.base import Notifier

from .config import DealMonitorConfig
from .enrichment import load_analyses
from .filters import matches
from .formatter import Opportunity, format_opportunities
from .state import AlertRecord, DealState, PriceEvent, PublicListing, Scan, Sighting

EVENTS = TypeAdapter(list[PriceEvent])


class SearchClient(Protocol):
    def collect(self, query: SearchQuery, max_pages: int = 1) -> SearchBatch: ...


def utc_now() -> datetime:
    return datetime.now(UTC)


class DealMonitorJob:
    def __init__(
        self,
        config: DealMonitorConfig,
        client: SearchClient,
        notifier: Notifier | None,
        clock: Callable[[], datetime] = utc_now,
        *, market: MarketProvider | None = None,
    ):
        self.config = config
        self.client = client
        self.notifier = notifier
        self.clock = clock
        self.market = market

    def execute(self, context: JobContext) -> None:
        state = DealState.model_validate(context.storage.read("state", default={}))
        batch = self.client.collect(
            self.config.search, self.config.execution.max_pages
        )
        now = self.clock()
        timestamp = now.isoformat()
        qualified = [
            PublicListing.from_listing(listing)
            for listing in batch.listings
            if matches(listing, self.config.search)
        ]

        threshold = self.config.notifications.price_drop_threshold
        candidates = []
        for item in qualified:
            alert = state.notification_history.get(item.id)
            if alert is None or item.price <= alert.last_notified_price * (1 - threshold):
                candidates.append(item)

        require_vault = self.config.search.require_vault
        enrich_alerts = self.config.enrichment.enabled and self.config.notifications.enabled
        lookups = list(candidates) if enrich_alerts or require_vault else []
        actionable = {item.id for item in lookups}
        if require_vault:
            # Keep tracking previously alerted items only while evidence is fresh.
            lookups = qualified
        analyses = {}
        if lookups:
            fetch = getattr(self.client, "get_listing", None)
            if not callable(fetch):
                raise TypeError("Vault verification and enrichment require a detail client")
            analyses = load_analyses(lookups, fetch, context, self.config, now, actionable)

        if require_vault:
            verified = {key for key, result in analyses.items() if result.vaulted}
            qualified = [item for item in qualified if item.id in verified]
            candidates = [item for item in candidates if item.id in verified]

        opportunities: list[Opportunity] = []
        for item in candidates:
            result = analyses.get(item.id) if enrich_alerts else None
            if enrich_alerts and (result is None or not result.matches(self.config.enrichment)):
                continue
            alert = state.notification_history.get(item.id)
            previous_price = alert.last_notified_price if alert else None
            opportunities.append(Opportunity(item, previous_price, result))

        if self.market and self.config.notifications.enabled and opportunities:
            opportunities = self._market_findings(context, opportunities, batch, now)

        events: list[PriceEvent] = []
        for listing in qualified:
            previous = state.sightings.get(listing.id)
            previous_price = previous.listing.price if previous else None
            event = None
            if previous is None:
                event = "discovered"
            elif previous_price != listing.price:
                event = "price_changed"
            elif previous.listing.great_price != listing.great_price:
                event = "deal_changed"
            if event is not None:
                events.append(PriceEvent.model_validate({
                    "timestamp": timestamp, "listing": listing,
                    "previous_price": previous_price, "event": event,
                }))

            state.sightings[listing.id] = Sighting(
                listing=listing,
                first_seen=previous.first_seen if previous else timestamp,
                last_seen=timestamp,
            )

        state.active_listing_ids = [item.id for item in qualified]
        state.last_scan = Scan(
            timestamp=timestamp,
            pages_fetched=batch.pages_fetched,
            provider_reported_total=batch.reported_total,
            complete=batch.complete,
            returned=len(batch.listings),
            matching=len(qualified),
        )
        context.logger.info(
            "Returned=%d matched=%d opportunities=%d pages=%d reported_total=%d complete=%s",
            len(batch.listings), len(qualified), len(opportunities),
            batch.pages_fetched, batch.reported_total, batch.complete,
        )
        if not batch.complete:
            context.logger.warning("Partial search coverage; missing IDs are not evidence of sale")

        if context.dry_run:
            if context.preview_report is not None and self.config.notifications.enabled:
                summary = (
                    f"{context.job_id} | {timestamp}\n"
                    f"Returned: {len(batch.listings)} | Matched: {len(qualified)} | "
                    f"New or repriced alerts: {len(opportunities)}\n"
                    "Preview only. Notification history is unchanged."
                )
                if not batch.complete:
                    summary += "\nSearch coverage was partial."
                findings = "No new or repriced listings qualified for an alert in this scan."
                if opportunities:
                    findings = format_opportunities(
                        context.job_id, opportunities, self.config.notifications
                    ).body
                context.preview_report(f"{summary}\n\n{findings}")
            context.logger.info("Preview only: no job state changes")
            return

        # Record public price history before updating the snapshot. One monthly shard
        # keeps history rewrites bounded. State/history are not a multi-file transaction.
        if events:
            key = f"price_history_{now:%Y_%m}"
            history = EVENTS.validate_python(context.storage.read(key, default=[]))
            history.extend(events)
            context.storage.write(key, EVENTS.dump_python(history, mode="json"))

        # Persist observations even if the notification transport subsequently fails.
        context.storage.write("state", state.model_dump(mode="json"))

        if opportunities and self.config.notifications.enabled:
            if self.notifier is None:
                raise RuntimeError("Notification transport was not configured")
            self.notifier.send(format_opportunities(
                context.job_id, opportunities, self.config.notifications
            ))
            for opportunity in opportunities:
                item = opportunity.listing
                state.notification_history[item.id] = AlertRecord(
                    last_notified_price=item.price,
                    last_notified_at=timestamp,
                )
            # Only mark alerts delivered after SMTP accepts the message.
            context.storage.write("state", state.model_dump(mode="json"))
            context.logger.info("Email accepted; notification history updated")

    def _market_findings(
        self, context: JobContext, opportunities: list[Opportunity], batch: SearchBatch, now: datetime
    ) -> list[Opportunity]:
        assert self.market is not None
        started = time.monotonic()
        originals = {item.id: item for item in batch.listings}
        findings = []
        enriched = 0
        for opportunity in opportunities:
            listing = originals[opportunity.listing.id]
            result = MarketResult(provider=self.market.name)
            if (listing.grade == 10 and (listing.grading_service or "").upper() == "PSA"
                    and self.config.search.sub_category == "Pokémon (English)"):
                try:
                    result = self.market.lookup(opportunity.listing.title, now)
                except Exception as exc:  # noqa: BLE001 - optional provider boundary
                    context.logger.warning("market event=failure reason=%s", type(exc).__name__)
            enriched += int(result.data is not None)
            findings.append(replace(opportunity, market=result))
        context.logger.info(
            "market enriched=%d unavailable=%d seconds=%.3f",
            enriched, len(opportunities) - enriched, time.monotonic() - started,
        )
        return findings
