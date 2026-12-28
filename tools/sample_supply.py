"""Synthetic supply fixtures shared by the offline email galleries."""

from datetime import datetime
from decimal import Decimal

from automation.competition.model import (
    Ask,
    Competition,
    CompetitionConfig,
    Observation,
    Reference,
    evaluate,
)
from automation.competition.search import identify
from automation.jobs.fanatics.report import Opportunity


def example_supply(
    item: Opportunity,
    target: Decimal,
    now: datetime,
    prices: list[int],
    reference: Reference | None,
    *,
    cached: bool = False,
    partial: bool = False,
) -> Competition:
    key = identify(
        item.listing.title, item.listing.year, item.grader, item.listing.grade
    )
    if key is None:
        return Competition(target, None, "unavailable", "Card identity unconfirmed")
    rows = tuple(
        Ask(
            id=str(i),
            price=Decimal(value),
            url=f"https://www.fanaticscollect.com/buy-now/example-{item.listing.id}-{i}",
        )
        for i, value in enumerate(prices)
    )
    observation = Observation(
        observed=now,
        listings=rows,
        complete=not partial,
        reason="Page limit reached" if partial else "",
    )
    return evaluate(
        key,
        observation,
        item.listing.id,
        target,
        CompetitionConfig(),
        reference,
        cached=cached,
    )
