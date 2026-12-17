"""Private graded-market snapshots. Never serialize these into public job state."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class CardIdentity(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    set_name: str
    number: str
    language: str
    variant: str


Price = Annotated[Decimal, Field(ge=0, max_digits=32)]


class MarketData(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    provider: str
    tcgplayer_id: str
    card: CardIdentity
    grader: str
    grade: Decimal
    retrieved_at: AwareDatetime
    updated_at: AwareDatetime | None = None
    last_sale: AwareDatetime | None = None
    count: int | None = Field(None, ge=0)
    average: Price | None = None
    median: Price | None = None
    minimum: Price | None = None
    maximum: Price | None = None
    average_7d: Price | None = None
    median_7d: Price | None = None
    daily_volume_7d: Price | None = None
    trend: str | None = None
    smart_price: Price | None = None
    confidence: str | None = None
    method: str | None = None
    window_days: int | None = None
    outlier: bool | None = None
    sources: dict[str, int] | None = None


class MarketResult(BaseModel):
    provider: str
    data: MarketData | None = None
    stale: bool = False


class MarketProvider(Protocol):
    @property
    def name(self) -> str: ...

    def lookup(self, title: str, now: datetime) -> MarketResult: ...
