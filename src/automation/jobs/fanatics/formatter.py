from dataclasses import dataclass
from decimal import Decimal, ROUND_UP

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
        if opportunity.previous_notified_price is not None:
            lines.append(f"Previous alert price: ${opportunity.previous_notified_price:.2f}")
        lines.extend([listing.url, ""])
    lines.append("Target assumes a fee-free FanCash sale; taxes and cash-out costs excluded.")
    return Notification(
        subject=f"Fanatics | {job_id} | {len(opportunities)} opportunities",
        body="\n".join(lines),
    )
