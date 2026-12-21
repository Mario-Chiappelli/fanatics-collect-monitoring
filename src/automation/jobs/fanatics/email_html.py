"""Table-based, self-contained email components. Escape dynamic text at output."""

import re
from decimal import Decimal
from html import escape

from automation.notifications.competition import render_supply
from automation.notifications.ebay import SalesLink

from .analysis import Trade
from .filters import public_listing_url
from .report import (
    Opportunity,
    comparison_url,
    identity,
    indicators,
    thumbnail,
    window90,
)

INK = "#122343"
MUTED = "#51667b"
BLUE = "#355acb"
SLATE = "#899db7"
COLORS = {"gain": "#087252", "risk": "#b93139", "caution": "#935600"}
TABLE = 'role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"'
CSS = """
@media screen and (max-width:480px){
 .outer{padding:10px 6px!important}
 .pad{padding:15px 12px!important}
 .money{font-size:19px!important}
 .label{font-size:11px!important}
 .name{font-size:22px!important}
 .hero{font-size:25px!important}
 .kicker{font-size:10px!important;letter-spacing:.6px!important}
 .metric{font-size:16px!important}
 .detail{font-size:12px!important}
 .badge{font-size:10px!important;padding:4px 6px!important}
 .plot{width:36%!important}
}
@media (prefers-color-scheme:dark){
 .page{background:#101924!important}
 .panel{background:#1b2a39!important;border-color:#364557!important;color:#f5f8ff!important}
 .soft{background:#25394d!important}
 .sub{color:#c0cede!important}
 .profit{background:#103f39!important}
 .gain{color:#6de4b8!important}
 .risk{color:#ff999e!important}
 .caution{color:#ffd180!important}
 .ext{color:#96c6ff!important}
 .basis{background:#e1eaf4!important}
 .rule{border-color:#3b4d5e!important}
 .track{background:#3b4d5e!important}
 .action{background:#122343!important;color:#ffffff!important}
}
"""


def heading(text: str) -> str:
    return (
        f'<div class="sub" style="margin:17px 0 7px;color:{MUTED};font-size:11px;'
        f'font-weight:bold;letter-spacing:1px;text-transform:uppercase">{text}</div>'
    )


def card_art(
    image_url: str | None,
    title: str,
    index: int,
    width: int = 44,
    *,
    catalog: str | None = None,
) -> str:
    src = thumbnail(image_url)
    if (
        not src
        and catalog
        and re.fullmatch(
            r"https://(?:images[.]pokemontcg[.]io/[a-z0-9]+/[0-9]+"
            r"|assets[.]tcgdex[.]net/en/me/me0(?:[1-5]|2[.]5)/[0-9]{3}/low)[.]png",
            catalog,
        )
    ):
        src = catalog
    if src:
        art = (
            f'<img src="{escape(src)}" width="{width}" alt="{escape(title)}" '
            f'style="display:block;width:{width}px;height:auto;border-radius:5px;border:0">'
        )
    else:
        # Numbered card backs keep multi-listing digests easy to scan without images.
        art = f"""<table role="presentation" width="40" cellpadding="0" cellspacing="0"><tr>
<td align="center" height="52" bgcolor="{INK}" style="border-radius:6px;color:#fff;
background-image:linear-gradient(145deg,#263983 5%,#405cba 48%,#274697 49%,#162853 100%)">
<div style="color:#a4f1e0;font-size:13px;line-height:16px">✦</div>
<b style="font-size:17px;letter-spacing:1px">{index:02}</b></td></tr></table>"""
    return art


def card_header(
    item: Opportunity, index: int, *, image_width: int = 44, catalog: str | None = None
) -> str:
    title, details = identity(item)
    badge = ""
    art = card_art(item.image_url, title, index, image_width, catalog=catalog)
    if catalog:
        details += " · Catalog art"
    if item.listing.great_price:
        badge = (
            '<span class="badge" style="display:inline-block;background:#e6edff;color:#2a4892;'
            'font-size:11px;font-weight:bold;padding:3px 8px;border-radius:12px">Fanatics · Great Deal</span>'
        )
    return f"""<table {TABLE}><tr><td width="{image_width + 10}" valign="middle">{art}</td>
<td style="overflow-wrap:anywhere">{badge}
<div class="name" style="font-size:26px;letter-spacing:-.6px;line-height:1.25;font-weight:bold">{escape(title)}</div>
<div class="sub detail" style="font-size:13px;color:{MUTED};line-height:1.45">{escape(details)}</div>
</td></tr></table>"""


