"""Generate private, offline examples with python -m tools.preview_email."""

import os
import sys
import webbrowser
from argparse import ArgumentParser
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

# Use the current checkout even without an editable installation.
if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    if sys.version_info[:2] != (3, 12):
        env = root / ".venv"
        python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if python.is_file() and Path(sys.prefix).resolve() != env.resolve():
            os.execv(python, [str(python), "-m", "tools.preview_email", *sys.argv[1:]])
        raise SystemExit(
            "Email previews require Python 3.12. Follow the README Quick start "
            "to create .venv with Python 3.12 and install the dependencies."
        )
    sys.path.insert(0, str(root / "src"))

from datetime import UTC, datetime, timedelta

from automation.clients.crawlora.fanatics.models import ListingDetail
from automation.competition.model import Reference
from automation.jobs.fanatics.analysis import analyze, trade_summary
from automation.jobs.fanatics.config import NotificationConfig
from automation.jobs.fanatics.formatter import Opportunity, format_opportunities
from automation.jobs.fanatics.state import PublicListing
from automation.market import CardIdentity, MarketData, MarketResult
from tools.sample_supply import example_supply

NOW = datetime(2026, 12, 17, 14, 30, tzinfo=UTC)
PROVIDER = "Pokémon Price Tracker"


def example(
    key: str, title: str, price: str, guide: str, sales: list[tuple[int, str]]
) -> Opportunity:
    listing = PublicListing(
        id=key,
        title=title,
        price=Decimal(price),
        year=int(title[:4]),
        grade=Decimal(10),
        great_price=True,
        url=f"https://www.fanaticscollect.com/buy-now/preview-{key}",
    )
    detail = ListingDetail.model_validate(
        {
            "id": key,
            "card_ladder": {"estimated_value": {"currency": "USD", "amount": guide}},
            "vault_item": {
                "similar_item_transactions": [
                    {
                        "sold_date": NOW - timedelta(days=days),
                        "sold_for": {"currency": "USD", "amount": amount},
                    }
                    for days, amount in sales
                ]
            },
        }
    )
    return Opportunity(
        listing, analysis=analyze(detail, listing.price, NOW, 90), grader="PSA"
    )


def examples() -> dict[str, list[Opportunity]]:
    dawn = example(
        "dawn",
        "2025 Pokemon Mega Evolution Phantasmal Flames Full Art Dawn #118 PSA 10 GEM MINT",
        "50",
        "43.66",
        [
            (24, "31.20"),
            (33, "38"),
            (39, "40"),
            (44, "38.40"),
            (57, "43.20"),
            (62, "37"),
            (78, "41"),
        ],
    )
    strong = example(
        "diancie",
        "2025 Pokemon Mega Evolution Phantasmal Flames Double Rare Mega Diancie Ex #41 PSA 10",
        "32",
        "44",
        [(2, "44"), (4, "42"), (14, "38"), (26, "41"), (35, "46")],
    )
    snapshot = MarketData(
        card=CardIdentity(
            name="mega diancie ex",
            set_name="phantasmal flames",
            number="41",
            language="english",
            variant="double rare",
        ),
        provider=PROVIDER,
        tcgplayer_id="660379",
        retrieved_at=NOW,
        grader="PSA",
        grade=Decimal(10),
        smart_price=Decimal("42.50"),
        median_7d=Decimal(41),
        count=83,
        trend="up",
        confidence="high",
        daily_volume_7d=Decimal("1.3"),
    )
    strong = replace(
        strong,
        previous_notified_price=Decimal(36),
        market=MarketResult(provider=PROVIDER, data=snapshot),
    )
    weak = replace(
        dawn,
        market=MarketResult(
            provider=PROVIDER,
            stale=True,
            data=snapshot.model_copy(
                update={
                    "card": snapshot.card.model_copy(
                        update={"name": "dawn", "number": "118", "variant": "full art"}
                    ),
                    "tcgplayer_id": "662149",
                    "trend": "down",
                    "smart_price": Decimal(36),
                    "median_7d": Decimal(34),
                    "confidence": "low",
                }
            ),
        ),
    )
    missing = replace(
        dawn,
        analysis=None,
        listing=dawn.listing.model_copy(
            update={
                "title": "2026 Pokemon Mega Promo First Partner Illustration S1 Full Art Popplio #45 PSA 10",
                "year": 2026,
                "great_price": False,
                "url": "https://www.fanaticscollect.com/buy-now/preview-popplio",
                "id": "popplio",
                "price": Decimal("29.99"),
            }
        ),
    )
    supply = []
    for item, prices in [
        (dawn, [48, 54, 59, 60, 65, 79, 94]),
        (strong, [45, 48, 62]),
        (missing, [36]),
    ]:
        target = trade_summary(item.listing.price, Decimal(0), Decimal("0.20")).target
        data = item.analysis
        ref = (
            Reference("Fanatics 90d median", data.median_price)
            if data and data.median_price and data.sales >= 3
            else None
        )
        supply.append(
            replace(
                item,
                competition=example_supply(
                    item,
                    target,
                    NOW,
                    prices,
                    ref,
                    cached=item is strong,
                    partial=item is missing,
                ),
            )
        )
    return {
        "competition": supply,
        "single": [dawn],
        "multiple": [dawn, strong, missing],
        "positive": [strong],
        "negative": [weak],
        "missing-market": [missing],
        "unavailable-external": [
            replace(strong, market=MarketResult(provider=PROVIDER))
        ],
        "zero": [],
    }


