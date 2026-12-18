from datetime import datetime
from decimal import Decimal
from html import escape
from uuid import UUID
from zoneinfo import ZoneInfo

from automation.clients.crawlora.fanatics.auctions import WeeklyLot
from automation.clients.pokemon_price_tracker.identity import parse_title
from automation.jobs.fanatics.analysis import usd
from automation.jobs.fanatics.email_html import (
    BLUE,
    INK,
    TABLE,
    card_art,
    card_header,
    comparison_bars,
    heading,
    layout,
    tracker,
)
from automation.jobs.fanatics.report import identity, thumbnail
from automation.notifications.models import Notification

from .art import catalog_art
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
    photo = thumbnail(item.image_url)
    catalog = None if photo else catalog_art(item.listing.title)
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
        ("Effective max bid", money(row.effective_bid)),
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
            f"Room to markup limit {money(trade.valuation - bids.basis)}",
            f"Est. proceeds {money(trade.net)}",
            f"Potential profit {money(trade.profit)} ({trade.markup:.1%})",
            f"Target net {money(trade.target)}",
        ]
    source = row.bid_source
    source_label = BENCHMARKS[source] if source else "Unavailable"
    if source and source != cfg.benchmark:
        source_label += " fallback"
    info.append(f"Bid basis · {source_label}")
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
    if min(scan.reportable, cfg.max_results) > 10:
        name, meta = identity(item)
        highlights = [f"Est. all-in {money(cost)}"]
        if bids.minimum:
            highlights.append(f"Next {money(bids.minimum)}")
        if row.effective_bid is not None:
            highlights.append(f"Max bid {money(row.effective_bid)} · {source_label}")
            highlights.append(f"Budget ceiling {money(capital_limit(cfg))}")
        if trade:
            highlights.extend(
                [
                    f"Potential profit {money(trade.profit)}",
                ]
            )
        highlights.extend(f"{BENCHMARKS[k]} {money(v)}" for k, v in row.prices.items())
        highlights.extend(row.flags)
        return compact_card(
            url,
            name,
            meta,
            photo,
            index,
            *current,
            " · ".join(highlights),
            catalog=catalog,
        ), text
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
        f"<tr><td>{BENCHMARKS[k]}{' (bid basis)' if k == source else ''}</td>"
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
{card_header(item, index, image_width=76, catalog=catalog)}<p>{escape(event)}</p>
<table {TABLE} class="soft" style="background:#eaf2fc;border-radius:8px"><tr>{cells}</tr></table>
<table {TABLE} style="margin-top:10px;font-size:12px">{"".join(lines)}</table>{bars}{ceilings}{tracker(item)}
<div style="margin:10px 0">{flags}</div>
<a class="action" href="{escape(url)}" style="display:block;background:{INK};padding:12px;text-align:center;color:white;text-decoration:none;border-radius:8px;font-weight:bold">View auction lot ↗</a>
</td></tr></table></td></tr>"""
    return html, text


def search_card(lot: WeeklyLot, index: int, scan: Scan) -> tuple[str, str]:
    url = f"https://www.fanaticscollect.com/weekly/{UUID(lot.id)}"
    amount = money(usd(lot.current_price))
    card = parse_title(lot.title)
    title = lot.title[:160]
    meta = "PSA 10"
    if card and card.set_name:
        title = f"{card.name.title()} #{card.number.upper()}"
        meta += f" · {card.set_name.title()}"
    src = thumbnail(lot.image_primary) or thumbnail(lot.image_secondary)
    price = scan.ladder_prices.get(lot.id)
    label = "Card Ladder · cached" if lot.id in scan.cached_ladder else "Card Ladder"
    extra = f"{label} {money(price)}" if price else ""
    return compact_card(
        url,
        title,
        meta,
        src,
        index,
        "Search price",
        amount,
        extra,
        catalog=None if src else catalog_art(lot.title),
    ), f"{lot.title} · {amount} · {extra} · {url}"


def compact_card(
    url: str,
    title: str,
    meta: str,
    src: str | None,
    index: int,
    label: str,
    amount: str,
    extra: str = "",
    *,
    catalog: str | None = None,
) -> str:
    more = (
        f'<div class="sub" style="font-size:12px;line-height:1.5;margin-top:8px">{escape(extra)}</div>'
        if extra
        else ""
    )
    art = card_art(src, title, index, 72, catalog=catalog)
    if catalog:
        meta += " · Catalog art"
    return f"""<tr><td class="panel" bgcolor="#ffffff" style="padding:12px;border-radius:12px;border-top:8px solid #edf1f8;color:{INK}">
