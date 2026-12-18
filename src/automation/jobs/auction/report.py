from datetime import datetime
from decimal import Decimal
from html import escape
from uuid import UUID
from zoneinfo import ZoneInfo

from automation.jobs.fanatics.email_html import (
    BLUE,
    INK,
    TABLE,
    card_header,
    comparison_bars,
    heading,
    layout,
    tracker,
)
from automation.notifications.models import Notification

from .config import AuctionConfig
from .economics import acquisition, capital_limit
from .ranking import BENCHMARKS, Candidate, Scan


def eastern(value: datetime) -> str:
    return value.astimezone(ZoneInfo("America/New_York")).strftime("%b %d, %I:%M %p %Z")


def money(value: Decimal | None) -> str:
    return "Unknown" if value is None else f"${value:.2f}"


def listing(
    row: Candidate, index: int, cfg: AuctionConfig, scan: Scan
) -> tuple[str, str]:
    item, bids, trade = row.item, row.bids, row.estimate
    url = f"https://www.fanaticscollect.com/weekly/{UUID(item.listing.id)}"
    cost = acquisition(bids.basis, cfg)
    close = row.event.closing(scan.now)
    window = (
        "Extended window"
        if row.event.ends_at and row.event.ends_at <= scan.now
        else "Scheduled"
    )
    event = f"{row.event.name} · {window} {eastern(close) if close else 'unknown'} · {', '.join(row.terms)}"
    current = (
        ("Hammer", money(bids.current))
        if bids.current
        else ("Opening", money(bids.start))
    )
    metrics = [
        current,
        ("Est. all-in", money(cost)),
        ("Effective max bid", money(trade.effective if trade else None)),
    ]
    info = [
        f"Next bid {money(bids.minimum)}",
        f"Budget ceiling {money(capital_limit(cfg))}",
    ]
    if bids.observed_at:
        info.append(f"Bid checked {eastern(bids.observed_at)}")
    if trade:
        info += [
            f"Resale estimate {money(row.prices[cfg.benchmark])}",
            f"Bid room {money(trade.effective - bids.basis)}",
            f"Est. proceeds {money(trade.net)}",
            f"Potential profit {money(trade.profit)} ({trade.markup:.1%})",
            f"Target net {money(trade.target)}",
        ]
    info.append(f"Primary: {BENCHMARKS[cfg.benchmark]}")
    if item.analysis and item.analysis.sales:
        info.append(f"Fanatics 90d: {item.analysis.sales} comps")
    extra = []
    if item.market and item.market.data:
        data = item.market.data
        info.append(
            ("Tracker updated " if data.updated_at else "Retrieved ")
            + eastern(data.updated_at or data.retrieved_at)
        )
        if data.count is not None:
            extra.append(f"PSA 10 history: {data.count} sales")
        if data.daily_volume_7d is not None:
            extra.append(f"Recent sales/day: {data.daily_volume_7d:.2f}")
        if data.confidence:
            extra.append(f"Confidence: {data.confidence}")
        if data.trend:
            extra.append(f"Trend: {data.trend}")
    refs = [
        f"{BENCHMARKS[key]} {money(price)}"
        + (
            f" → valuation ceiling {money(row.ceilings[key])}"
            if key in row.ceilings
            else ""
        )
        for key, price in row.prices.items()
    ]
    text = "\n".join(
        [
            item.listing.title,
            event,
            " · ".join(f"{k} {v}" for k, v in metrics),
            " · ".join(info),
            *refs,
            *extra,
            *row.flags,
            url,
        ]
    )
    cells = ""
    for label, value in metrics:
        emphasis = (
            "background:#23458a;color:#fff;border-radius:8px;"
            if label == "Effective max bid"
            else ""
        )
        cells += (
            f'<td align="center" width="33%" style="{emphasis}padding:10px 2px;font-size:12px">'
            f'{label}<br><b class="money" style="font-size:22px">{value}</b></td>'
        )
    lines = []
    for i in range(0, len(info), 2):
        pair = "".join(
            f'<td width="50%" style="padding:3px 4px">{escape(label)}</td>'
            for label in info[i : i + 2]
        )
        lines.append(f"<tr>{pair}</tr>")
    points = [(BENCHMARKS[k], v, BLUE) for k, v in row.prices.items()]
    bars = comparison_bars([*points, ("Est. all-in", cost, INK)]) if points else ""
    comparisons = "".join(
        f"<tr><td>{BENCHMARKS[k]}{' (primary)' if k == cfg.benchmark else ''}</td>"
        f'<td align="right"><b>{money(v)}</b></td></tr>'
        for k, v in row.ceilings.items()
    )
    flags = " ".join(
        f'<span style="display:inline-block;margin:3px;padding:4px 6px;background:#fff1d5;color:#834200;border-radius:5px">{escape(flag)}</span>'
        for flag in row.flags
    )
    ceilings = (
        heading("Valuation-only hammer ceilings")
        + f'<table {TABLE} style="font-size:12px">{comparisons}</table>'
        if comparisons
        else ""
    )
    html = f"""<tr><td style="padding-top:14px"><table {TABLE}><tr>
<td class="pad panel" bgcolor="#ffffff" style="padding:20px;border-radius:12px;color:{INK};font-size:13px;line-height:1.6">
{card_header(item, index)}<p>{escape(event)}</p>
<table {TABLE} class="soft" style="background:#eaf2fc;border-radius:8px"><tr>{cells}</tr></table>
<table {TABLE} style="margin-top:10px;font-size:12px">{"".join(lines)}</table>{bars}{ceilings}{tracker(item)}
<div style="margin:10px 0">{flags}</div>
<a class="action" href="{escape(url)}" style="display:block;background:{INK};padding:12px;text-align:center;color:white;text-decoration:none;border-radius:8px;font-weight:bold">View auction lot ↗</a>
</td></tr></table></td></tr>"""
    return html, text