def main() -> None:
    parser = ArgumentParser(description="Render offline email previews from fixtures.")
    parser.add_argument(
        "--open", action="store_true", help="Open the gallery in your browser"
    )
    args = parser.parse_args()
    links = []
    output = Path(".local-data/email-previews")
    output.mkdir(parents=True, exist_ok=True)
    for name, items in examples().items():
        mail = format_opportunities(
            "fanatics-pokemon-deals", items, NotificationConfig(), NOW, preview=True
        )
        assert mail.html
        (output / f"{name}.html").write_text(mail.html, encoding="utf-8")
        (output / f"{name}.txt").write_text(mail.body, encoding="utf-8")
        links.append(
            f'<li><a target="digest" href="{name}.html">{name.replace("-", " ").title()}</a>'
            f' · <a href="{name}.txt">Plain text</a></li>'
        )
    index = output / "index.html"
    index.write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>Email previews</title>"
        """<style>
        body{font:15px/1.5 system-ui,sans-serif;color:#122343;background:#edf1f8;
        max-width:980px;margin:0 auto;display:grid;grid-template-columns:280px 1fr}
        nav{padding:22px 16px}h1{font-size:23px;margin:0}p{font-size:13px;color:#51667b}
        ul{padding:0;list-style:none}li{background:white;border-radius:10px;margin:6px 0;
        display:flex;align-items:center;padding:8px 10px;gap:8px}
        a{color:#355acb;font-size:12px;white-space:nowrap}
        li a:first-child{flex:1;font-size:14px;font-weight:bold;color:#122343;
        white-space:normal;text-decoration:none}li:hover{background:#ddf6eb}
        iframe{border:0;width:100%;height:100vh}
        @media(max-width:720px){body{display:block}nav{padding:12px}ul{display:flex;
        overflow:auto;gap:6px;margin:0}li a:first-child{white-space:nowrap}
        p{margin:4px 0}iframe{height:85vh}}
        </style><nav><h1>Email previews</h1>
        <p>Offline samples with illustrative prices and placeholder links.</p>"""
        f"<ul>{''.join(links)}</ul></nav>"
        '<iframe title="Email design" name="digest" src="single.html"></iframe></html>',
        encoding="utf-8",
    )
    url = index.resolve().as_uri()
    print(f"Generated {len(links)} offline previews. Open {url}")
    if args.open:
        webbrowser.open(url)


if __name__ == "__main__":
    main()
