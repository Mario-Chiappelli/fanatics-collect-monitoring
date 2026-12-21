"""Per-card USD limits. Never round a bid up to an exchange increment."""

from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_FLOOR, ROUND_UP, Decimal

from automation.competition.model import Competition

from .config import AuctionConfig, Economics

CENT = Decimal("0.01")


def down(value: Decimal) -> Decimal:
    return max(Decimal(0), value).quantize(CENT, rounding=ROUND_DOWN)


def acquisition(hammer: Decimal, rules: Economics) -> Decimal:
    if not hammer.is_finite() or hammer <= 0 or hammer != down(hammer):
        raise ValueError("Hammer must be a positive USD cent amount")
    return (hammer * (1 + rules.buyer_premium) + rules.additional_costs).quantize(
        CENT, rounding=ROUND_UP
    )


def capital_limit(rules: Economics) -> Decimal:
    return down(
        (rules.maximum_acquisition_cost - rules.additional_costs)
        / (1 + rules.buyer_premium)
    )


def proceeds(resale: Decimal, rules: Economics) -> Decimal:
    if not resale.is_finite() or resale <= 0:
        raise ValueError("Resale must be positive and finite")
    return (resale * (1 - rules.resale_fee_rate) - rules.resale_costs).quantize(
        CENT, rounding=ROUND_FLOOR
    )


def valuation_limit(resale: Decimal, rules: Economics) -> Decimal:
    # Round the affordable all-in amount down first. The invoice rounds up.
    affordable = down(proceeds(resale, rules) / (1 + rules.minimum_markup))
    return down((affordable - rules.additional_costs) / (1 + rules.buyer_premium))


@dataclass(frozen=True)
class Estimate:
    cost: Decimal
    target: Decimal
    net: Decimal
    profit: Decimal
    markup: Decimal
    capital: Decimal
    valuation: Decimal

    @property
    def effective(self) -> Decimal:
        return min(self.capital, self.valuation)


def estimate(hammer: Decimal, resale: Decimal, rules: Economics) -> Estimate:
    cost = acquisition(hammer, rules)
    target = net_target(cost, rules)
    net = proceeds(resale, rules)
    profit = net - cost
    return Estimate(
        cost,
        target,
        net,
        profit,
        profit / cost,
        capital_limit(rules),
        valuation_limit(resale, rules),
    )


def net_target(cost: Decimal, rules: Economics) -> Decimal:
    return (cost * (1 + rules.minimum_markup)).quantize(CENT, rounding=ROUND_UP)


def resale_target(hammer: Decimal, rules: Economics) -> Decimal:
    """Gross asking price required to clear the target after selling costs."""
    net = net_target(acquisition(hammer, rules), rules)
    return ((net + rules.resale_costs) / (1 - rules.resale_fee_rate)).quantize(
        CENT, rounding=ROUND_UP
    )


def competitive_bid(
    result: Competition, rules: AuctionConfig, minimum: Decimal | None = None
) -> Decimal | None:
    if result.status != "complete" or not result.reference or not result.lowest:
        return None
    resale = min(result.reference.value, result.lowest - rules.competition.undercut)
    if resale <= 0:
        return None
    limit = min(capital_limit(rules), valuation_limit(resale, rules))
    if minimum and limit < minimum:
        return None
    if rules.bid_increment:
        start = minimum or Decimal(0)
        limit = start + ((limit - start) // rules.bid_increment) * rules.bid_increment
    return limit if limit > 0 else None
