from datetime import UTC, datetime
from typing import Literal

from pydantic import AwareDatetime, Field, ValidationError, field_validator

from .models import ApiModel, DetailBase, Listing, Money, SearchResponse


class Timer(ApiModel):
    auction_starts_at: AwareDatetime | None = None
    auction_ends_at: AwareDatetime | None = None
    window_ends_at: AwareDatetime | None = None
    window_ordinal: int | None = None
    window_duration_seconds: int | None = None

    @field_validator("auction_starts_at", "auction_ends_at", "window_ends_at")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value else None


class Auction(ApiModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,100}$")
    urn: str
    marketplace: str
    name: str
    status: str
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    timer: Timer | None = None

    @field_validator("starts_at", "ends_at")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value else None

    def closing(self, now: datetime) -> datetime | None:
        if (
            self.marketplace != "WEEKLY"
            or self.status != "LIVE"
            or self.urn != f"WEEKLY:{self.id}"
        ):
            return None
        if (
            not self.starts_at
            or not self.ends_at
            or self.starts_at > now
            or self.starts_at >= self.ends_at
        ):
            return None
        if self.timer and (
            self.timer.auction_starts_at not in (None, self.starts_at)
            or self.timer.auction_ends_at not in (None, self.ends_at)
        ):
            return None
        if now < self.ends_at:
            return self.ends_at
        if self.timer and self.timer.window_ends_at and self.timer.window_ends_at > now:
            return self.timer.window_ends_at
        return None


class NextBid(ApiModel):
    next_minimum_bid: Money | None = None
    minimum_next_bid: Money | None = None
    next_bid: Money | None = None

    def quotes(self) -> tuple[Money | None, ...]:
        return self.next_minimum_bid, self.minimum_next_bid, self.next_bid


class WeeklyLot(Listing, NextBid):
    @field_validator("certified_seller", "seller_id", mode="before")
    @classmethod
    def ignore_seller_metadata(cls, _value: object) -> None:
        # Seller metadata is irrelevant to weekly lots and can vary in shape.
        return None


class WeeklyPage(SearchResponse):
    results: list[WeeklyLot]
    invalid_rows: int = 0

    @classmethod
    def parse_page(cls, data: dict) -> "WeeklyPage":
        rows = data.get("results")
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError("Invalid weekly results page")
        valid = []
        for row in rows:
            try:
                valid.append(WeeklyLot.model_validate(row))
            except ValidationError:
                continue
        return cls.model_validate(
            {**data, "results": valid, "invalid_rows": len(rows) - len(valid)}
        )


class WeeklyDetail(DetailBase, NextBid):
    images: tuple[str, ...] = Field(default=(), exclude=True)

    @field_validator("images", mode="before")
    @classmethod
    def photo_urls(cls, value: object) -> tuple[str, ...]:
        # Try alternate sizes of the first photo only. Later photos may be backs.
        if not isinstance(value, list):
            return ()
        photo = next((entry for entry in value if isinstance(entry, dict)), {})
        if str(photo.get("side", "")).lower() in {"back", "reverse"}:
            return ()
        return tuple(
            url
            for size in ("small", "medium", "thumbnail", "large")
            if isinstance(url := photo.get(size), str)
        )

    sold_for: Money | None = None
    listing_type: Literal["WEEKLY"]
    current_bid: Money | None = None
    starting_price: Money | None = None

    bid_count: int | None = Field(default=None, ge=0)

    @field_validator("auction", mode="before")
    @classmethod
    def weekly_event(cls, value: object) -> object:
        # The documented detail example omits fields present in event discovery.
        # Never overwrite contradictory fields. The job also checks the selected URN.
        if (
            isinstance(value, dict)
            and value.get("type") == "CollectWeeklyAuction"
            and value.get("id")
        ):
            return {"marketplace": "WEEKLY", "urn": f"WEEKLY:{value['id']}", **value}
        return value

    auction: Auction | None = None
    title: str | None = None
