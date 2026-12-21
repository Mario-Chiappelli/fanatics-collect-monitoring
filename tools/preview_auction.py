"""Render a weekly auction digest from offline fixtures only."""

import sys
from pathlib import Path

if __name__ == "__main__":
    # Use the same local Python 3.12 environment as tools.preview_email.
    import os

    root = Path(__file__).resolve().parents[1]
    if sys.version_info[:2] != (3, 12):
        env = root / ".venv"
        python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if python.is_file() and Path(sys.prefix).resolve() != env.resolve():
            os.execv(python, [str(python), "-m", "tools.preview_auction"])
        raise SystemExit("Set up the Python 3.12 project environment first.")
    sys.path.insert(0, str(root / "src"))

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from automation.clients.crawlora.fanatics.auctions import Auction, WeeklyLot
from automation.clients.crawlora.fanatics.models import Money
from automation.clients.pokemon_price_tracker.identity import parse_title
from automation.competition.model import Reference
from automation.jobs.auction.config import AuctionConfig
from automation.jobs.auction.discovery import Bids
from automation.jobs.auction.economics import competitive_bid, resale_target
from automation.jobs.auction.ranking import Scan
from automation.jobs.auction.report import render
from automation.notifications.models import Notification
from tools.preview_email import NOW, examples
from tools.sample_supply import example_supply


