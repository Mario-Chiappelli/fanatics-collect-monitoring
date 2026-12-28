import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, DecimalException

from pydantic import ValidationError

from automation.clients.crawlora.fanatics.auctions import Auction, WeeklyLot, WeeklyPage
from automation.clients.crawlora.fanatics.client import FanaticsClient
from automation.clients.crawlora.fanatics.ladder import LadderCache
from automation.clients.pokemon_price_tracker.provider import TrackerProvider
from automation.competition.model import Competition
from automation.competition.service import CompetitionService
from automation.core.context import JobContext
from automation.core.deadline import RequestDeadline
from automation.core.exceptions import (
    BudgetExceeded,
    CrawloraError,
    CrawloraUnavailable,
)
from automation.jobs.fanatics.analysis import analyze, usd
from automation.jobs.fanatics.report import Opportunity, thumbnail
from automation.jobs.fanatics.state import PublicListing
from automation.market import MarketProvider
from automation.notifications.base import Notifier

from .config import AuctionConfig
from .discovery import (
    Bids,
    UnverifiedLot,
    check_bids,
    exclusion_reason,
    match_terms,
    query,
    select,
)
from .economics import (
    acquisition,
    capital_limit,
    competitive_bid,
    estimate,
    resale_target,
)
from .ranking import Scan
from .report import render

LOG = logging.getLogger(__name__)


Match = tuple[Auction, WeeklyLot, tuple[str, ...]]


def detail_priority(match: Match) -> Decimal:
    """Use indicative prices only to order checks. Equal prices retain discovery order."""
    lot = match[1]
    minimum = max(
        (price for quote in lot.quotes() if (price := usd(quote))), default=None
    )
    return minimum or usd(lot.current_price) or Decimal("Infinity")


@dataclass(frozen=True)
class CheckedLot:
    event: Auction
    terms: tuple[str, ...]
    item: Opportunity
    bids: Bids
    confirmed: bool

    def priority(self, cfg: AuctionConfig) -> Decimal:
        price = self.item.analysis.ladder if self.item.analysis else None
        if price and price < Decimal("1e12"):
            return estimate(self.bids.basis, price, cfg).markup
        return Decimal("-Infinity")


