import re
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StrictBool, field_validator

from automation.clients.pokemon_price_tracker.config import TrackerConfig
from automation.core.config import JobConfig, StrictConfig

Amount = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]
Rate = Annotated[Decimal, Field(ge=0, le=10, decimal_places=6)]
Mode = Literal["next_closing", "closing_soon", "all_live"]


class Economics(StrictConfig):
    maximum_acquisition_cost: Amount = Field(default=Decimal("150.00"), gt=0)
    buyer_premium: Rate = Decimal("0.20")
    additional_costs: Amount = Decimal(0)
    minimum_markup: Rate = Decimal("0.20")
    resale_fee_rate: Rate = Field(default=Decimal(0), lt=1)
    resale_costs: Amount = Decimal(0)


class AuctionConfig(JobConfig, Economics):
    type: Literal["fanatics.auction_scanner"] = "fanatics.auction_scanner"
    search_terms: list[str] = Field(
        default_factory=lambda: ["IR", "SIR", "SAR", "ALT ART", "FULL ART"],
        min_length=1,
        max_length=20,
    )
    auction_selection: Mode = "next_closing"
    closing_within_hours: int = Field(default=48, ge=1, le=720, strict=True)
    max_results: int = Field(default=100, ge=1, le=100, strict=True)
    max_crawlora_requests: int = Field(default=125, ge=0, le=125, strict=True)
    max_details: int = Field(default=100, ge=0, le=100, strict=True)
    max_new_lookups: int = Field(default=5, ge=0, le=100, strict=True)
    bid_freshness_seconds: int = Field(default=300, ge=1, le=3600, strict=True)
    max_listings: int = Field(default=2400, ge=1, le=2400, strict=True)
    verified_search_price: Literal["unverified", "hammer", "premium_included"] = (
        "unverified"
    )
    benchmark: Literal["smart_price", "median_7d", "median", "ladder", "fanatics"] = (
        "ladder"
    )
    pokemon_price_tracker: TrackerConfig = Field(
        default_factory=lambda: TrackerConfig(enabled=True)
    )
    notify: StrictBool = True

    @field_validator("search_terms")
    @classmethod
    def terms(cls, values: list[str]) -> list[str]:
        if any(
            len(t) > 60 or not t.isprintable() or not any(c.isalnum() for c in t)
            for t in values
        ):
            raise ValueError("Use nonempty printable search terms")
        return list(dict.fromkeys(" ".join(t.upper().split()) for t in values))


class Dispatch(StrictConfig):
    search_terms: str = Field(max_length=1200)
    auction_selection: Mode
    closing_within_hours: int = Field(strict=True)
    minimum_markup_percent: Decimal = Field(ge=0, le=1000, decimal_places=4)
    maximum_acquisition_cost: Amount = Field(gt=0)
    max_results: int = Field(strict=True)
    max_crawlora_requests: int = Field(default=125, strict=True)
    max_details: int = Field(default=100, strict=True)
    max_new_lookups: int = Field(default=5, strict=True)
    max_listings: int = Field(default=2400, strict=True)
    dry_run: StrictBool
    email_preview: StrictBool

    @field_validator(
        "closing_within_hours",
        "max_results",
        "max_crawlora_requests",
        "max_details",
        "max_new_lookups",
        "max_listings",
        mode="before",
    )
    @classmethod
    def integer_input(cls, value: object) -> object:
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str) and re.fullmatch(r"[0-9]+(?:\.0+)?", value):
            return int(value.partition(".")[0])
        return value

    def apply(self, raw: dict) -> AuctionConfig:
        return AuctionConfig.model_validate(
            {
                **raw,
                **self.model_dump(
                    include={
                        "max_new_lookups",
                        "max_listings",
                        "max_details",
                        "max_crawlora_requests",
                    },
                    exclude_unset=True,
                ),
                "search_terms": self.search_terms.split(","),
                "auction_selection": self.auction_selection,
                "closing_within_hours": self.closing_within_hours,
                "minimum_markup": self.minimum_markup_percent / 100,
                "maximum_acquisition_cost": self.maximum_acquisition_cost,
                "max_results": self.max_results,
            }
        )
