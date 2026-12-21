"""On-demand sold searches. Only the recipient's click contacts eBay."""

import re
from dataclasses import dataclass
from decimal import Decimal
from html import escape
from urllib.parse import urlencode

from automation.clients.pokemon_price_tracker.identity import (
    NUMBER,
    VARIANT,
    normalize,
    number,
)
from automation.market import CardIdentity, MarketData

LABEL = "View Recent eBay Sales"
GRADE = re.compile(
    r"\b(PSA|BGS|CGC|SGC|TAG|CSG|AGS)\s*(?:gem[ -]?(?:mint|mt)\s*)?"
    r"((?:10|[1-9])(?:\.\d+)?)\b",
    re.IGNORECASE,
)
COLLECTOR = re.compile(rf"(?:#\s*|\b(?=\w+/))({NUMBER})\b", re.IGNORECASE)
RARITY = re.compile(
    rf"\b(?:{VARIANT}|UR|MA|FA|rainbow rare|gold rare|mega attack rare|trainer gallery)\b",
    re.IGNORECASE,
)
# Seller formats without a rarity delimiter sometimes join set and name.
SET = re.compile(
    r"\b(?:scarlet (?:& |and )?violet|sword (?:& |and )?shield|mega evolution|"
    r"base set|destined rivals|ascended heroes|evolving skies|ascended rivals|surging sparks|phantasmal flames|"
    r"rebel clash|shining fates|silver tempest|black bolt|prismatic evolutions|"
    r"hidden fates|chaos rising|phantasmal overdrive|old maid|swsh|sv|dri|blk|scr|asc|meg|perfect order)\b",
    re.IGNORECASE,
)
NOISE = re.compile(
    r"\[[^\]]*\]|\b[a-z]+\d+:|\b[a-z]{3} en-|\b(?:19\d\d|20\d\d|tcg|english|en|japanese|jpn|korean|chinese|"
    r"german|french|spanish|italian|fanatics(?: collect)?|gem(?:[ -]?(?:mint|mt))?|"
    r"great deal|buy now|weekly auction|\d{8,}|first edition|1st edition|shadowless|"
    r"black star promos?|promos?|first partner(?: illustration| collection)?|sc1|premium poster collection|box|tin)\b",
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    words = re.sub(r"[^\w♀♂&’'./+:-]+", " ", text).split()
    return " ".join(w for w in words if w not in {"-", ":"}).strip(" -:")


def _meaningful(text: str) -> bool:
    words = re.sub(
        r"\b(?:unknown|unidentified|card|listing|lot|promo|full art|holo|rare|graded|psa|mint|"
        r"illustration|special|reverse|alternate|alt|art|ir|sir|sar|japanese|edition)\b",
        "",
        text,
        flags=re.IGNORECASE,
    )
    return bool(re.search(r"[^\W\d_]{2}", words))


def _name(text: str) -> str:
    # A rarity before the name separates it from the expansion. A trailing
    # rarity describes the printing and can simply be dropped.
    parts = RARITY.split(SET.sub(" ", text))
    for part in reversed(parts):
        candidate = _clean(part.strip(" /-"))
        if _meaningful(candidate):
            return candidate
    return ""


def _terms(title: str, card: CardIdentity | None) -> str:
    if re.search(r"[<>]|https?://", title, re.IGNORECASE) and not card:
        return ""
    text = NOISE.sub(" ", GRADE.sub(" ", title))
    match = COLLECTOR.search(text) or re.search(r"\b(\d{1,4})\b", text)
    collector = match[1].split("/")[0] if match else ""
    before = text[: match.start()] if match else text
    after = text[match.end() :] if match else ""
    if "=" in after or re.search(r"\bPok[eé]mon\b", after, re.IGNORECASE):
        after = ""
    # Some sellers put the name first, others put it after the number.
    parts = re.split(r"\bPok[eé]mon\b", before, maxsplit=1, flags=re.IGNORECASE)
    prefix = parts[0] if len(parts) == 2 else ""
    name = _name(prefix) or _name(after) or _name(parts[-1])
    if card and _meaningful(card.name):
        verified = card.number.lstrip("#").split("/")[0]
        if verified and number(collector) != number(verified):
            collector = verified
        # Preserve original apostrophes and capitalization when corroborated.
        matched = _name(card.name)
        if matched and normalize(name) != normalize(matched):
            name = matched
    return f"{name} {collector}".strip() if name else ""


def ebay_sales_url(
    title: str,
    grader: str | None = None,
    grade: Decimal | None = None,
    market: MarketData | None = None,
) -> str | None:
    """Generate only search parameters. Listing grade takes priority over estimates."""
    terms = _terms(title, market.card if market else None)
    if not terms:
        return None
    match = GRADE.search(title)
    if match and (not grader or grader.upper() == match[1].upper()):
        grader = match[1]
        if grade is None:
            grade = Decimal(match[2])
    if market and (not grader or grader.upper() == market.grader.upper()):
        grader = market.grader
        if grade is None:
            grade = market.grade
    if grader and grade is not None and grade.is_finite() and 0 < grade <= 10:
        terms += f" {_clean(grader.upper())} {grade.normalize():f}"
    query = urlencode({"_nkw": terms, "LH_Sold": 1, "LH_Complete": 1})
    return f"https://www.ebay.com/sch/i.html?{query}"


@dataclass(frozen=True)
class SalesLink:
    url: str | None

    def __post_init__(self) -> None:
        if self.url and not self.url.startswith("https://www.ebay.com/sch/i.html?"):
            raise ValueError("Expected an eBay search URL")

    @property
    def text(self) -> str:
        return f"{LABEL}: {self.url}" if self.url else ""

    @property
    def html(self) -> str:
        if not self.url:
            return ""
        return (
            f'<a href="{escape(self.url)}" style="display:block;'
            "padding:12px 6px;background:#08695f;color:#ffffff;border-radius:8px;"
            "font-size:15px;line-height:21px;font-weight:bold;text-decoration:none;"
            f'text-align:center">{LABEL}</a>'
        )
