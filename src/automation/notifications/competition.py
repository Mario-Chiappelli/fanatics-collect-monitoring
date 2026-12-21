"""One compact supply panel for both multipart reports."""

from decimal import Decimal
from html import escape
from zoneinfo import ZoneInfo

from automation.competition.model import Competition
from automation.jobs.fanatics.filters import public_listing_url


def render_supply(
    result: Competition | None, bid: Decimal | None = None
) -> tuple[str, str]:
    if not result:
        return "", ""
    title = "Buy Now competition · "
    title += (
        result.position.replace("_", " ").title()
        if result.status == "complete"
        else {
            "budget": "Skipped · budget",
            "expired": "Expired",
            "unavailable": "Unavailable",
            "partial": "Partial",
        }[result.status]
    )
    lines = [result.explanation]
    if result.total is not None:
        lines.append(
            f"{result.total} active · {result.below} below · {result.equal} tied · Rank #{result.rank}"
        )
        if result.lowest and result.advantage_pct is not None:
            lines.append(
                f"Lowest ${result.lowest:.2f} · Price advantage {result.advantage_pct:+.1f}%"
            )
        if result.reference and result.total:
            lines.append(
                f"{result.realistic} within range · {result.overpriced} overpriced vs {result.reference.source} ${result.reference.value:.2f}"
            )
    elif result.status == "partial" and result.listings:
        lines.append(f"{len(result.listings)} verified so far · Rank unknown")
    if bid is not None:
        lines.append(f"Competition-adjusted max hammer ${bid:.2f} · theoretical")
    stamp = ""
    if result.observation:
        observed = result.observation.observed.astimezone(ZoneInfo("America/New_York"))
        stamp = f"{observed:%b %d %Y, %H:%M %Z} · {'Cached' if result.cached else 'Fresh search'}"
    # Sort the target with the displayed asks. Rank always uses the full sample.
    markers: list[tuple[Decimal, str, str | None]] = [(result.target, "Target", None)]
    for ask in result.listings[: result.display_limit]:
        markers.append(
            (ask.price, "Ask", public_listing_url(ask.url) if ask.url else None)
        )
    markers.sort(key=lambda x: x[0])
    chips = []
    prices = []
    for value, label, url in markers:
        target = label == "Target"
        text = f"{'Target ' if target else ''}${value:.2f}"
        prices.append(text)
        color = "#23458a" if target else "#e1ebfa"
        ink = "#ffffff" if target else "#183862"
        link = (
            f'<a style="color:{ink}" href="{escape(url)}">{text}</a>' if url else text
        )
        chips.append(
            f'<span style="display:inline-block;margin:3px 4px 0 0;padding:4px 7px;border-radius:6px;background:{color};color:{ink};font-weight:bold">{link}</span>'
        )
    extra = len(result.listings) - result.display_limit
    if extra > 0:
        prices.append(f"+{extra} more")
        chips.append(prices[-1])
    tone = {"STRONG": "gain", "CROWDED": "risk"}.get(
        result.position, "sub" if result.status == "complete" else "caution"
    )
    color = {
        "gain": "#087252",
        "risk": "#b93139",
        "sub": "#355acb",
        "caution": "#935600",
    }[tone]
    html = f"""<div class="soft" style="margin-top:12px;padding:12px;background:#eff4f9;border-radius:9px;font-size:13px;line-height:1.5">
<b class="{tone}" style="color:{color}">{escape(title)}</b><br>
{"<br>".join(escape(line) for line in lines)}
<div style="margin:4px 0">{"".join(chips)}</div>
<span class="sub" style="font-size:11px;color:#526580">{escape(stamp)}</span></div>"""
    return html, "\n".join(filter(None, [title, *lines, " · ".join(prices), stamp]))
