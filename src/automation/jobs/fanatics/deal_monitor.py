"""Business logic: qualify, observe, deduplicate and notify."""

import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Protocol

from pydantic import TypeAdapter

from automation.clients.crawlora.fanatics.client import SearchBatch
from automation.clients.crawlora.fanatics.ladder import LadderCache
from automation.clients.crawlora.fanatics.queries import SearchQuery
from automation.competition.model import Reference
from automation.competition.service import CompetitionService
from automation.core.context import JobContext
from automation.market import MarketProvider, MarketResult
from automation.notifications.base import Notifier

from .analysis import trade_summary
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
        *,
        market: MarketProvider | None = None,
        ladder: LadderCache | None = None,
        competition: CompetitionService | None = None,
    ):
        self.config = config
        self.client = client
        self.notifier = notifier
        self.clock = clock
        self.market = market
        self.ladder = ladder
        self.competition = competition

    def execute(self, context: JobContext) -> None:
        state = DealState.model_validate(context.storage.read("state", default={}))
        batch = self.client.collect(self.config.search, self.config.execution.max_pages)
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
            if alert is None or item.price <= alert.last_notified_price * (
                1 - threshold
            ):
                candidates.append(item)

        require_vault = self.config.search.require_vault
        enrich_alerts = (
            self.config.enrichment.enabled and self.config.notifications.enabled
        )
        lookups = list(candidates) if enrich_alerts or require_vault else []
        actionable = {item.id for item in lookups}
        if require_vault:
            # Keep tracking previously alerted items only while evidence is fresh.
            lookups = qualified
        analyses = {}
        if lookups:
            fetch = getattr(self.client, "get_listing", None)
            if not callable(fetch):
                raise TypeError(
                    "Vault verification and enrichment require a detail client"
                )
            analyses = load_analyses(
                lookups, fetch, context, self.config, now, actionable, self.ladder
            )

        if require_vault:
            verified = {key for key, result in analyses.items() if result.vaulted}
            qualified = [item for item in qualified if item.id in verified]
            candidates = [item for item in candidates if item.id in verified]

        originals = {item.id: item for item in batch.listings}
        opportunities: list[Opportunity] = []
        for item in candidates:
            result = analyses.get(item.id) if enrich_alerts else None
            if enrich_alerts and (
                result is None or not result.matches(self.config.enrichment)
            ):
                continue
            alert = state.notification_history.get(item.id)
            previous_price = alert.last_notified_price if alert else None
            source = originals[item.id]
            opportunities.append(
                Opportunity(
                    item,
                    previous_price,
                    result,
                    grader=source.grading_service,
                    image_url=source.image_primary or source.image_secondary,
                )
            )

        if self.market and self.config.notifications.enabled and opportunities:
            opportunities = self._market_findings(context, opportunities, now)

        if (
            self.competition
            and self.config.notifications.enabled
            and (
                not context.dry_run
                or context.preview_report
                or context.preview_notification
            )
        ):
            opportunities = self._competition(opportunities, self.competition)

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
                events.append(
                    PriceEvent.model_validate(
                        {
                            "timestamp": timestamp,
                            "listing": listing,
                            "previous_price": previous_price,
                            "event": event,
                        }
                    )
                )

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
            len(batch.listings),
            len(qualified),
            len(opportunities),
            batch.pages_fetched,
            batch.reported_total,
            batch.complete,
        )
        if not batch.complete:
            context.logger.warning(
                "Partial search coverage; missing IDs are not evidence of sale"
            )

        if context.dry_run:
            if (
                context.preview_report or context.preview_notification
            ) and self.config.notifications.enabled:
                context.emit_preview(
                    format_opportunities(
                        context.job_id,
                        opportunities,
                        self.config.notifications,
                        now,
                        preview=True,
                    )
                )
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
            self.notifier.send(
                format_opportunities(
                    context.job_id, opportunities, self.config.notifications, now
                )
            )
            for opportunity in opportunities:
                item = opportunity.listing
                state.notification_history[item.id] = AlertRecord(
                    last_notified_price=item.price,
                    last_notified_at=timestamp,
                )
            # Only mark alerts delivered after SMTP accepts the message.
            context.storage.write("state", state.model_dump(mode="json"))
            context.logger.info("Email accepted; notification history updated")

    def _competition(
        self, items: list[Opportunity], service: CompetitionService
    ) -> list[Opportunity]:
        cfg = self.config.notifications
        # Spend scarce lookups on supported discounts first. Preserve digest order.
        ordered = sorted(
            items,
            key=lambda x: (
                x.analysis is None or x.analysis.discount is None,
                -(x.analysis.discount or 0) if x.analysis else 0,
                x.listing.price,
                x.listing.id,
            ),
        )
        results = {}
        for item in ordered:
            listing = item.listing
            target = trade_summary(
                listing.price, cfg.acquisition_fee_rate, cfg.target_markup
            ).target
            reference = None
            data = item.analysis
            if (
                data
                and data.median_price
                and data.sales >= service.cfg.min_reference_sales
            ):
                reference = Reference(
                    f"Fanatics {data.days}d median", data.median_price
                )
            results[listing.id] = service.analyze(
                title=listing.title,
                year=listing.year,
                grader=item.grader,
                grade=listing.grade,
                listing_id=listing.id,
                target=target,
                reference=reference,
            )
        return [
            replace(item, competition=service.current(results[item.listing.id]))
            for item in items
        ]

    def _market_findings(
        self, context: JobContext, opportunities: list[Opportunity], now: datetime
    ) -> list[Opportunity]:
        assert self.market is not None
        started = time.monotonic()
        findings = []
        enriched = 0
        for opportunity in opportunities:
            listing = opportunity.listing
            result = MarketResult(provider=self.market.name)
            if (
                listing.grade == 10
                and (opportunity.grader or "").upper() == "PSA"
                and self.config.search.sub_category == "Pokémon (English)"
            ):
                try:
                    result = self.market.lookup(opportunity.listing.title, now)
                except Exception as exc:  # noqa: BLE001 - optional provider boundary
                    context.logger.warning(
                        "market event=failure reason=%s", type(exc).__name__
                    )
            enriched += int(result.data is not None)
            findings.append(replace(opportunity, market=result))
        context.logger.info(
            "market enriched=%d unavailable=%d seconds=%.3f",
            enriched,
            len(opportunities) - enriched,
            time.monotonic() - started,
        )
        return findings
