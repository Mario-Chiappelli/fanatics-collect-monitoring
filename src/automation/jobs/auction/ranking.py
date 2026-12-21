from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from automation.clients.crawlora.fanatics.auctions import Auction, WeeklyLot
from automation.clients.pokemon_price_tracker.cache import compatible
from automation.clients.pokemon_price_tracker.identity import parse_title
from automation.competition.model import Reference
from automation.jobs.fanatics.report import Opportunity

from .config import AuctionConfig
from .discovery import Bids
from .economics import Estimate, capital_limit, estimate, valuation_limit

BENCHMARKS = {
    "smart_price": "Smart price",
    "median_7d": "Tracker 7d median",
    "median": "Tracker median",
    "ladder": "Card Ladder",
    "fanatics": "Fanatics 90d median",
}


def divergent(prices: dict[str, Decimal]) -> bool:
    return bool(prices) and max(prices.values()) >= min(prices.values()) * Decimal(
        "1.20"
    )


@dataclass(frozen=True)
class Candidate:
    event: Auction
    terms: tuple[str, ...]
    item: Opportunity
    bids: Bids
    prices: dict[str, Decimal]
    ceilings: dict[str, Decimal]
    estimate: Estimate | None
    flags: tuple[str, ...]
    bid_source: str | None
    adjusted_bid: Decimal | None = None

    stale: bool = False

    def competition_reference(self, minimum_sales: int) -> Reference | None:
        source = self.bid_source
        if not source or not self.estimate or self.stale or divergent(self.prices):
            return None
        supported = source == "ladder"
        if source == "fanatics":
            supported = bool(
                self.item.analysis and self.item.analysis.sales >= minimum_sales
            )
        elif source in {"smart_price", "median_7d", "median"}:
            data = self.item.market.data if self.item.market else None
            supported = bool(
                data
                and data.confidence == "high"
                and not data.outlier
                and (data.count or 0) >= minimum_sales
            )
        return Reference(BENCHMARKS[source], self.prices[source]) if supported else None

    @property
    def effective_bid(self) -> Decimal | None:
        """Displayed hammer ceiling for the target markup, independent of capital."""
        return self.ceilings[self.bid_source] if self.bid_source else None

    def sort_key(self) -> tuple:
        data = self.item.market.data if self.item.market else None
        volume = (
            data.daily_volume_7d
            if data and data.daily_volume_7d is not None
            else Decimal(-1)
        )
        confidence = (
            {"high": 3, "medium": 2, "low": 1}.get((data.confidence or "").lower(), 0)
            if data
            else 0
        )
        updated = (data.updated_at or data.retrieved_at).timestamp() if data else 0
        return (
            -(self.estimate.markup if self.estimate else Decimal(0)),
            -volume,
            -confidence,
            -updated,
            self.item.listing.id,
        )


