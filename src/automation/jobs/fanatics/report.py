"""Presentation data shared by the text and HTML digests. Nothing is persisted."""

import re
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlencode, urlsplit, urlunsplit

from automation.clients.pokemon_price_tracker.identity import parse_title, search_query
from automation.competition.model import Competition
from automation.market import MarketResult
from automation.notifications.ebay import SalesLink, ebay_sales_url

from .analysis import Analysis, SalesWindow, Trade
from .state import PublicListing


@dataclass(frozen=True)
class Opportunity:
    listing: PublicListing
    previous_notified_price: Decimal | None = None
    analysis: Analysis | None = None
    market: MarketResult | None = None
    grader: str | None = None
    image_url: str | None = None
    competition: Competition | None = None

    @property
    def alert_label(self) -> str:
        return (
            "New listing" if self.previous_notified_price is None else "Price reduction"
        )

    @property
    def ebay(self) -> SalesLink:
        return SalesLink(
            ebay_sales_url(
                self.listing.title,
                self.grader,
                self.listing.grade,
                self.market.data if self.market else None,
            )
        )


def comparison_url(title: str) -> str | None:
    """Generate an on-demand search without making a provider request."""
    card = parse_title(title)
    if card:
        query = f"{search_query(card)} PSA 10"
    else:
        # A browsing link can use seller wording even when pricing needs a verified identity.
        grade = re.search(r"\bPSA\s*10(?:\.0)?\b(?!\.\d)", title, re.IGNORECASE)
        if not grade:
            return None
        terms = title[: grade.start()] + " " + title[grade.end() :]
        # Name-first sellers put the set and packaging between Pokémon and #.
        seller = re.fullmatch(
            r"([^#]+?)\s+Pok[eé]mon\b[^#]*#([a-z]{0,4}\d+[a-z]?)(?:/[a-z]*\d+)?",
            terms.strip(),
            re.IGNORECASE,
        )
        if seller and re.search(r"[a-z]", seller[1], re.IGNORECASE):
            terms = f"{seller[1]} #{seller[2].upper()}"
        terms = re.sub(
            r"\b(?:19|20)\d{2}\b|\bPok[eé]mon\b|\bGEM\s+(?:MINT|MT)\b|\b\d{8,}\b",
            " ",
            terms,
            flags=re.IGNORECASE,
        )
        terms = re.sub(r"\[\w+\s*:\s*", " ", terms)
        terms = re.sub(
            r"(?<!\w)#?([A-Za-z]{0,4}\d+[A-Za-z]?)/[A-Za-z]*\d+\b", r"#\1", terms
        )
        terms = " ".join(re.sub(r"[^\w#'’♀♂]+", " ", terms).split())
        if not terms:
            return None
        query = f"{terms} PSA 10"
    params = urlencode(
        {
            "type": "FIXED",
            "q": query,
            "sortBy": "prod_item_state_v1_price_asc",
        }
    )
    return f"https://www.fanaticscollect.com/marketplace?{params}"


def thumbnail(url: str | None) -> str | None:
    if not url or re.search(r'[\s\\<>"\x00-\x1f]', url):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    host = parts.netloc.lower()
    if parts.scheme != "https" or not re.fullmatch(
        r"(?:[a-z0-9-]+\.)*(?:fanaticscollect\.com|pwccmarketplace\.com|fanatics\.com)",
        host,
    ):
        return None
    if not parts.path or parts.path == "/":
        return None
    return urlunsplit(("https", host, parts.path, "", ""))


def identity(item: Opportunity) -> tuple[str, str]:
    listing = item.listing
    card = parse_title(listing.title)
    grade = f"{listing.grade.normalize():f}" if listing.grade is not None else ""
    label = " ".join(filter(None, [item.grader, grade]))
    title = listing.title
    year = str(listing.year) if listing.year else ""
    expansion = ""
    if (
        card
        and card.set_name
        and (not item.grader or item.grader.upper() == "PSA")
        and grade in ("", "10")
    ):
        label = "PSA 10"
        if not year and re.match(r"^\d{4} ", title):
            year = title[:4]
        expansion = card.set_name.title()
        title = f"{card.name.title()} #{card.number.upper()}"
    return title, " · ".join(filter(None, [label, expansion, year]))


def window90(item: Opportunity) -> SalesWindow | None:
    if item.analysis:
        return next((w for w in item.analysis.windows if w.days == 90), None)
    return None


def indicators(item: Opportunity, trade: Trade) -> list[tuple[str, str]]:
    notes = []
    guide = item.analysis.ladder if item.analysis else None
    if guide and guide > 0:
        delta = trade.premium(guide)
        if abs(delta) >= Decimal("0.0005"):
            notes.append(
                (
                    "risk" if delta > 0 else "gain",
                    f"{abs(delta):.1%} {'above' if delta > 0 else 'below'} Card Ladder",
                )
            )
    window = window90(item)
    if window and window.above_high(trade.target):
        notes.append(("risk", "Target above 90-day high"))
    if item.analysis and window and window.sales:
        recent = next((w for w in item.analysis.windows if w.days == 30), None)
        if recent and len(recent.sales) <= 1:
            notes.append(
                (
                    "caution",
                    "Only 1 comp in 30 days"
                    if recent.sales
                    else "No 30-day comps returned",
                )
            )
    if item.market and item.market.data:
        if item.market.stale:
            notes.append(("caution", "Stale tracker data"))
        if item.market.data.outlier:
            notes.append(("caution", "Smart price flagged as outlier"))
    return notes
