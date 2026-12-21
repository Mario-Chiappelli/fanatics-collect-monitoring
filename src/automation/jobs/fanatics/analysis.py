from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_UP, Decimal
from statistics import median

from automation.clients.crawlora.fanatics.models import DetailBase, Money

from .config import EnrichmentConfig


def acquisition_cost(price: Decimal, fee: Decimal) -> Decimal:
    return (price * (1 + fee)).quantize(Decimal("0.01"), rounding=ROUND_UP)


def usd(money: Money | None) -> Decimal | None:
    if money and money.currency.upper() == "USD" and money.amount > 0:
        return money.amount
    return None


@dataclass(frozen=True)
class SalesWindow:
    days: int
    sales: tuple[tuple[Decimal, datetime], ...]

    @property
    def high(self) -> tuple[Decimal, datetime] | None:
        # On a tie, show the most recent sale at that price.
        return max(self.sales, default=None)

    @property
    def median_price(self) -> Decimal | None:
        return median(price for price, _ in self.sales) if self.sales else None

    @property
    def latest(self) -> datetime | None:
        return max((date for _, date in self.sales), default=None)

    def hit_rate(self, target: Decimal) -> Decimal | None:
        if not self.sales:
            return None
        return Decimal(self.at_or_above(target)) / len(self.sales)

    def above_high(self, target: Decimal) -> bool:
        high = self.high
        return high is not None and target > high[0]

    def at_or_above(self, target: Decimal) -> int:
        return sum(price >= target for price, _ in self.sales)


@dataclass(frozen=True)
class Analysis:
    ladder: Decimal | None
    vaulted: bool
    vault_value: Decimal | None
    source: str | None
    discount: Decimal | None
    days: int
    sales: int
    median_price: Decimal | None
    latest: datetime | None
    windows: tuple[SalesWindow, ...] = ()

    def matches(self, config: EnrichmentConfig) -> bool:
        return (
            (not config.require_card_ladder or self.ladder is not None)
            and (not config.require_vault or self.vaulted)
            and self.sales >= config.min_sales
            and (
                config.min_discount is None
                or (self.discount is not None and self.discount >= config.min_discount)
            )
        )


def analyze(detail: DetailBase, cost: Decimal, now: datetime, days: int) -> Analysis:
    ladder = usd(detail.card_ladder.estimated_value) if detail.card_ladder else None
    vault = detail.vault_item
    safe = usd(vault.safe_market_value) if vault else None
    comparables: list[tuple[Decimal, datetime]] = []
    transactions = vault.similar_item_transactions if vault else None
    for sale in transactions or []:
        price = usd(sale.sold_for)
        date = sale.sold_date
        if date is None or price is None:
            continue
        if date.tzinfo is None:
            date = date.replace(tzinfo=UTC)
        date = date.astimezone(UTC)
        if date <= now:
            comparables.append((price, date))

    def window(length: int) -> SalesWindow:
        start = now - timedelta(days=length)
        return SalesWindow(length, tuple(s for s in comparables if s[1] >= start))

    windows = tuple(window(length) for length in (7, 30, 90))
    sample = next((w for w in windows if w.days == days), None) or window(days)
    midpoint = sample.median_price
    source, discount = None, None
    for label, value in (
        ("Card Ladder", ladder),
        ("Vault", safe),
        ("Comp median", midpoint),
    ):
        if value is not None:
            source, discount = label, (value - cost) / value
            break
    vaulted = vault is not None and bool(
        (vault.origin_type or "").strip()
        or vault.safe_market_value
        or vault.suggested_asking_price
        or transactions
    )
    return Analysis(
        ladder,
        vaulted,
        safe,
        source,
        discount,
        days,
        len(sample.sales),
        midpoint,
        sample.latest,
        windows,
    )


@dataclass(frozen=True)
class Trade:
    cost: Decimal
    target: Decimal
    markup: Decimal

    @property
    def gross_profit(self) -> Decimal:
        return self.target - self.cost

    def premium(self, guide: Decimal) -> Decimal:
        return (self.cost - guide) / guide


def trade_summary(price: Decimal, fee: Decimal, markup: Decimal) -> Trade:
    cost = acquisition_cost(price, fee)
    target = (cost * (1 + markup)).quantize(Decimal("0.01"), rounding=ROUND_UP)
    return Trade(cost, target, markup)
