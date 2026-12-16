from decimal import Decimal
from typing import Literal, Self

from pydantic import Field, model_validator

from automation.clients.crawlora.fanatics.queries import SearchQuery
from automation.core.config import JobConfig, StrictConfig


class ExecutionConfig(StrictConfig):
    max_pages: int = Field(default=1, ge=1, le=24)


class NotificationConfig(StrictConfig):
    enabled: bool = True
    price_drop_threshold: Decimal = Field(default=Decimal("0.05"), gt=0, le=1)
    target_markup: Decimal = Field(default=Decimal("0.20"), ge=0)
    # Optional estimated buyer-side percentage cost (e.g. checkout fee).
    acquisition_fee_rate: Decimal = Field(default=Decimal("0"), ge=0, le=1)


class DealMonitorConfig(JobConfig):
    type: Literal["fanatics.deal_monitor"]
    search: SearchQuery
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    notifications: NotificationConfig = Field(default_factory=NotificationConfig)

    @model_validator(mode="after")
    def check_marketplace(self) -> Self:
        if self.search.marketplace != "FIXED" or self.search.status != "LIVE":
            raise ValueError("Deal monitor requires FIXED marketplace and LIVE status")
        if self.search.page != 1:
            raise ValueError("Deal monitor must begin at page 1")
        return self
