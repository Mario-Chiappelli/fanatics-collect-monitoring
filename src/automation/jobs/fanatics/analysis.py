from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_UP
from statistics import median

from automation.clients.crawlora.fanatics.models import ListingDetail, Money

from .config import EnrichmentConfig


def acquisition_cost(price: Decimal, fee: Decimal) -> Decimal:
    return (price * (1 + fee)).quantize(Decimal("0.01"), rounding=ROUND_UP)


def usd(money: Money | None) -> Decimal | None:
    if money and money.currency.upper() == "USD" and money.amount > 0:
        return money.amount
    return None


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

    def matches(self, config: EnrichmentConfig) -> bool:
        return (
            (not config.require_card_ladder or self.ladder is not None)
            and (not config.require_vault or self.vaulted)
            and self.sales >= config.min_sales
            and (config.min_discount is None or (
                self.discount is not None and self.discount >= config.min_discount
            ))
        )


def analyze(detail: ListingDetail, cost: Decimal, now: datetime, days: int) -> Analysis:
    ladder = usd(detail.card_ladder.estimated_value) if detail.card_ladder else None
    vault = detail.vault_item
    safe = usd(vault.safe_market_value) if vault else None
    prices = []
    latest = None
    start = now - timedelta(days=days)
    transactions = vault.similar_item_transactions if vault else None
    for sale in transactions or []:
        price = usd(sale.sold_for)
        date = sale.sold_date
        if date is None or price is None:
            continue
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        date = date.astimezone(timezone.utc)
        if start <= date <= now:
            prices.append(price)
            latest = max(latest, date) if latest else date

    midpoint = median(prices) if prices else None
    source, discount = None, None
    for label, value in (("Card Ladder", ladder), ("Vault", safe), ("Comp median", midpoint)):
        if value is not None:
            source, discount = label, (value - cost) / value
            break
    vaulted = vault is not None and bool(
        (vault.origin_type or "").strip() or vault.safe_market_value
        or vault.suggested_asking_price or transactions
    )
    return Analysis(ladder, vaulted, safe, source, discount,
                    days, len(prices), midpoint, latest)
