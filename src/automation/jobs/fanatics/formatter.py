from dataclasses import dataclass
from decimal import Decimal, ROUND_UP

from automation.notifications.models import Notification

from .config import NotificationConfig
from .state import PublicListing

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Opportunity:
    listing: PublicListing
    previous_notified_price: Decimal | None = None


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
        cost = (listing.price * (1 + config.acquisition_fee_rate)).quantize(
            CENT, rounding=ROUND_UP
        )
        target = (cost * (1 + config.target_markup)).quantize(CENT, rounding=ROUND_UP)
        lines.extend([
            listing.title,
            f"Price: ${listing.price:.2f}",
            f"Great Deal: {'yes' if listing.great_price is True else 'not confirmed'}",
            f"Estimated all-in cost: ${cost:.2f}",
            f"Target resale: ${target:.2f}",
            f"Target gross profit (not guaranteed): ${target - cost:.2f}",
        ])
        if opportunity.previous_notified_price is not None:
            lines.append(f"Previous alert price: ${opportunity.previous_notified_price:.2f}")
        lines.extend([listing.url, ""])
    lines.append("Target assumes a fee-free FanCash sale; taxes and cash-out costs excluded.")
    return Notification(
        subject=f"Fanatics | {job_id} | {len(opportunities)} opportunities",
        body="\n".join(lines),
    )