def listing_status(item: Opportunity) -> str:
    previous = item.previous_notified_price
    color = BLUE if previous is None else COLORS["gain"]
    price = ""
    if previous is not None:
        price = f"Previous alert: ${previous:.2f} → Now ${item.listing.price:.2f}"
    return (
        f'<div style="margin-top:12px;padding:10px 12px;background:{color};'
        'border-radius:8px;color:#ffffff;font-size:15px;line-height:1.5">'
        f'<b style="display:block;font-size:13px;letter-spacing:.6px;text-transform:uppercase">{item.alert_label}</b>'
        f"{price}</div>"
    )


def financials(item: Opportunity, trade: Trade) -> str:
    def cell(label: str, value: str, note: str, profit: bool = False) -> str:
        tone = "gain" if profit else ""
        color = f"color:{COLORS['gain']};" if profit else ""
        style = "background:#ddf6eb;border-radius:10px" if profit else ""
        panel = "profit" if profit else ""
        return f"""<td class="{panel}" width="33%" valign="top" align="center" style="padding:12px 1px;{style}">
<div class="sub label" style="font-size:12px;color:{MUTED}">{label}</div>
<div class="money {tone}" style="{color}font-size:27px;letter-spacing:-.7px;font-weight:bold;line-height:1.42">{value}</div>
<div class="sub label" style="font-size:12px;color:{MUTED}">{note}</div></td>"""

    cost_note = (
        "Est. all-in"
        if item.listing.price == trade.cost
        else f"List ${item.listing.price:.2f}"
    )
    markup = f"{(trade.markup * 100).normalize():f}% markup"
    cells = (
        cell("Acquisition", f"${trade.cost:.2f}", cost_note)
        + cell("Target resale", f"${trade.target:.2f}", markup)
        + cell("Gross profit", f"+${trade.gross_profit:.2f}", "Hypothetical", True)
    )
    return (
        f'<table {TABLE} class="soft" style="background:#eff4f9;border-radius:9px;'
        f'margin-top:14px;table-layout:fixed"><tr>{cells}</tr></table>'
    )


def valuations(item: Opportunity, trade: Trade) -> str:
    points: list[tuple[str, Decimal, str]] = []
    analysis = item.analysis
    sample = window90(item)
    if analysis:
        for window in analysis.windows:
            if window.days in (30, 90) and window.high:
                points.append((f"Fanatics {window.days}d high", window.high[0], SLATE))
        midpoint = sample.median_price if sample else None
        if midpoint is not None:
            points.append(("Fanatics 90d median", midpoint, SLATE))
        elif analysis.median_price is not None:
            points.append(
                (f"Fanatics {analysis.days}d median", analysis.median_price, SLATE)
            )
        if analysis.ladder:
            points.append(("Card Ladder", analysis.ladder, BLUE))
        if analysis.vault_value and analysis.vault_value != analysis.ladder:
            points.append(("Vault value", analysis.vault_value, BLUE))
    data = item.market.data if item.market else None
    if data:
        if data.smart_price is not None:
            points.append(("Tracker smart price", data.smart_price, BLUE))
        if data.median_7d is not None:
            points.append(("Tracker 7d median", data.median_7d, BLUE))
        elif data.median is not None:
            points.append(("Tracker historical median", data.median, BLUE))
    if not points:
        return ""
    points.extend(
        [
            ("Acquisition", trade.cost, INK),
            (
                "Target",
                trade.target,
                COLORS["risk"]
                if sample and sample.above_high(trade.target)
                else "#15836b",
            ),
        ]
    )
    return comparison_bars(points)