<table {TABLE}><tr><td width="84" align="center">{art}</td>
<td style="padding-left:8px;overflow-wrap:anywhere">
<b style="font-size:18px">{escape(title)}</b>
<div class="sub" style="font-size:12px;color:#526580;margin:4px 0 10px">{escape(meta)}</div>
<table {TABLE}><tr><td><small class="sub">{label}</small><br><b style="font-size:21px">{amount}</b></td>
<td align="right"><a class="action" style="display:inline-block;background:#23458a;color:white;border-radius:8px;padding:10px;font-size:13px;text-decoration:none" href="{url}">View lot ↗</a></td></tr></table>
</td></tr></table>{more}</td></tr>"""


def render(scan: Scan, cfg: AuctionConfig, preview: bool = False) -> Notification:
    title = "Fanatics Collect · Weekly Auctions"
    status = "Partial" if scan.partial else "Complete"
    summary = f"{len(scan.ranked)} {'candidate' if len(scan.ranked) == 1 else 'candidates'} · {scan.evaluated} evaluated"
    if scan.matched_lots and not scan.evaluated:
        summary = f"{scan.matched_lots} search {'match' if scan.matched_lots == 1 else 'matches'} · 0 evaluated"
    if not scan.ranked and scan.reportable:
        summary = (
            f"{scan.reportable} {'lot' if scan.reportable == 1 else 'lots'} to review"
        )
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
    if scan.reportable > cfg.max_results:
        summary = f"Showing {cfg.max_results} of {scan.reportable} lots"
    body = [title, summary, subtitle, notice]
    html = f'<tr><td class="sub" style="padding:12px 6px;color:{INK};font-size:13px">{escape(events)} · {scan.examined} examined · {scan.details} checked · {status}</td></tr>'
    diagnostics = [*sorted(scan.partial)]
    if scan.unchecked and not scan.details and diagnostics:
        reason = escape(" · ".join(diagnostics))
        html += f'<tr><td style="padding:10px;background:#fff3d6;color:#854500;font-size:13px"><b>No live lot checks</b><br>{reason}</td></tr>'
    empty_preview = preview and not scan.ranked and not scan.uncertain
    if empty_preview:
        stats = f"Returned {scan.discovered} · Evaluated {scan.evaluated}"
        reasons = [f"{count} × {reason}" for reason, count in scan.reasons.items()]

        if scan.duplicates:
            reasons.append(f"{scan.duplicates} duplicates")
        if not scan.discovered:
            reasons.append("No search rows available for this preview")
        body.extend([stats, *reasons])
        diagnostics.extend(reasons)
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
        note = "Search prices only. Verify the next bid and all-in cost."
        body.extend([label, note])
        html += f'<tr><td>{heading(label)}</td></tr><tr><td class="sub" style="padding:8px;font-size:13px;color:#506480">{note}</td></tr>'
        for lot in scan.unchecked[:remaining]:
            shown += 1
            card, text = search_card(lot, shown, scan)
            html += card
            body.append(text)
    footer = (
        f"Showing {shown} of {scan.reportable}. The highlighted bid targets your markup and may exceed your budget. "
        "Estimates use the next bid when known, otherwise the current or opening bid. "
        "Ceilings are theoretical. Verify increments, expenses and lot close before bidding."
    )
    if not scan.ranked and not scan.uncertain:
        footer = f"Showing {shown} of {scan.reportable}. Check live bids and all expenses before bidding."
    if diagnostics:
        html += f'<tr><td class="sub" style="font-size:12px;padding:14px;color:#526580">{escape(" · ".join(diagnostics))}</td></tr>'
    return Notification(
        f"Weekly auctions | {summary} | {status}",
        "\n\n".join([*body, footer]),
        layout(html, summary, subtitle, preview, footer, title),
    )