class AuctionJob:
    def __init__(
        self,
        config: AuctionConfig,
        client: FanaticsClient,
        market: MarketProvider | None,
        notifier: Notifier | None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        *,
        ladder: LadderCache | None = None,
        competition: CompetitionService | None = None,
    ):
        self.cfg = config
        self.client = client
        self.market = market
        self.notifier = notifier
        self.clock = clock
        self.ladder = ladder or LadderCache()
        self.competition = competition

    def execute(self, context: JobContext) -> None:
        start = time.monotonic()
        scan = Scan(self.clock())
        outcome = "failed"
        try:
            self._scan(scan)
            if not self.cfg.notify or (not context.dry_run and not scan.reportable):
                outcome = "skipped_mail"
                return
            if (
                self.competition
                and (scan.ranked or scan.uncertain)
                and (
                    not context.dry_run
                    or context.preview_report
                    or context.preview_notification
                )
            ):
                self._competition(scan, self.competition)
                if not context.dry_run and not scan.reportable:
                    outcome = "skipped_mail"
                    return
            report = render(scan, self.cfg, context.dry_run)
            if context.dry_run:
                context.emit_preview(report)
                outcome = "preview"
            else:
                if not self.notifier:
                    raise RuntimeError("Missing auction notifier")
                self.notifier.send(report)
                outcome = "sent"
        finally:
            self._summary(context.logger, scan, outcome, time.monotonic() - start)

    def _competition(self, scan: Scan, service: CompetitionService) -> None:
        remaining = self.cfg.max_results
        for group in (scan.ranked, scan.uncertain):
            for i, row in enumerate(group[:remaining]):
                item = row.item
                listing = item.listing
                remaining -= 1
                if row.stale:
                    continue
                report = service.analyze(
                    title=listing.title,
                    year=listing.year,
                    grader=item.grader,
                    grade=listing.grade,
                    listing_id=listing.id,
                    target=resale_target(row.bids.basis, self.cfg),
                    reference=row.competition_reference(
                        service.cfg.min_reference_sales
                    ),
                )
                group[i] = replace(row, item=replace(item, competition=report))
        # Additional requests can outlive a bid or event. Recheck before displaying guidance.
        scan.finalize(self.clock(), self.cfg)
        remaining = self.cfg.max_results
        for group in (scan.ranked, scan.uncertain):
            for i, row in enumerate(group[:remaining]):
                result = row.item.competition
                bid = None
                if not result or row.stale:
                    result = Competition(
                        resale_target(row.bids.basis, self.cfg),
                        None,
                        "unavailable",
                        "Recheck the stale lot price"
                        if row.stale
                        else "Not evaluated before the ranking changed",
                    )
                else:
                    result = service.current(result)
                    if group is scan.ranked:
                        bid = competitive_bid(
                            result, self.cfg, row.bids.minimum or row.bids.basis
                        )
                        if bid and row.bids.current and bid <= row.bids.current:
                            bid = None
                group[i] = replace(
                    row, item=replace(row.item, competition=result), adjusted_bid=bid
                )
                remaining -= 1

    def _summary(
        self, logger: logging.Logger, scan: Scan, outcome: str, duration: float
    ) -> None:
        transport = self.client.client
        logger.info(
            "auction run=%s utc=%s outcome=%s seconds=%.3f events=%r discovered=%d "
            "examined=%d duplicates=%d excluded_search=%d excluded_budget=%d invalid=%d "
            "matched_lots=%d details=%d evaluated=%d enriched=%d excluded_valuation=%d qualified=%d uncertain=%d "
            "ladder_prices=%d ladder_cache_hits=%d crawlora_attempts=%d crawlora_estimated_credits=%d monthly_remaining=%s partial=%r",
            scan.execution_id,
            scan.now.isoformat(),
            outcome,
            duration,
            [event.urn for event in scan.events],
            scan.discovered,
            scan.examined,
            scan.duplicates,
            scan.excluded_search,
            scan.excluded_budget,
            scan.invalid,
            scan.matched_lots,
            scan.details,
            scan.evaluated,
            scan.enriched,
            scan.excluded_valuation,
            len(scan.ranked),
            len(scan.uncertain),
            len(scan.ladder_prices),
            len(scan.cached_ladder),
            transport.attempts,
            transport.successes,
            transport.remaining_budget(),
            sorted(scan.partial),
        )
        if isinstance(self.market, TrackerProvider):
            provider = self.market
            budget = provider.client.budget
            logger.info(
                "auction run=%s unique_identities=%d matched=%d unmatched=%d "
                "cache_hits=%d cache_misses=%d cache_reuse=%d tracker_reported=%d "
                "tracker_estimated=%d daily_remaining=%s",
                scan.execution_id,
                len(provider.seen),
                provider.matched,
                provider.unmatched,
                provider.cache_hits,
                provider.cache_misses,
                provider.duplicates,
                budget.reported,
                budget.estimated,
                budget.left,
            )
        else:
            logger.info(
                "auction run=%s tracker=disabled_or_unavailable tracker_credits=0 daily_remaining=unknown",
                scan.execution_id,
            )

    def scan(self) -> Scan:
        scan = Scan(self.clock())
        return self._scan(scan)

    def _scan(self, scan: Scan) -> Scan:
        now = scan.now
        if capital_limit(self.cfg) <= 0:
            scan.partial.add("Budget cannot cover a positive bid")
            return scan
        # Include Actions checkout and installation in the 30-minute window.
        started = os.getenv("AUCTION_JOB_STARTED_AT")
        elapsed = max(0.0, time.time() - int(started)) if started else 0.0
        deadline = RequestDeadline(
            time.monotonic() + 30 * 60 - elapsed,
            "30-minute auction scan cutoff reached",
        )
        self.client.client.deadline = deadline
        if isinstance(self.market, TrackerProvider):
            self.market.client.deadline = deadline
        matches: dict[str, Match] = {}
        checked: list[CheckedLot] = []
        try:
            events = []
            for row in self.client.auctions():
                try:
                    event = Auction.model_validate(row)
                except ValidationError:
                    scan.partial.add("Invalid event metadata")
                    continue
                if (
                    event.status == "LIVE"
                    and event.marketplace == "WEEKLY"
                    and not event.closing(now)
                ):
                    scan.partial.add("Unconfirmed event window")
                events.append(event)
            scan.events = select(events, now, self.cfg)
            if scan.events and self.cfg.verified_search_price == "unverified":
                scan.partial.add("Price basis pending live verification")
            self._search(scan, matches)
            self._enrich(scan, matches, checked)
        except BudgetExceeded as exc:
            scan.partial.add(str(exc) or "Request budget reached")
        except CrawloraError as exc:
            stage = "Event discovery" if not scan.events else "Auction scan"
            scan.partial.add(f"{stage} · {exc}")
        except ValidationError:
            scan.partial.add("Invalid auction response")
        self._value(scan, checked, deadline)
        if deadline.stopped:
            scan.partial.add(deadline.reason)
        now = self.clock()
        self.ladder.flush(now)
        # Preserve unresolved matches even if the provider stopped during pagination.
        for event, lot, _ in sorted(matches.values(), key=detail_priority):
            price = usd(lot.current_price)
            if not event.closing(now):
                scan.partial.add("Event window expired during scan")
                continue
            if price is not None and price > self.cfg.maximum_acquisition_cost:
                continue
            scan.unchecked.append(lot)
            if lot.id not in scan.ladder_prices:
                cached = self.ladder.read(lot.title, now)
                if cached:
                    scan.ladder_prices[lot.id] = cached
                    scan.cached_ladder.add(lot.id)
        scan.finalize(now, self.cfg)
        return scan

    def _search(self, scan: Scan, matches: dict[str, Match]) -> None:
        seen = set()
        cfg = self.cfg
        pending = list(scan.events)
        # Round-robin pages so a large auction cannot consume every search page.
        for page in range(1, 25):
            for event in pending.copy():
                if scan.examined >= cfg.max_listings:
                    scan.partial.add("Listing limit")
                    return
                search = query(event, page, cfg)
                try:
                    result = self.client.search(search)
                except CrawloraUnavailable:
                    raise
                except CrawloraError as exc:
                    scan.partial.add(f"Search · {exc}")
                    pending.remove(event)
                    continue
                except ValueError:
                    scan.partial.add("Invalid search page")
                    pending.remove(event)
                    continue
                if not isinstance(result, WeeklyPage):
                    raise CrawloraError("Wrong search response type")
                received = len(result.results) + result.invalid_rows
                scan.discovered += received
                if result.invalid_rows:
                    scan.partial.add("Malformed search rows")
                    skipped = min(result.invalid_rows, cfg.max_listings - scan.examined)
                    scan.examined += skipped
                    scan.invalid += skipped
                if received < result.per_page and page < result.total_pages:
                    scan.partial.add("Short search page")
                if not received or page >= result.total_pages:
                    pending.remove(event)
                    if (page - 1) * result.per_page + received < result.total or (
                        page > 1 and not received
                    ):
                        scan.partial.add("Incomplete page")
                for lot in result.results:
                    if scan.examined >= cfg.max_listings:
                        scan.partial.add("Listing limit")
                        return
                    scan.examined += 1
                    if reason := exclusion_reason(lot, search):
                        scan.rejected(
                            lot.title,
                            usd(lot.current_price),
                            reason,
                        )
                        scan.excluded_search += 1
                        continue
                    key = (lot.marketplace, lot.id)
                    if key in seen:
                        scan.duplicates += 1
                        scan.partial.add("Duplicate rows may limit coverage")
                        continue
                    seen.add(key)
                    terms = match_terms(lot.title, cfg.search_terms)
                    if not terms:
                        scan.rejected(
                            lot.title, usd(lot.current_price), "No matching title term"
                        )
                        scan.excluded_search += 1
                        continue
                    if (
                        search.max_price is not None
                        and lot.current_price
                        and lot.current_price.amount > search.max_price
                    ) or any(
                        quote and quote.amount > capital_limit(cfg)
                        for quote in lot.quotes()
                    ):
                        scan.rejected(
                            lot.title, usd(lot.current_price), "Over acquisition cap"
                        )
                        scan.excluded_budget += 1
                        continue
                    matches[lot.id] = (event, lot, terms)
                    scan.matched_lots += 1
            if not pending:
                return
        scan.partial.add("Pagination limit")

    def _enrich(
        self, scan: Scan, matches: dict[str, Match], checked: list[CheckedLot]
    ) -> None:
        ordered = sorted(matches.values(), key=detail_priority)
        if len(ordered) > self.cfg.max_details:
            scan.partial.add("Detail limit")
        for event, lot, terms in ordered[: self.cfg.max_details]:
            attempts = self.client.client.attempts
            try:
                result = self._lot(scan, event, lot, terms)
                if result:
                    checked.append(result)
                del matches[lot.id]
            except CrawloraUnavailable:
                raise
            except (CrawloraError, ValueError, DecimalException) as exc:
                reason = "Invalid lot details"
                if isinstance(exc, ValidationError):
                    error = exc.errors(include_input=False, include_url=False)[0]
                    field = ".".join(map(str, error["loc"]))
                    reason = f"Invalid detail field · {field}"
                elif isinstance(exc, (UnverifiedLot, CrawloraError)):
                    reason = str(exc)
                scan.rejected(lot.title, usd(lot.current_price), reason)
                scan.invalid += 1
                scan.partial.add("Unverified rows or details")
            finally:
                if self.client.client.attempts > attempts:
                    scan.details += 1

    def _lot(
        self, scan: Scan, event: Auction, lot: WeeklyLot, terms: tuple[str, ...]
    ) -> CheckedLot | None:
        detail = self.client.weekly_detail(lot.id)
        # Keep the photo even if a later bid check leaves this lot unverified.
        for source in detail.images:
            if photo := thumbnail(source):
                lot.image_primary = photo
                break
        observed = self.clock()
        if detail.is_closed or detail.sold_for:
            scan.rejected(lot.title, usd(lot.current_price), "Lot closed or inactive")
            scan.excluded_search += 1
            return None
        # A failed secondary check must never restore an unaffordable lot.
        quotes = (detail.current_bid, detail.starting_price, *detail.quotes())
        if any(
            quote and usd(quote) and quote.amount > capital_limit(self.cfg)
            for quote in quotes
        ):
            scan.rejected(lot.title, usd(lot.current_price), "Over acquisition cap")
            scan.excluded_budget += 1
            return None
        status = (detail.status or "").strip().upper().removeprefix("STATUS_")
        if status in {
            "CLOSED",
            "SOLD",
            "PREVIEW",
            "CANCELLED",
            "CANCELED",
            "ENDED",
            "INACTIVE",
            "WITHDRAWN",
            "REMOVED",
            "DELETED",
            "EXPIRED",
            "UNSOLD",
            "SUSPENDED",
            "PENDING",
            "DRAFT",
        }:
            scan.rejected(lot.title, usd(lot.current_price), "Lot closed or inactive")
            scan.excluded_search += 1
            return None
        confirmed = status in {"LIVE", "LISTED", "ACTIVE", "OPEN"}
        if not confirmed:
            # A live search and explicit open flag allow comparisons only.
            # Keep unfamiliar statuses out of bidding recommendations.
            token = (
                status
                if status.isascii()
                and status.replace("_", "").isalnum()
                and len(status) <= 32
                else "OTHER"
            )
            if detail.is_closed is not False:
                raise UnverifiedLot(f"Unconfirmed lot status · {token}")
            scan.partial.add(f"Verify lot status · {token}")
        if detail.auction and (
            detail.auction.urn != event.urn
            or detail.auction.status in {"CLOSED", "SOLD", "CANCELLED", "PREVIEW"}
        ):
            scan.excluded_search += 1
            return None
        if not detail.auction or not detail.auction.closing(observed):
            raise UnverifiedLot("Cannot confirm active auction")
        if (
            detail.auction.starts_at != event.starts_at
            or detail.auction.ends_at != event.ends_at
        ):
            raise UnverifiedLot("Event window changed")
        if detail.title and detail.title.strip() != lot.title.strip():
            scan.excluded_search += 1
            return None
        fresh = usd(detail.card_ladder.estimated_value) if detail.card_ladder else None
        if fresh and fresh < Decimal("1e12"):
            scan.ladder_prices[lot.id] = fresh
            self.ladder.record(lot.title, fresh, observed)
        bids = check_bids(lot, detail, self.cfg)
        if not bids:
            scan.rejected(lot.title, usd(lot.current_price), "Over acquisition cap")
            scan.excluded_budget += 1
            return None
        bids = replace(bids, observed_at=observed)
        cost = acquisition(bids.basis, self.cfg)
        analysis = analyze(detail, cost, observed, 90)
        listing = PublicListing(
            id=lot.id,
            title=lot.title,
            price=bids.basis,
            url=f"https://www.fanaticscollect.com/weekly/{lot.id}",
            grade=lot.grade,
            year=lot.year,
        )
        item = Opportunity(
            listing,
            analysis=analysis,
            grader=lot.grading_service,
            image_url=thumbnail(lot.image_primary),
        )
        return CheckedLot(detail.auction, terms, item, bids, confirmed)

    def _value(
        self, scan: Scan, checked: list[CheckedLot], deadline: RequestDeadline
    ) -> None:
        # Resolve missing references after the last detail. A later copy of the
        # same card can supply a fresh price even for an earlier listing.
        now = max(
            (row.bids.observed_at or scan.now for row in checked), default=scan.now
        )
        for index, row in enumerate(checked):
            listing = row.item.listing
            analysis = row.item.analysis
            if analysis is None or listing.id in scan.ladder_prices:
                continue
            cached = self.ladder.read(listing.title, now)
            if cached is not None:
                scan.ladder_prices[listing.id] = cached
                scan.cached_ladder.add(listing.id)
                item = replace(row.item, analysis=replace(analysis, ladder=cached))
                checked[index] = replace(row, item=item)
        # Complete discovery before committing scarce tracker lookups.
        if self.cfg.benchmark == "ladder":
            checked.sort(key=lambda row: row.priority(self.cfg), reverse=True)
        for row in checked:
            item = row.item
            if self.market and deadline.allows():
                try:
                    provider = self.market
                    title = item.listing.title
                    if isinstance(provider, TrackerProvider):
                        now = self.clock()
                        stale = now - (row.bids.observed_at or scan.now) >= timedelta(
                            seconds=self.cfg.bid_freshness_seconds
                        )
                        cache_only = (
                            not row.event.closing(now)
                            or stale
                            or (
                                self.cfg.benchmark == "ladder"
                                and row.priority(self.cfg) < self.cfg.minimum_markup
                            )
                        )
                        market = provider.lookup(title, now, cache_only=cache_only)
                    else:
                        market = provider.lookup(title, scan.now)
                    item = replace(item, market=market)
                except Exception as exc:  # noqa: BLE001 - optional provider isolation
                    LOG.warning("Auction tracker unavailable (%s)", type(exc).__name__)
                    scan.partial.add("Tracker unavailable")
            scan.evaluate(
                row.event,
                row.terms,
                item,
                row.bids,
                self.cfg,
                status_confirmed=row.confirmed,
            )
