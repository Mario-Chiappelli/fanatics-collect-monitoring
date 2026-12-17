from pydantic import Field

from automation.core.config import StrictConfig


class TrackerConfig(StrictConfig):
    enabled: bool = False
    daily_credit_budget: int = Field(default=90, ge=0)
    market_data_cache_ttl_hours: int = Field(default=24, ge=1, le=8760)
    request_timeout_seconds: float = Field(default=15, gt=0, le=60)
    search_result_limit: int = Field(default=1, ge=1, le=5)
