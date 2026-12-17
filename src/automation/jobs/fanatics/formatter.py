from dataclasses import dataclass
from decimal import ROUND_UP, Decimal

from automation.market import MarketResult
from automation.notifications.models import Notification

from .analysis import Analysis, acquisition_cost
from .config import NotificationConfig
from .state import PublicListing

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Opportunity:
    listing: PublicListing
    previous_notified_price: Decimal | None = None
    analysis: Analysis | None = None
    market: MarketResult | None = None


def market_lines(result: MarketResult) -> list[str]:
    data = result.data
    if not data:
        return [f"{result.provider}: market data unavailable"]
    label = f"{result.provider} | {data.grader} {data.grade} | eBay + Fanatics"
    if result.stale:
        label += " | STALE"
    lines = [label]
    if data.smart_price is not None:
        details = [f"Smart Market Price (estimate): ${data.smart_price:.2f}"]
        if data.confidence:
            details.append(f"{data.confidence} confidence")
        if data.window_days:
            details.append(f"{data.window_days} days")
        if data.outlier:
            details.append("flagged outlier")
        lines.append(" | ".join(details))
    summary = []
    if data.median is not None:
        summary.append(f"Historical median: ${data.median:.2f}")
    if data.median_7d is not None:
        summary.append(f"7-day median: ${data.median_7d:.2f}")
    if data.trend:
        summary.append(f"Trend: {data.trend}")
    if summary:
        lines.append(" | ".join(summary))
    if data.count is not None or data.sources:
        counts = [f"Historical sales: {data.count if data.count is not None else 'unknown'}"]
        for key, name in (("ebay", "eBay"), ("fanatics", "Fanatics")):
            if data.sources and key in data.sources:
                counts.append(f"{name}: {data.sources[key]}")
        lines.append(" | ".join(counts))
    if data.daily_volume_7d is not None:
        lines.append(f"Estimated sales in provider's last 7 days: {data.daily_volume_7d * 7:.0f}")
    if data.last_sale:
        lines.append(f"Last sale: {data.last_sale:%Y-%m-%d}")
    updated = data.updated_at.isoformat(timespec="minutes") if data.updated_at else "unknown"
    lines.append(f"Updated: {updated} | Retrieved: {data.retrieved_at.isoformat(timespec='minutes')}")
    return lines


def format_opportunities(
    job_id: str,
    opportunities: list[Opportunity],
    config: NotificationConfig,
) -> Notification:
    lines = [
        f"{job_id}: {len(opportunities)} new or repriced listings",
        "Verify availability, value, fees, and liquidity before buying.",
        "",
    ]
    for opportunity in opportunities:
        listing = opportunity.listing
        cost = acquisition_cost(listing.price, config.acquisition_fee_rate)
        target = (cost * (1 + config.target_markup)).quantize(CENT, rounding=ROUND_UP)
        lines.extend([
            listing.title,
            f"Price: ${listing.price:.2f}",
            f"Great Deal: {'yes' if listing.great_price is True else 'not confirmed'}",
            f"Estimated all-in cost: ${cost:.2f}",
            f"Target resale: ${target:.2f}",
            f"Target gross profit (not guaranteed): ${target - cost:.2f}",
        ])
        if result := opportunity.analysis:
            if result.windows:
                lines.append(
                    f"Fanatics comparable sales | {(config.target_markup * 100).normalize():f}% markup target: ${target:.2f}"
                )
                for window in result.windows:
                    high = window.high
                    if high is None:
                        lines.append(f"{window.days} days: no comparable USD sales returned")
                        continue
                    price, date = high
                    hits = window.at_or_above(target)
                    lines.append(
                        f"{window.days}-day high: ${price:.2f} on {date:%Y-%m-%d} | "
                        f"{hits} of {len(window.sales)} at or above target"
                    )
            lines.append("Vault metadata: " + ("available" if result.vaulted else "unavailable"))
            if result.ladder is not None:
                lines.append(f"Card Ladder: ${result.ladder:.2f}")
            if result.vault_value is not None:
                lines.append(f"Vault market value: ${result.vault_value:.2f}")
            lines.append(f"Comparable USD sales ({result.days} days): {result.sales}")
            if result.median_price is not None and result.latest:
                lines.append(f"Median: ${result.median_price:.2f} | Latest: {result.latest:%Y-%m-%d}")
            if result.discount is not None:
                lines.append(f"All-in discount vs {result.source}: {result.discount:.1%}")
            else:
                lines.append("Valuation unavailable")
        if opportunity.market:
            lines.extend(market_lines(opportunity.market))
        if opportunity.previous_notified_price is not None:
            lines.append(f"Previous alert price: ${opportunity.previous_notified_price:.2f}")
        lines.extend([listing.url, ""])
    lines.append("Target assumes a fee-free FanCash sale; taxes and cash-out costs excluded.")
    return Notification(
        subject=f"Fanatics | {job_id} | {len(opportunities)} opportunities",
        body="\n".join(lines),
    )