def comparison_bars(points: list[tuple[str, Decimal, str]]) -> str:
    ceiling = max(value for _, value, _ in points)
    rows = []
    for label, value, color in sorted(points, key=lambda p: p[1]):
        width = value * 100 / ceiling
        bar_class = 'class="basis"' if color == INK else ""
        text = f'class="ext" style="color:{BLUE}"' if color == BLUE else ""
        rows.append(f"""<tr><td {text}>{label}</td>
<td class="plot" width="49%" style="padding:7px 9px">
<table {TABLE} class="track" style="background:#e7edf3;border-radius:5px;table-layout:fixed">
<tr><td width="{width:.3f}%" {bar_class} bgcolor="{color}" style="height:8px;font-size:0;line-height:0;border-radius:5px"></td>
<td style="font-size:0;line-height:0"></td></tr></table></td>
<td align="right" style="font-weight:bold">${value:.2f}</td></tr>""")
    return (
        heading("Valuation · USD")
        + f'<table {TABLE} style="font-size:12px">{"".join(rows)}</table>'
    )


def sales(item: Opportunity, trade: Trade) -> str:
    window = window90(item)
    if not window or not window.sales:
        return ""
    count = len(window.sales)
    hits = window.at_or_above(trade.target)
    latest = window.latest
    rate = window.hit_rate(trade.target)
    if latest is None or rate is None:
        return ""
    tone = "gain" if hits == count else "risk" if not hits else "sub"
    metrics = [
        ("Comps", str(count), ""),
        ("≥ target", str(hits), ""),
        ("Hit rate", f"{rate:.0%}", tone),
        ("Last sale", latest.strftime("%b %d, %Y"), ""),
    ]
    cells = []
    for label, value, kind in metrics:
        color = f"color:{COLORS[kind]};" if kind in COLORS else ""
        size = "14px" if label == "Last sale" else "18px"
        cells.append(
            f'<td valign="middle" style="padding:10px 1px;text-align:center">'
            f'<b class="{kind}" style="{color}font-size:{size};line-height:22px">{value}</b>'
            f'<div class="sub label" style="font-size:12px;color:{MUTED}">{label}</div></td>'
        )
    return (
        heading("Fanatics · 90-day sales")
        + f'<table {TABLE} class="soft" style="background:#f1f5fa;border-radius:9px"><tr>{"".join(cells)}</tr></table>'
    )


def tracker(item: Opportunity) -> str:
    if not item.market or not item.market.data:
        return ""
    data = item.market.data
    fields = []
    if data.count is not None:
        fields.append(f"{data.count:,} historical sales")
    if data.daily_volume_7d is not None:
        fields.append(f"≈{data.daily_volume_7d * 7:.0f} sales / 7d")
    if data.trend:
        trend = data.trend.lower()
        tone = {"down": "risk", "up": "gain"}.get(trend, "sub")
        fields.append(
            f'<b class="{tone}" style="color:{COLORS.get(tone, MUTED)}">{"↘" if trend == "down" else "↗" if trend == "up" else ""} Trend: {escape(trend)}</b>'
        )
    if data.confidence and data.smart_price is not None:
        fields.append(f"{escape(data.confidence.capitalize())} confidence")
    if not fields:
        return ""
    label = f"Pokémon Price Tracker · {escape(data.grader)} {data.grade:g}"
    rows = []
    for start in range(0, len(fields), 2):
        cells = "".join(
            f'<td width="50%" style="padding:3px 0">{field}</td>'
            for field in fields[start : start + 2]
        )
        rows.append(f"<tr>{cells}</tr>")
    return (
        heading(label)
        + f'<table {TABLE} style="font-size:13px"><tr><td colspan="2" class="sub" style="font-size:11px;color:{MUTED}">eBay + Fanatics</td></tr>{"".join(rows)}</table>'
    )


def signals(item: Opportunity, trade: Trade) -> str:
    styles = {
        "gain": ("#dcf7ea", "↓"),
        "risk": ("#ffe9e9", "!"),
        "caution": ("#fff1d5", "◆"),
    }
    badges = []
    for tone, note in indicators(item, trade):
        fill, glyph = styles[tone]
        badges.append(
            f'<span style="display:inline-block;background:{fill};color:{COLORS[tone]};'
            f"font-size:12px;font-weight:bold;padding:6px 9px;border-radius:6px;"
            f'margin:4px 4px 0 0">{glyph}&nbsp; {escape(note)}</span>'
        )
    return f'<div style="margin-top:10px">{"".join(badges)}</div>' if badges else ""


