"""Typed DTOs for Crawlora's documented Fanatics response."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    # Upstream may add fields; ignore extras rather than publishing raw responses.
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False, coerce_numbers_to_str=True)


class Money(ApiModel):
    amount: Decimal = Field(ge=0)
    currency: str


class Listing(ApiModel):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    url: str = Field(min_length=1)
    marketplace: str | None = None
    status: str | None = None
    current_price: Money | None = None
    asking_price: Money | None = None
    year: int | None = None
    grade: Decimal | None = None
    grading_service: str | None = None
    category_parent: str | None = None
    sub_categories: list[str] | None = None
    brand: str | None = None
    card_number: str | None = None
    serial: str | None = None
    certified_seller: str | None = None
    seller_id: str | None = None
    auction_urn: str | None = None
    auction_name: str | None = None
    lot_number: str | None = None
    image_primary: str | None = None
    image_secondary: str | None = None
    favorited_count: int | None = None
    allow_offers: bool | None = None
    has_offers: bool | None = None
    great_price: bool | None = None
    fanatics_authentic: bool | None = None


class SearchResponse(ApiModel):
    query: str | None = None
    page: int = Field(ge=1)
    per_page: int = Field(ge=1)
    total: int = Field(ge=0)
    total_pages: int = Field(ge=0)
    results: list[Listing]
