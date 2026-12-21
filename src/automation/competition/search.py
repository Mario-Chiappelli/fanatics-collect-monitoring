"""Read-only Fanatics adapter. Search hits alone never establish identity."""

import re
from datetime import datetime
from decimal import Decimal

from pydantic import ValidationError

from automation.clients.crawlora.fanatics.client import FanaticsClient
from automation.clients.crawlora.fanatics.models import Listing
from automation.clients.crawlora.fanatics.queries import SearchQuery
from automation.clients.pokemon_price_tracker.identity import number, parse_title
from automation.core.exceptions import BudgetExceeded, CrawloraError
from automation.jobs.fanatics.filters import public_listing_url

from .model import Ask, Identity, Observation


def identify(
    title: str, year: int | None, grader: str | None, grade: Decimal | None
) -> Identity | None:
    card = parse_title(title)
    printed = re.match(r"^(\d{4})\s", title.strip())
    if printed:
        if year and int(printed[1]) != year:
            return None
        year = int(printed[1])
    if (
        not card
        or not card.set_name
        or not year
        or card.variant == "unspecified"
        or (grader or "").upper() != "PSA"
        or grade != 10
    ):
        return None
    return Identity(card=card, year=year, grader="PSA", grade=Decimal(10))


def query_for(key: Identity) -> SearchQuery:
    return SearchQuery(
        q=f"{key.card.name} {key.card.number.split('/')[0]}",
        category_parent="Trading Card Games",
        sub_category="Pokémon (English)",
        grading_service=key.grader,
        min_grade=key.grade,
        max_grade=key.grade,
        marketplace="FIXED",
        status="LIVE",
        sort="lowest_price",
        per_page=100,
    )


def match(key: Identity, row: Listing) -> tuple[Ask | None, bool]:
    """Return a validated ask and whether this hit leaves coverage uncertain."""
    if not row.marketplace or not row.status:
        return None, True
    if row.marketplace.upper() != "FIXED" or row.status.upper() != "LIVE":
        return None, False
    if not row.grading_service or row.grade is None or not row.sub_categories:
        return None, True
    if row.grading_service.upper() != key.grader or row.grade != key.grade:
        return None, False
    languages = {v.rsplit(">", 1)[-1].strip().casefold() for v in row.sub_categories}
    if (
        row.category_parent != "Trading Card Games"
        or "pokémon (english)" not in languages
        or any(
            text.startswith("pokémon (") and text != "pokémon (english)"
            for text in languages
        )
    ):
        return None, True
    found = identify(row.title, row.year, row.grading_service, row.grade)
    if not found:
        return None, True
    if found != key:
        # Do not silently count an ambiguous printing or missing denominator as absent.
        return None, (
            found.card.number.split("/")[0] == key.card.number.split("/")[0]
            and found.card.name == key.card.name
            and found.card.set_name == key.card.set_name
            and found.card.variant == key.card.variant
            and found.year == key.year
        )
    if row.card_number and number(row.card_number) not in {
        key.card.number,
        key.card.number.split("/")[0],
    }:
        return None, True
    price = row.asking_price
    if (
        not price
        or price.currency.upper() != "USD"
        or price.amount <= 0
        or (row.current_price and row.current_price != price)
    ):
        return None, True
    return Ask(id=row.id, price=price.amount, url=public_listing_url(row.url)), False


def search(
    client: FanaticsClient, key: Identity, pages: int, observed: datetime
) -> Observation:
    query = query_for(key)
    seen: set[str] = set()
    rows: list[Ask] = []
    total = None
    total_pages = None
    reason = "Page limit reached"
    ambiguous = False
    for page in range(1, pages + 1):
        try:
            result = client.search(query.model_copy(update={"page": page}))
            if total is None:
                total = result.total
                total_pages = result.total_pages
            if (
                result.total != total
                or result.total_pages != total_pages
                or (result.results and result.total_pages < page)
            ):
                ambiguous = True
            for row in result.results:
                if row.id in seen:
                    ambiguous = True
                    continue
                seen.add(row.id)
                ask, uncertain = match(key, row)
                ambiguous |= uncertain
                if ask:
                    rows.append(ask)
            if not result.results or page >= result.total_pages:
                reason = (
                    "Ambiguous or incomplete results"
                    if ambiguous or len(seen) != total or page < result.total_pages
                    else ""
                )
                break
        except (BudgetExceeded, CrawloraError, ValidationError) as exc:
            if page == 1:
                raise
            reason = (
                "Request budget interrupted pagination"
                if isinstance(exc, BudgetExceeded)
                else "Pagination interrupted"
            )
            break
    return Observation(
        observed=observed, listings=tuple(rows), complete=not reason, reason=reason
    )