def comparison_button(url: str | None) -> str:
    if not url:
        return ""
    return (
        f'<a href="{escape(url)}" style="display:block;padding:11px 5px;line-height:21px;'
        "border:1px solid #b3c8eb;border-radius:8px;background:#eaf2fc;color:#23458a;"
        'font-size:14px;font-weight:bold;text-decoration:none;text-align:center">'
        "Compare Buy Now listings ↗</a>"
    )


def listing_buttons(
    ebay: SalesLink, url: str | None, label: str, comparison: str | None
) -> str:
    primary = ""
    if url:
        primary = (
            f'<a class="action" href="{escape(url)}" style="display:block;background:{INK};'
            "color:#ffffff;border-radius:8px;padding:12px 6px;text-align:center;"
            'font-size:15px;font-weight:bold;text-decoration:none;line-height:21px">'
            f"{escape(label)} ↗</a>"
        )
    # Cell padding keeps the gaps consistent in mail clients that ignore margins.
    rows = "".join(
        f'<tr><td style="padding-top:10px">{button}</td></tr>'
        for button in (ebay.html, primary, comparison_button(comparison))
        if button
    )
    return f"<table {TABLE}>{rows}</table>" if rows else ""


def render_card(item: Opportunity, trade: Trade, index: int) -> str:
    notes = signals(item, trade)
    buttons = listing_buttons(
        item.ebay,
        public_listing_url(item.listing.url),
        "View on Fanatics Collect",
        comparison_url(item.listing.title),
    )
    return f"""<tr><td style="padding-top:14px"><table {TABLE}><tr>
<td class="pad panel" bgcolor="#ffffff" style="padding:22px;border:1px solid #dbe3ec;border-radius:14px;color:{INK}">
{card_header(item, index)}{listing_status(item)}{financials(item, trade)}{valuations(item, trade)}
{sales(item, trade)}{tracker(item)}{render_supply(item.competition)[0]}{notes}{buttons}</td></tr></table></td></tr>"""


def render(
    cards: list[tuple[Opportunity, Trade]],
    summary: str,
    search: str,
    stamp: str,
    preview: bool,
) -> str:
    content = "".join(
        render_card(item, trade, index) for index, (item, trade) in enumerate(cards, 1)
    )
    footer = (
        "Targets assume fee-free FanCash resale. Taxes and cash-out costs excluded."
        if cards
        else "No new or repriced listings qualified for an alert."
    )
    return layout(content, summary, f"{search}  ·  {stamp}", preview, footer)


def layout(
    content: str,
    summary: str,
    subtitle: str,
    preview: bool,
    footer: str,
    title: str = "Fanatics Collect Market Monitor",
) -> str:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark"><title>{escape(title)}</title>
<style>{CSS}</style></head><body class="page" style="margin:0;background:#edf1f8">
<table {TABLE} class="page" bgcolor="#edf1f8"><tr><td class="outer" align="center" style="padding:22px 12px">
<table {TABLE} style="max-width:580px;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Arial,sans-serif;text-align:left">
<tr><td class="pad" bgcolor="{INK}" style="padding:23px 24px;border-radius:16px;color:#ffffff;
background-image:radial-gradient(circle at 110% 125%,#256d84 0%,#256d84 20%,#204474 20%,#204474 32%,#19305a 32%,#19305a 45%,#122343 45%)">
<div class="kicker" style="font-size:11px;letter-spacing:1.4px;text-transform:uppercase;font-weight:bold;color:#98efda">{escape(title)}{" · PREVIEW" if preview else ""}</div>
<div class="hero" style="font-size:32px;letter-spacing:-1px;line-height:1.2;font-weight:bold;margin:9px 0 6px">{escape(summary)}</div>
<div class="detail" style="font-size:13px;line-height:1.5;color:#dfebf5">{escape(subtitle)}</div>
</td></tr>{content}<tr><td class="sub" align="center" style="padding:16px 8px;color:{MUTED};font-size:12px;line-height:1.5">
{footer}</td></tr></table></td></tr></table></body></html>"""