@dataclass
class Scan:
    now: datetime
    events: list[Auction] = field(default_factory=list)
    execution_id: str = field(default_factory=lambda: uuid4().hex)
    discovered: int = 0
    duplicates: int = 0
    excluded_search: int = 0
    excluded_budget: int = 0
    excluded_valuation: int = 0
    enriched: int = 0
    invalid: int = 0
    examined: int = 0
    matched_lots: int = 0
    details: int = 0
    evaluated: int = 0
    ranked: list[Candidate] = field(default_factory=list)
    uncertain: list[Candidate] = field(default_factory=list)
    partial: set[str] = field(default_factory=set)

    ladder_prices: dict[str, Decimal] = field(default_factory=dict)
    cached_ladder: set[str] = field(default_factory=set)
    unchecked: list[WeeklyLot] = field(default_factory=list)
    samples: list[tuple[str, Decimal | None, str]] = field(default_factory=list)
    reasons: dict[str, int] = field(default_factory=dict)

    @property
    def reportable(self) -> int:
        return len(self.ranked) + len(self.uncertain) + len(self.unchecked)

    def rejected(self, title: str, price: Decimal | None, reason: str) -> None:
        self.reasons[reason] = self.reasons.get(reason, 0) + 1
        if reason != "No matching title term" and len(self.samples) < 5:
            self.samples.append((" ".join(title.split())[:160], price, reason))

    def evaluate(
        self,
        event: Auction,
        terms: tuple[str, ...],
        item: Opportunity,
        bids: Bids,
        cfg: AuctionConfig,
        *,
        status_confirmed: bool = True,
    ) -> None:
        if bids.basis > capital_limit(cfg):
            self.excluded_budget += 1
            return
        self.evaluated += 1
        data = item.market.data if item.market else None
        identity = parse_title(item.listing.title)
        if data and (
            not identity
            or not compatible(identity, data.card)
            or data.grader.upper() != "PSA"
            or data.grade != 10
            or data.card.language != "english"
        ):
            self.partial.add("Incompatible tracker identity")
            item = replace(item, market=None)
            data = None
        if data:
            self.enriched += 1
        refs = {
            k: getattr(data, k, None) for k in ("smart_price", "median_7d", "median")
        }
        if item.analysis:
            refs.update(
                ladder=item.analysis.ladder, fanatics=item.analysis.median_price
            )
        prices = {
            k: v for k, v in refs.items() if v is not None and 0 < v < Decimal("1e12")
        }
        flags: list[str] = []
        unsupported: set[str] = set()
        if item.listing.id in self.cached_ladder:
            flags.append("Card Ladder · cached")
        if not data and cfg.pokemon_price_tracker.enabled and cfg.benchmark != "ladder":
            self.partial.add("Tracker coverage incomplete")
        if data:
            if item.market and item.market.stale:
                flags.append("Stale tracker data")
                self.partial.add("Stale tracker data")
                unsupported.update(("smart_price", "median_7d", "median"))
            if data.outlier:
                flags.append("Smart price outlier")
                unsupported.add("smart_price")
            if (data.trend or "").lower() == "down":
                flags.append("Downward trend")
            if (data.confidence or "").lower() == "low":
                flags.append("Low confidence")
        if divergent(prices):
            flags.append("References differ by ≥20%")
        ceilings = {
            k: valuation_limit(v, cfg)
            for k, v in prices.items()
            if k not in unsupported
        }
        # A reference ceiling is useful even when status prevents ranking.
        source = next(
            (key for key in (cfg.benchmark, "ladder") if key in ceilings), None
        )
        if source and bids.basis > ceilings[source]:
            flags.append("Above effective max bid")
        trade = None
        if not status_confirmed:
            flags.append("Verify lot status")
        elif cfg.benchmark not in prices:
            flags.append("Primary price unavailable")
        elif cfg.benchmark in ceilings:
            trade = estimate(bids.basis, prices[cfg.benchmark], cfg)
            if bids.basis > trade.effective or trade.net < trade.target:
                self.rejected(item.listing.title, None, "Below required markup")
                self.excluded_valuation += 1
                return
        uncertain = trade is None
        if bids.minimum is None and bids.current is not None:
            flags.append("Next bid unknown")
            if trade and bids.current >= trade.effective:
                flags.append(
                    "At budget ceiling"
                    if trade.capital < trade.valuation
                    else "At markup ceiling"
                )
                uncertain = True
        candidate = Candidate(
            event,
            terms,
            item,
            bids,
            prices,
            ceilings,
            trade,
            tuple(flags),
            source,
        )
        (self.uncertain if uncertain else self.ranked).append(candidate)

    def finalize(self, now: datetime, cfg: AuctionConfig) -> None:
        """A long enrichment pass can outlive a quote or extension window."""
        previous = self.ranked, self.uncertain
        self.ranked, self.uncertain = [], []
        for rows, destination in zip(
            previous, (self.ranked, self.uncertain), strict=True
        ):
            for row in rows:
                observed = row.bids.observed_at or self.now
                if not row.event.closing(now):
                    self.partial.add("Event window expired during scan")
                    continue
                if now < observed or now - observed >= timedelta(
                    seconds=cfg.bid_freshness_seconds
                ):
                    self.partial.add("Stale bids")
                    # The live bid expires independently of the valuation ceiling.
                    self.uncertain.append(
                        replace(
                            row,
                            estimate=None,
                            adjusted_bid=None,
                            stale=True,
                            flags=tuple(
                                dict.fromkeys((*row.flags, "Stale bid · recheck lot"))
                            ),
                        )
                    )
                else:
                    destination.append(row)
        self.ranked.sort(key=lambda candidate: candidate.sort_key())
        self.uncertain.sort(key=lambda candidate: candidate.item.listing.id)
