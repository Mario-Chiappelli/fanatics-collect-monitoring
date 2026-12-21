"""Documented Fanatics Search query contract, independent of specific jobs."""

from decimal import Decimal
from typing import Any, Literal, Self

from pydantic import Field, model_validator

from automation.core.config import StrictConfig

Marketplace = Literal["FIXED", "WEEKLY", "PREMIER"]
Status = Literal["LIVE", "SOLD", "ALL"]
Sort = Literal[
    "recommended",
    "recently_added",
    "best_deals",
    "lot_number",
    "lowest_price",
    "highest_price",
    "best_value",
    "earliest_year",
    "latest_year",
    "earliest_sale_date",
    "latest_sale_date",
]


class SearchQuery(StrictConfig):
    q: str | None = None
    marketplace: Marketplace | None = None
    category_parent: str | None = None
    sub_category: str | None = None
    grading_service: str | None = None
    certified_seller: str | None = None
    seller_id: str | None = None
    brand: str | None = None
    auction_urn: str | None = None
    status: Status = "LIVE"
    allow_offers: bool | None = None
    has_offers: bool | None = None
    great_price: bool | None = None
    min_price: Decimal | None = Field(default=None, ge=0)
    max_price: Decimal | None = Field(default=None, ge=0)
    min_grade: Decimal | None = Field(default=None, ge=0)
    max_grade: Decimal | None = Field(default=None, ge=0)
    min_year: int | None = Field(default=None, ge=0)
    max_year: int | None = Field(default=None, ge=0)
    sort: Sort = "recently_added"
    page: int = Field(default=1, ge=1)
    per_page: int = Field(default=100, ge=1, le=100)

    @model_validator(mode="after")
    def check_ranges(self) -> Self:
        for dimension in ("price", "grade", "year"):
            low = getattr(self, f"min_{dimension}")
            high = getattr(self, f"max_{dimension}")
            if low is not None and high is not None and low > high:
                raise ValueError(f"min_{dimension} exceeds max_{dimension}")
        return self

    def to_params(self) -> dict[str, Any]:
        return {
            key: str(value).lower() if isinstance(value, bool) else value
            for key, value in self.model_dump(mode="json", exclude_none=True).items()
        }
