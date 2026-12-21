"""Defensively enforce filters that can be verified in returned listing fields."""

from urllib.parse import urlsplit, urlunsplit

from automation.clients.crawlora.fanatics.models import Listing
from automation.clients.crawlora.fanatics.queries import SearchQuery


def normalized(value: str | None) -> str:
    return (value or "").strip().casefold()


def public_listing_url(value: str) -> str | None:
    try:
        url = urlsplit(value)
        if (
            url.scheme != "https"
            or url.hostname not in {"fanaticscollect.com", "www.fanaticscollect.com"}
            or url.username is not None
            or url.password is not None
            or url.port is not None
            or not url.path.startswith("/buy-now/")
            or any(char.isspace() or ord(char) < 32 for char in value)
        ):
            return None
        # Never publish query strings/fragments or upstream extras.
        return urlunsplit((url.scheme, url.netloc, url.path, "", ""))
    except ValueError:
        return None


def matches(listing: Listing, query: SearchQuery) -> bool:
    price = listing.current_price
    if price is None or price.currency.upper() != "USD" or price.amount <= 0:
        return False
    if public_listing_url(listing.url) is None:
        return False
    if listing.asking_price is not None and listing.asking_price != price:
        return False

    for field in (
        "marketplace",
        "status",
        "category_parent",
        "grading_service",
        "certified_seller",
        "seller_id",
        "brand",
        "auction_urn",
    ):
        wanted = getattr(query, field)
        if wanted is not None and normalized(getattr(listing, field)) != normalized(
            wanted
        ):
            return False

    if query.sub_category is not None:
        categories = {normalized(category) for category in listing.sub_categories or []}
        wanted = normalized(query.sub_category)
        if ">" not in wanted:
            categories |= {
                category.rsplit(">", 1)[-1].strip() for category in categories
            }
        if wanted not in categories:
            return False

    for dimension, value in (
        ("price", price.amount),
        ("grade", listing.grade),
        ("year", listing.year),
    ):
        lower = getattr(query, f"min_{dimension}")
        upper = getattr(query, f"max_{dimension}")
        if lower is not None and (value is None or value < lower):
            return False
        if upper is not None and (value is None or value > upper):
            return False

    for field in ("allow_offers", "has_offers", "great_price"):
        wanted = getattr(query, field)
        if wanted is not None and getattr(listing, field) is not wanted:
            return False

    # Free-text matching, including upstream synonyms/subject/set, belongs to Crawlora.
    return True
