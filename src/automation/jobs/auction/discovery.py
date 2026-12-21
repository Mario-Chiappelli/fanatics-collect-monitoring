"""Weekly event selection, local term matching and same-lot price checks."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import UUID

from automation.clients.crawlora.fanatics.auctions import (
    Auction,
    WeeklyDetail,
    WeeklyLot,
)
from automation.clients.crawlora.fanatics.queries import SearchQuery
from automation.jobs.fanatics.analysis import usd

from .config import AuctionConfig
from .economics import acquisition, capital_limit

ALIASES = {
    "SIR": r"sir|special[\s-]+illustration[\s-]+rare",
    "SAR": r"sar|special[\s-]+art[\s-]+rare",
    "IR": r"ir|illustration[\s-]+rare",
    "ALT ART": r"alt(?:ernate|ernative)?[\s-]+art",
    "FULL ART": r"full[\s-]+art",
}


def match_terms(title: str, terms: list[str]) -> tuple[str, ...]:
    # Consume the longer phrase before looking for the shorter one.
    remaining = title
    found = set()
    for key, pattern in ALIASES.items():
        remaining, hits = re.subn(
            rf"\b(?:{pattern})\b", " ", remaining, flags=re.IGNORECASE
        )
        if hits:
            found.add(key)
    labels = []
    for term in terms:
        alias = next(
            (
                key
                for key, pattern in ALIASES.items()
                if re.fullmatch(pattern, term, re.IGNORECASE)
            ),
            None,
        )
        if alias in found or (
            not alias
            and re.search(rf"(?<!\w){re.escape(term)}(?!\w)", title, re.IGNORECASE)
        ):
            labels.append(alias or term)
    return tuple(dict.fromkeys(labels))


def select(events: list[Auction], now: datetime, cfg: AuctionConfig) -> list[Auction]:
    active = {}
    for event in events:
        end = event.closing(now)
        if end and (
            cfg.auction_selection != "closing_soon"
            or end <= now + timedelta(hours=cfg.closing_within_hours)
        ):
            active[event.urn] = (end, event.urn, event)
    ordered = [row[2] for row in sorted(active.values())]
    return ordered[:1] if cfg.auction_selection == "next_closing" else ordered


def query(event: Auction, page: int, cfg: AuctionConfig) -> SearchQuery:
    maximum = None
    if cfg.verified_search_price == "hammer":
        maximum = capital_limit(cfg)
    elif cfg.verified_search_price == "premium_included":
        maximum = max(Decimal(0), cfg.maximum_acquisition_cost - cfg.additional_costs)
    return SearchQuery(
        marketplace="WEEKLY",
        auction_urn=event.urn,
        status="LIVE",
        category_parent="Trading Card Games",
        sub_category="Pokémon (English)",
        grading_service="PSA",
        min_grade=Decimal(10),
        max_grade=Decimal(10),
        sort="lot_number",
        max_price=maximum,
        page=page,
        per_page=min(100, cfg.max_listings),
    )


def eligible(lot: WeeklyLot, search: SearchQuery) -> bool:
    return exclusion_reason(lot, search) is None


def exclusion_reason(lot: WeeklyLot, search: SearchQuery) -> str | None:
    try:
        url = urlsplit(lot.url)
        if (
            str(UUID(lot.id)) != lot.id
            or url.scheme != "https"
            or url.netloc not in {"www.fanaticscollect.com", "fanaticscollect.com"}
            or url.path.rstrip("/") != f"/weekly/{lot.id}"
        ):
            return "Unverified weekly listing URL or ID"
    except ValueError:
        return "Invalid listing URL or ID"
    if lot.marketplace != "WEEKLY" or lot.auction_urn != search.auction_urn:
        return "Unconfirmed weekly event"
    if (lot.status or "").upper() != "LIVE":
        return "Live status unconfirmed"
    if lot.grade != 10 or (lot.grading_service or "").upper() != "PSA":
        return "PSA 10 unconfirmed"
    if lot.category_parent != search.category_parent:
        return "Card category unconfirmed"
    if not any(
        c.split(">")[-1].strip().casefold() == "pokémon (english)"
        for c in lot.sub_categories or []
    ):
        return "English Pokémon category unconfirmed"
    return None


@dataclass(frozen=True)
class Bids:
    current: Decimal | None
    start: Decimal | None
    minimum: Decimal | None
    basis: Decimal
    observed_at: datetime | None = None


class UnverifiedLot(ValueError):
    """A fixed, safe explanation for a failed lot check."""


def check_bids(lot: WeeklyLot, detail: WeeklyDetail, cfg: AuctionConfig) -> Bids | None:
    """Return None for over-budget lots. Uncorroborated quotes cannot be valued."""
    current, start = usd(detail.current_bid), usd(detail.starting_price)
    for field in (detail.current_bid, detail.starting_price):
        if field and (
            field.currency.upper() != "USD"
            or field.amount != field.amount.quantize(Decimal(".01"))
        ):
            raise UnverifiedLot("Currency mismatch")
    if detail.bid_count == 0:
        if current is not None and current != start:
            raise UnverifiedLot("Conflicting opening bid")
        current = None
        hammer = start
    else:
        hammer = current
    if not hammer or (start and hammer < start):
        raise UnverifiedLot("Missing or inconsistent hammer")
    if hammer > capital_limit(cfg):
        return None
    price = usd(lot.current_price)
    if price is not None:
        with_premium = hammer * (1 + cfg.buyer_premium)
        allowed = {
            "hammer": (hammer,),
            "premium_included": (with_premium,),
            "unverified": (hammer, with_premium),
        }
        if price not in allowed[cfg.verified_search_price]:
            raise UnverifiedLot("Search and detail disagree")
    elif current is not None or (
        lot.current_price
        and (lot.current_price.currency != "USD" or lot.current_price.amount != 0)
    ):
        raise UnverifiedLot("No matching USD price")
    minimum = None
    for quote in (*lot.quotes(), *detail.quotes()):
        if quote is not None:
            value = usd(quote)
            if (
                not value
                or value != value.quantize(Decimal(".01"))
                or value < hammer
                or (current and value == current)
            ):
                raise UnverifiedLot("Invalid next bid")
            minimum = max(minimum or value, value)
    basis = minimum or hammer
    if (
        basis > capital_limit(cfg)
        or acquisition(basis, cfg) > cfg.maximum_acquisition_cost
    ):
        return None
    return Bids(current, start, minimum, basis)