def fixture(case: str = "multiple") -> Notification:
    cfg = AuctionConfig(id="weekly-demo")
    event = Auction(
        id="demo",
        urn="WEEKLY:demo",
        marketplace="WEEKLY",
        status="LIVE",
        name="Weekly Auction · Sample",
        starts_at=NOW - timedelta(days=5),
        ends_at=NOW + timedelta(hours=8),
    )
    if case == "limited":
        scan = Scan(NOW, examined=511, discovered=511, matched_lots=56, details=3)
        scan.partial.add("Crawlora rate limit reached")
        scan.reasons = {"No matching title term": 455, "Unverified details": 2}
        scan.unchecked = [
            WeeklyLot(
                id=str(UUID(int=i)),
                title=f"{name} PSA 10 GEM MINT",
                image_primary=f"https://cdn-vault.fanaticscollect.com/preview/{number}.png"
                if (
                    Path(".local-data/email-previews/auction-art") / f"{number}.png"
                ).is_file()
                else None,
                url=f"https://www.fanaticscollect.com/weekly/{UUID(int=i)}",
                current_price=Money(amount=Decimal(str(price)), currency="USD"),
            )
            for i, (name, number, price) in enumerate(
                [
                    (
                        "2025 Pokemon Scarlet & Violet Destined Rivals IR Rapidash #189",
                        189,
                        15,
                    ),
                    (
                        "2022 Pokemon Sword & Shield Astral Radiance Alt Art Origin Forme Palkia V #167",
                        167,
                        20,
                    ),
                    (
                        "2024 Pokemon Scarlet & Violet Shrouded Fable Illustration Rare Dusknoir #70",
                        70,
                        21,
                    ),
                ],
                1,
            )
        ]

        scan.events = [event]
        return render(scan, cfg, True)
    sample = examples()["positive"][0]
    cases = {
        "multiple": (1, 2, 3),
        "competition": (1, 2, 3),
        "full": range(1, 45),
        "success": (1,),
        "photo": (1,),
        "ladder": (1,),
        "palkia": (1,),
        "missing": (2,),
        "zero": (),
        "rejected": (4,),
    }
    scan = Scan(
        NOW,
        [event],
        examined=len(cases[case]),
        discovered=len(cases[case]),
        matched_lots=len(cases[case]),
        details=len(cases[case]),
    )
    for i in cases[case]:
        name = {
            1: "Shedinja #144",
            2: "Helioptile #143",
            3: "Weavile #228",
            4: "Shedinja #144",
        }[1 + (i - 1) % 3 if case == "full" else i]
        title = f"2025 Pokemon Mega Evolution IR {name} PSA 10"
        image_url = None
        if case == "photo":
            title = (
                "2025 Pokemon Scarlet & Violet Destined Rivals IR Rapidash #189 PSA 10"
            )
            if Path(".local-data/email-previews/auction-art/189.png").is_file():
                image_url = "https://cdn-vault.fanaticscollect.com/preview/189.png"
        if case == "ladder":
            title = "2025 Pokemon Scarlet & Violet Journey Together IR Lillie's Ribombee #164 PSA 10"
        if case == "palkia":
            title = "2022 Pokemon Sword & Shield Astral Radiance Alt Art Origin Forme Palkia V #167 PSA 10"
        key = str(UUID(int=i))
        hammer = Decimal(40 if i == 4 else 20 + i)
        if case == "full":
            hammer = Decimal(1500 + i * 25) / 100
        listing = sample.listing.model_copy(
            update={
                "id": key,
                "title": title,
                "url": f"https://www.fanaticscollect.com/weekly/{key}",
                "great_price": False,
                "price": hammer + 1,
            }
        )
        market = None
        if i != 2 and case != "competition":
            assert sample.market and sample.market.data
            data = sample.market.data.model_copy(
                update={"card": parse_title(title), "tcgplayer_id": str(i)}
            )
            market = sample.market.model_copy(update={"data": data})
        item = replace(
            sample,
            listing=listing,
            image_url=image_url,
            previous_notified_price=None,
            analysis=sample.analysis if i != 2 else None,
            market=market,
        )
        bids = Bids(hammer, Decimal(5), hammer + 1, hammer + 1, NOW)
        if case in {"ladder", "palkia"}:
            assert sample.analysis
            item = replace(
                item,
                listing=listing.model_copy(update={"price": Decimal(27)}),
                market=None,
                analysis=replace(
                    sample.analysis,
                    ladder=Decimal(240) if case == "palkia" else Decimal("91.35"),
                    median_price=Decimal(264 if case == "palkia" else 66),
                    sales=5 if case == "palkia" else 6,
                ),
            )
            bids = Bids(Decimal(27), Decimal(5), None, Decimal(27), NOW)
        scan.evaluate(
            event,
            ("ALT ART" if case == "palkia" else "IR",),
            item,
            bids,
            cfg,
            status_confirmed=case not in {"ladder", "palkia"},
        )
    scan.finalize(NOW, cfg)
    if case == "competition":
        for group in (scan.ranked, scan.uncertain):
            for i, row in enumerate(group):
                target = resale_target(row.bids.basis, cfg)
                ref = (
                    Reference("Card Ladder", row.prices["ladder"])
                    if row.estimate
                    else None
                )
                prices = [38, 44, 49, 59, 79, 95] if i == 0 else []
                supply = example_supply(
                    row.item, target, NOW, prices, ref, partial=not row.estimate
                )
                group[i] = replace(
                    row,
                    item=replace(row.item, competition=supply),
                    adjusted_bid=competitive_bid(supply, cfg, row.bids.minimum),
                )
    return render(scan, cfg, True)


if __name__ == "__main__":
    directory = Path(".local-data/email-previews")
    directory.mkdir(parents=True, exist_ok=True)
    for name in (
        "multiple",
        "competition",
        "full",
        "success",
        "missing",
        "rejected",
        "zero",
        "limited",
        "photo",
        "ladder",
        "palkia",
    ):
        output = directory / (
            "auction.html" if name == "multiple" else f"auction-{name}.html"
        )
        report = fixture(name)
        assert report.html
        html = report.html
        if name in {"limited", "photo"}:
            html = html.replace(
                "https://cdn-vault.fanaticscollect.com/preview/", "auction-art/"
            )
        if name == "ladder" and (directory / "auction-art/164.png").is_file():
            html = html.replace(
                "https://images.pokemontcg.io/sv9/164.png", "auction-art/164.png"
            )
        if name == "palkia" and (directory / "auction-art/167.png").is_file():
            html = html.replace(
                "https://images.pokemontcg.io/swsh10/167.png", "auction-art/167.png"
            )
        output.write_text(html, encoding="utf-8")
        output.with_suffix(".txt").write_text(report.body, encoding="utf-8")
        print(output.resolve().as_uri())
