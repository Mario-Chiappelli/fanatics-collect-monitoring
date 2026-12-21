"""On-demand sold searches. Only the recipient's click contacts eBay."""

import re
from dataclasses import dataclass
from decimal import Decimal
from html import escape
from urllib.parse import urlencode

from automation.clients.pokemon_price_tracker.identity import NUMBER, number
from automation.market import CardIdentity, MarketData

LABEL = "View Recent eBay Sales"
GRADE = re.compile(
    r"\b(PSA|BGS|CGC|SGC|TAG|CSG|AGS)\s*(?:gem[ -]?(?:mint|mt)\s*)?"
    r"((?:10|[1-9])(?:\.\d+)?)\b",
    re.IGNORECASE,
)
COLLECTOR = re.compile(rf"(?:#\s*|\b(?=\w+/))({NUMBER})\b", re.IGNORECASE)
NOISE = re.compile(
    r"\b(?:19\d\d|20\d\d|pok[eé]mon|tcg|english|fanatics(?: collect)?|"
    r"gem[ -]?(?:mint|mt)|great deal|buy now|weekly auction|\d{8,})\b"
    r"|\[[a-z]+\d+:|\b(?:scarlet & violet|sword & shield) (?=\w)"
    r"|\bmega evolution (?=\w+ \w+ (?:ir|sir|sar|full art|alt art)\b)",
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


def _collector(title: str, verified: str) -> str:
    # Identity matching strips leading zeros. Restore only corroborated digits.
    original = COLLECTOR.search(title)
    verified = verified.strip().lstrip("#")
    if not original or not verified:
        return verified
    raw = original[1]
    numerator, _, denominator = verified.partition("/")
    if number(raw.split("/")[0]) != number(numerator):
        return verified
    if denominator:
        if "/" not in raw:
            return f"{raw}/{denominator}"
        if number(raw) != number(verified):
            return verified
    return raw


def _terms(title: str, card: CardIdentity | None) -> str:
    if card and _meaningful(card.name):
        collector = _collector(title, card.number)
        language = (
            ""
            if card.language.lower() in {"en", "english", "unknown"}
            else card.language
        )
        variant = card.variant
        if variant.lower() in {"unspecified", "normal", "standard", "unknown"}:
            variant = ""
        # Numbered rarities often appear only as abbreviations in seller titles.
        if collector and variant.lower() in {
            "illustration rare",
            "special illustration rare",
            "double rare",
            "special art rare",
        }:
            variant = ""
        terms = _clean(f"{card.name} {collector} {card.set_name} {variant} {language}")
        # Some resolved identities omit printing qualifiers from the seller title.
        for qualifier in re.findall(
            r"\b(?:1st edition|first edition|shadowless|reverse holo(?:foil)?|promo)\b",
            title,
            re.IGNORECASE,
        ):
            if qualifier.lower() not in terms.lower():
                terms += f" {qualifier}"
        return terms
    if re.search(r"[<>]|https?://", title, re.IGNORECASE):
        return ""
    terms = _clean(NOISE.sub(" ", GRADE.sub(" ", title)))
    return terms if _meaningful(terms) else ""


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
            f'<a href="{escape(self.url)}" style="display:block;margin:12px 0 9px;'
            "padding:12px 6px;background:#08695f;color:#ffffff;border-radius:8px;"
            "font-size:15px;line-height:21px;font-weight:bold;text-decoration:none;"
            f'text-align:center">{LABEL}</a>'
        )