def render(scan: Scan, cfg: AuctionConfig, preview: bool = False) -> Notification:
    title = "Fanatics Collect · Weekly Auctions"
    status = "Partial" if scan.partial else "Complete"
    summary = f"{len(scan.ranked)} {'candidate' if len(scan.ranked) == 1 else 'candidates'} · {scan.evaluated} evaluated"
    if scan.matched_lots and not scan.evaluated:
        summary = f"{scan.matched_lots} search {'match' if scan.matched_lots == 1 else 'matches'} · 0 evaluated"
    if not scan.ranked and scan.reportable:
        summary = f"{scan.reportable} {'lot' if scan.reportable == 1 else 'lots'} to review · 0 ranked"
    subtitle = f"{eastern(scan.now)} · {', '.join(cfg.search_terms)}"
    subtitle += (
        f" · Cap {money(cfg.maximum_acquisition_cost)} · Premium {cfg.buyer_premium:.2%}"
        f" · Min. markup {cfg.minimum_markup:.2%}"
    )
    if cfg.additional_costs:
        subtitle += f" · Extras {money(cfg.additional_costs)}"
    events = (
        ", ".join(event.name for event in scan.events)
        or "No confirmed live weekly auctions"
    )
    notice = " · ".join(
        [
            status,
            events,
            f"{scan.examined} examined",
            f"{scan.matched_lots} search matches",
            f"{scan.details} detail checks",
            *sorted(scan.partial),
        ]
    )
    body = [title, summary, subtitle, notice]
    html = f'<tr><td class="sub" style="padding:12px 6px;color:{INK};font-size:13px">{escape(notice)}</td></tr>'
    empty_preview = preview and not scan.ranked and not scan.uncertain
    if empty_preview:
        stats = f"Returned {scan.discovered} · Evaluated {scan.evaluated}"
        reasons = [f"{count} × {reason}" for reason, count in scan.reasons.items()]

        if scan.duplicates:
            reasons.append(f"{scan.duplicates} duplicates")
        if not scan.discovered:
            reasons.append("No search rows available for this preview")
        for line in [stats, *reasons]:
            body.append(line)
            html += f'<tr><td class="panel" bgcolor="#ffffff" style="padding:5px 12px;font-size:13px;color:{INK}">{escape(line)}</td></tr>'
        if scan.samples and not scan.unchecked:
            label = "Excluded lots · not recommendations"
            body.append(label)
            html += f"<tr><td>{heading(label)}</td></tr>"
            for name, price, reason in scan.samples[: cfg.max_results]:
                detail = reason
                if price is not None and 0 < price < Decimal("1e12"):
                    detail += f" · Unverified search price {money(price)}"
                body.append(f"{name} — {detail}")
                html += f'<tr><td style="padding:12px;background:#fff;border-bottom:4px solid #edf2fa;color:{INK};font-size:14px"><b>{escape(name)}</b><br><span style="font-size:12px;color:#506480">{escape(detail)}</span></td></tr>'
    shown = 0
    for group, rows in [
        ("Ranked opportunities", scan.ranked),
        ("Uncertain · outside ranking", scan.uncertain),
    ]:
        subset = rows[: cfg.max_results - shown]
        if not subset:
            continue
        body.append(group)
        html += f"<tr><td>{heading(group)}</td></tr>"
        for row in subset:
            shown += 1
            card, text = listing(row, shown, cfg, scan)
            html += card
            body.append(text)
    remaining = cfg.max_results - shown
    if scan.unchecked and remaining:
        label = "Matching lots · prices unverified"
        note = "Search prices only. Verify the next bid, all-in cost and vault eligibility."
        body.extend([label, note])
        html += f'<tr><td>{heading(label)}</td></tr><tr><td class="sub" style="padding:8px;font-size:13px;color:#506480">{note}</td></tr>'
        for key, name, amount in scan.unchecked[:remaining]:
            shown += 1
            url = f"https://www.fanaticscollect.com/weekly/{UUID(key)}"
            body.append(f"{name} · {money(amount)} · {url}")
            html += f'<tr><td class="panel" bgcolor="#ffffff" style="padding:12px;border-bottom:4px solid #edf2fa;font-size:14px;color:{INK}"><b>{escape(name)}</b><br><b>{money(amount)}</b> · Search price · <a class="sub" style="color:#2453ad" href="{url}">View lot</a></td></tr>'
    footer = (
        f"Showing {shown} of {scan.reportable}. Only the effective max bid applies both ceilings. "
        "Estimates use the next bid when known, otherwise the current or opening bid. "
        "Ceilings are theoretical. Verify increments, expenses, vault delivery and lot close before bidding."
    )
    if not scan.ranked:
        footer = f"Showing {shown} of {scan.reportable}. Check live bids and all expenses before bidding."
    return Notification(
        f"Weekly auctions | {summary} | {status}",
        "\n\n".join([*body, footer]),
        layout(html, summary, subtitle, preview, footer, title),
    )
