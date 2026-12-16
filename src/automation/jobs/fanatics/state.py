"""Public-only, typed per-job state and change events."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from automation.clients.crawlora.fanatics.models import Listing

from .filters import public_listing_url


class PublicListing(BaseModel):
    id: str
    title: str
    url: str
    price: Decimal
    great_price: bool | None = None
    grade: Decimal | None = None
    year: int | None = None

    @classmethod
    def from_listing(cls, listing: Listing) -> "PublicListing":
        url = public_listing_url(listing.url)
        if listing.current_price is None or url is None:
            raise ValueError("Listing does not have a usable price or link")
        return cls(
            id=listing.id,
            title=" ".join(listing.title.split()),
            url=url,
            price=listing.current_price.amount,
            great_price=listing.great_price,
            grade=listing.grade,
            year=listing.year,
        )


class Sighting(BaseModel):
    listing: PublicListing
    first_seen: str
    last_seen: str


class AlertRecord(BaseModel):
    last_notified_price: Decimal
    last_notified_at: str


class Scan(BaseModel):
    timestamp: str
    pages_fetched: int
    provider_reported_total: int
    complete: bool
    returned: int
    matching: int


class DealState(BaseModel):
    version: Literal[1] = 1
    sightings: dict[str, Sighting] = Field(default_factory=dict)
    notification_history: dict[str, AlertRecord] = Field(default_factory=dict)
    active_listing_ids: list[str] = Field(default_factory=list)
    last_scan: Scan | None = None


class PriceEvent(BaseModel):
    timestamp: str
    listing: PublicListing
    previous_price: Decimal | None = None
    event: Literal["discovered", "price_changed", "deal_changed"]
