"""Provider-independent supply snapshots and target-specific analysis."""

from dataclasses import dataclass
from decimal import Decimal
from statistics import median
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, Field, StrictBool, field_validator

from automation.core.config import StrictConfig, integral_input
from automation.market import CardIdentity


class CompetitionConfig(StrictConfig):
    enabled: StrictBool = True
    filtering_enabled: Literal[False] = False
    daily_cards: int = Field(default=5, ge=0, le=100, strict=True)
    timezone: str = "America/New_York"
    cache_hours: int = Field(default=24, ge=0, le=24, strict=True)
    max_attempts: int = Field(default=10, ge=1, le=200, strict=True)
    min_reference_sales: int = Field(default=3, ge=1, le=1000, strict=True)
    max_seconds: int = Field(default=120, ge=1, le=600, strict=True)
    max_pages: int = Field(default=2, ge=1, le=24, strict=True)
    display_limit: int = Field(default=5, ge=1, le=20, strict=True)
    undercut: Decimal = Field(default=Decimal(1), ge=0, decimal_places=2, max_digits=10)
    overpriced_ratio: Decimal = Field(default=Decimal("1.25"), gt=1, le=10)
    strong_advantage_pct: Decimal = Field(default=Decimal(10), gt=0, le=100)
    crowded_below: int = Field(default=3, ge=1, le=100, strict=True)

    @field_validator(
        "daily_cards",
        "max_attempts",
        "cache_hours",
        "max_seconds",
        "min_reference_sales",
        "max_pages",
        "display_limit",
        "crowded_below",
        mode="before",
    )
    @classmethod
    def integer(cls, value: object) -> object:
        return integral_input(value)

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown competition timezone") from exc
        return value


class Identity(StrictConfig):
    card: CardIdentity
    year: int
    grader: str
    grade: Decimal


class Ask(StrictConfig):
    id: str = Field(min_length=1)
    price: Decimal = Field(gt=0, decimal_places=2, max_digits=12)
    url: str | None = None


class Observation(StrictConfig):
    observed: AwareDatetime
    listings: tuple[Ask, ...]
    complete: StrictBool
    reason: str = ""


@dataclass(frozen=True)
class Reference:
    source: str
    value: Decimal


Position = Literal[
    "NO_COMPETITION", "STRONG", "COMPETITIVE", "TIED", "CROWDED", "UNKNOWN"
]


@dataclass(frozen=True)
class Competition:
    target: Decimal
    identity: Identity | None
    status: Literal["complete", "partial", "expired", "unavailable", "budget"]
    explanation: str
    cached: bool = False
    observation: Observation | None = None
    position: Position = "UNKNOWN"
    listings: tuple[Ask, ...] = ()
    below: int | None = None
    equal: int | None = None
    above: int | None = None
    advantage: Decimal | None = None
    advantage_pct: Decimal | None = None
    reference: Reference | None = None
    overpriced: int | None = None
    display_limit: int = 5
    source: str = "Fanatics Collect · Buy Now"

    @property
    def total(self) -> int | None:
        return len(self.listings) if self.status == "complete" else None

    @property
    def rank(self) -> int | None:
        return 1 + self.below if self.below is not None else None

    @property
    def prices(self) -> tuple[Decimal, ...]:
        return tuple(row.price for row in self.listings)

    @property
    def lowest(self) -> Decimal | None:
        return self.listings[0].price if self.listings else None

    @property
    def highest(self) -> Decimal | None:
        return self.listings[-1].price if self.listings else None

    @property
    def median_price(self) -> Decimal | None:
        return median(self.prices) if self.listings else None

    @property
    def realistic(self) -> int | None:
        if self.total is None or self.overpriced is None:
            return None
        return self.total - self.overpriced


def evaluate(
    identity: Identity,
    observation: Observation,
    acquisition_id: str,
    target: Decimal,
    rules: CompetitionConfig,
    reference: Reference | None = None,
    *,
    cached: bool = False,
) -> Competition:
    if not target.is_finite() or target <= 0:
        raise ValueError("Expected positive resale target")
    unique = {a.id: a for a in observation.listings if a.id != acquisition_id}
    rows = tuple(sorted(unique.values(), key=lambda a: (a.price, a.id)))
    if not observation.complete:
        return Competition(
            target,
            identity,
            "partial",
            observation.reason or "Incomplete search",
            cached,
            observation,
            listings=rows,
            display_limit=rules.display_limit,
        )
    below = sum(a.price < target for a in rows)
    equal = sum(a.price == target for a in rows)
    delta = rows[0].price - target if rows else None
    pct = delta * 100 / rows[0].price if delta is not None else None
    if reference and (not reference.value.is_finite() or reference.value <= 0):
        reference = None
    high = (
        sum(a.price >= reference.value * rules.overpriced_ratio for a in rows)
        if reference
        else None
    )
    position: Position
    if not rows:
        position = "NO_COMPETITION"
        reason = "No matching active asks found. Demand is unknown."
    elif below >= rules.crowded_below:
        position = "CROWDED"
        reason = f"{below} asks undercut the target."
    elif equal:
        position = "TIED"
        reason = f"{equal} at target, {below} cheaper."
    elif (
        pct is not None
        and pct >= rules.strong_advantage_pct
        and (not reference or target <= reference.value)
    ):
        position = "STRONG"
        reason = f"Target is {pct:.1f}% below the lowest ask."
    else:
        position = "COMPETITIVE"
        if reference and target > reference.value:
            reason = "Target exceeds the independent reference."
        else:
            reason = f"{below} cheaper." if below else "Target leads by a narrow gap."
    return Competition(
        target,
        identity,
        "complete",
        reason,
        cached,
        observation,
        position=position,
        listings=rows,
        below=below,
        equal=equal,
        above=len(rows) - below - equal,
        advantage=delta,
        advantage_pct=pct,
        reference=reference,
        overpriced=high,
        display_limit=rules.display_limit,
    )
