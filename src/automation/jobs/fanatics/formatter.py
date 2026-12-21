from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from automation.market import MarketResult
from automation.notifications.competition import render_supply
from automation.notifications.models import Notification

from .analysis import trade_summary
from .config import NotificationConfig
from .email_html import render
from .filters import public_listing_url
from .report import Opportunity, comparison_url, indicators, window90

__all__ = ["Opportunity", "format_opportunities", "market_lines"]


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
        counts = [
            f"Historical sales: {data.count if data.count is not None else 'unknown'}"
        ]
        for key, name in (("ebay", "eBay"), ("fanatics", "Fanatics")):
            if data.sources and key in data.sources:
                counts.append(f"{name}: {data.sources[key]}")
        lines.append(" | ".join(counts))
    if data.daily_volume_7d is not None:
        lines.append(
            f"Estimated sales in provider's last 7 days: {data.daily_volume_7d * 7:.0f}"
        )
    if data.last_sale:
        lines.append(f"Last sale: {data.last_sale:%Y-%m-%d}")
    updated = (
        data.updated_at.isoformat(timespec="minutes") if data.updated_at else "unknown"
    )
    lines.append(
        f"Updated: {updated} | Retrieved: {data.retrieved_at.isoformat(timespec='minutes')}"
    )
    return lines


def format_opportunities(
    job_id: str,
    opportunities: list[Opportunity],
    config: NotificationConfig,
    now: datetime | None = None,
    *,
    preview: bool = False,
) -> Notification:
    eastern = (now or datetime.now(UTC)).astimezone(ZoneInfo("America/New_York"))
    stamp = eastern.strftime("%b %d, %Y · %I:%M %p %Z").replace("· 0", "· ")
    search = (
        job_id.removeprefix("fanatics-")
        .replace("-", " ")
        .title()
        .replace("Pokemon", "Pokémon")
    )
    count = len(opportunities)
    new = sum(item.previous_notified_price is None for item in opportunities)
    if new == count:
        summary = f"{new} new {'opportunity' if new == 1 else 'opportunities'}"
    elif new:
        summary = f"{new} new · {count - new} repriced"
    else:
        summary = f"{count} repriced {'opportunity' if count == 1 else 'opportunities'}"
    lines = ["Fanatics Collect Market Monitor", summary, f"{search} · {stamp}", ""]
    if not count:
        lines.append("No new or repriced listings qualified for an alert.")
    cards = []
    for opportunity in opportunities:
        listing = opportunity.listing
        trade = trade_summary(
            listing.price, config.acquisition_fee_rate, config.target_markup
        )
        cards.append((opportunity, trade))
        cost, target = trade.cost, trade.target
        lines.append(listing.title)
        if opportunity.previous_notified_price is None:
            lines.append(opportunity.alert_label)
        else:
            lines.append(f"{opportunity.alert_label} · Now ${listing.price:.2f}")
            lines.append(
                f"Previous alert price: ${opportunity.previous_notified_price:.2f}"
            )
        if listing.great_price:
            lines.append("Fanatics · Great Deal")
        if opportunity.previous_notified_price is None and cost != listing.price:
            lines.append(f"Listed: ${listing.price:.2f}")
        lines.extend(
            [
                f"Acquisition Price: ${cost:.2f} (estimated all-in)",
                f"{(trade.markup * 100).normalize():f}% markup target: ${target:.2f}",
                f"Target gross profit (not guaranteed): +${trade.gross_profit:.2f}",
            ]
        )
        if result := opportunity.analysis:
            if result.windows:
                lines.append("Fanatics comparable sales")
                for window in result.windows:
                    high = window.high
                    if high is None:
                        lines.append(
                            f"{window.days} days: no comparable USD sales returned"
                        )
                        continue
                    price, date = high
                    hits = window.at_or_above(target)
                    lines.append(
                        f"{window.days}-day high: ${price:.2f} on {date:%Y-%m-%d} | "
                        f"{hits} of {len(window.sales)} at or above target"
                    )
            if result.ladder is not None:
                lines.append(f"Card Ladder: ${result.ladder:.2f}")
            if result.vault_value is not None and result.vault_value != result.ladder:
                lines.append(f"Vault market value: ${result.vault_value:.2f}")
            if result.sales:
                lines.append(
                    f"Comparable USD sales ({result.days} days): {result.sales}"
                )
            if result.median_price is not None and result.latest:
                lines.append(
                    f"Median: ${result.median_price:.2f} | Latest: {result.latest:%Y-%m-%d}"
                )
            sample = window90(opportunity)
            if sample and (rate := sample.hit_rate(target)) is not None:
                lines.append(f"90-day hit rate: {rate:.0%}")
            if result.discount is not None and result.discount >= 0:
                lines.append(
                    f"All-in discount vs {result.source}: {result.discount:.1%}"
                )
            elif result.discount is None:
                lines.append("Valuation unavailable")
        if opportunity.market:
            lines.extend(market_lines(opportunity.market))
        lines.extend(
            note for tone, note in indicators(opportunity, trade) if tone != "gain"
        )
        if supply := render_supply(opportunity.competition)[1]:
            lines.append(supply)
        if sales := opportunity.ebay.text:
            lines.append(sales)
        if url := public_listing_url(listing.url):
            lines.append(f"View on Fanatics Collect: {url}")
        if comparison := comparison_url(listing.title):
            lines.append(f"Compare Buy Now listings: {comparison}")
        lines.append("")
    if cards:
        lines.append(
            "Targets assume fee-free FanCash resale. Taxes and cash-out costs excluded."
        )
    return Notification(
        subject=f"Fanatics Collect | {search} | {summary}",
        body="\n".join(lines),
        html=render(cards, summary, search, stamp, preview),
    )
