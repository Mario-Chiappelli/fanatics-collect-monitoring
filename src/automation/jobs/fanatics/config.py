from decimal import Decimal
from typing import Any, Literal, Self

from pydantic import Field, model_validator

from automation.clients.crawlora.fanatics.queries import SearchQuery
from automation.clients.pokemon_price_tracker.config import TrackerConfig
from automation.competition.model import CompetitionConfig
from automation.core.config import JobConfig, StrictConfig


class ExecutionConfig(StrictConfig):
    max_pages: int = Field(default=1, ge=1, le=24)


class NotificationConfig(StrictConfig):
    enabled: bool = True
    price_drop_threshold: Decimal = Field(default=Decimal("0.05"), gt=0, le=1)
    target_markup: Decimal = Field(default=Decimal("0.20"), ge=0)
    # Optional estimated buyer-side percentage cost (e.g. checkout fee).
    acquisition_fee_rate: Decimal = Field(default=Decimal(0), ge=0, le=1)


class EnrichmentConfig(StrictConfig):
    enabled: bool = False
    cache_hours: int = Field(default=24, ge=1, le=8760)
    max_requests_per_run: int = Field(default=3, ge=0, le=100)
    lookback_days: int = Field(default=90, ge=1, le=3650)
    require_card_ladder: bool = False
    require_vault: bool = False
    min_discount: Decimal | None = Field(default=None, ge=0, le=1)
    min_sales: int = Field(default=0, ge=0)


class MonitorSearch(SearchQuery):
    require_vault: bool = False

    def to_params(self) -> dict[str, Any]:
        # Crawlora Search has no vault parameter. The job verifies listing details.
        params = super().to_params()
        params.pop("require_vault", None)
        return params


class DealMonitorConfig(JobConfig):
    type: Literal["fanatics.deal_monitor"]
    competition: CompetitionConfig = Field(default_factory=CompetitionConfig)
    search: MonitorSearch
    pokemon_price_tracker: TrackerConfig = Field(default_factory=TrackerConfig)
    enrichment: EnrichmentConfig = Field(default_factory=EnrichmentConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    notifications: NotificationConfig = Field(default_factory=NotificationConfig)

    @model_validator(mode="after")
    def check_marketplace(self) -> Self:
        if self.search.marketplace != "FIXED" or self.search.status != "LIVE":
            raise ValueError("Deal monitor requires FIXED marketplace and LIVE status")
        if self.search.page != 1:
            raise ValueError("Deal monitor must begin at page 1")
        return self
