import re
import unittest
from dataclasses import replace
from decimal import Decimal
from html import escape, unescape
from urllib.parse import parse_qs, urlsplit

from automation.jobs.fanatics.config import NotificationConfig
from automation.jobs.fanatics.formatter import format_opportunities
from automation.market import CardIdentity
from automation.notifications.ebay import SalesLink, ebay_sales_url
from tools.preview_auction import fixture
from tools.preview_email import NOW, examples


class EbayTests(unittest.TestCase):
    def query(self, url):
        parts = urlsplit(url)
        self.assertEqual(
            (parts.scheme, parts.netloc, parts.path, parts.fragment),
            ("https", "www.ebay.com", "/sch/i.html", ""),
        )
        params = parse_qs(parts.query)
        self.assertEqual(set(params), {"_nkw", "LH_Sold", "LH_Complete"})
        self.assertEqual(params["LH_Sold"], ["1"])
        self.assertEqual(params["LH_Complete"], ["1"])
        self.assertEqual(len(params["_nkw"]), 1)
        return params["_nkw"][0]

    def test_matched_identity_and_collector_precision(self):
        market = examples()["positive"][0].market.data
        card = CardIdentity(
            name="Drakloak",
            number="248",
            set_name="Ascended Heroes",
            variant="illustration rare",
            language="English",
        )
        data = market.model_copy(update={"card": card})
        link = ebay_sales_url("Seller wording #248/217 PSA 10 GEM MINT", market=data)
        self.assertEqual(
            link,
            "https://www.ebay.com/sch/i.html?_nkw=Drakloak+248%2F217+Ascended+Heroes+PSA+10&LH_Sold=1&LH_Complete=1",
        )
        card = card.model_copy(
            update={
                "name": "Mew",
                "variant": "Reverse Holo",
                "language": "Japanese",
                "number": "7/100",
            }
        )
        data = market.model_copy(update={"card": card})
        for title, expected in (
            ("Mew #007/100", "007/100"),
            ("Mew #007", "007/100"),
            ("Mew #007/101", "7/100"),
            ("Mew #88", "7/100"),
        ):
            with self.subTest(title=title):
                self.assertEqual(
                    self.query(ebay_sales_url(title, "BGS", Decimal("9.5"), data)),
                    f"Mew {expected} Ascended Heroes Reverse Holo Japanese BGS 9.5",
                )

    def test_title_fallback(self):
        cases = {
            "1999 Pokémon Base Set 1st Edition Charizard #004/102 BGS 9.5 GEM MINT": "Base Set 1st Edition Charizard 004/102 BGS 9.5",
            "2025 Pokémon Japanese Promo ピカチュウ #SVP001 CGC 10": "Japanese Promo ピカチュウ SVP001 CGC 10",
            "PSA 10 Rotom ex - 126/094 [ME02: Phantasmal Flames] - [Pokemon]": "Rotom ex 126/094 Phantasmal Flames PSA 10",
            "Lillie's Ribombee & Nidoran♀ #007 PSA 10.0 GEM MT": "Lillie's Ribombee & Nidoran♀ 007 PSA 10",
            "Mr. Mime Reverse Holo #007 SGC 9": "Mr. Mime Reverse Holo 007 SGC 9",
            "Mewtwo Promo": "Mewtwo Promo",
        }
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(self.query(ebay_sales_url(title)), expected)
        for variant in (
            "Illustration Rare",
            "Special Illustration Rare",
            "Alt Art",
            "Full Art",
            "First Edition",
            "Reverse Holo",
        ):
            self.assertIn(
                variant, self.query(ebay_sales_url(f"Pikachu {variant} #001 PSA 10"))
            )

    def test_unusable_and_untrusted_inputs(self):
        for title in (
            "",
            "2025 Pokemon PSA 10 GEM MINT",
            "Unidentified card",
            "Full Art #012",
            "<script>alert(1)</script>",
            "https://evil.test",
        ):
            self.assertIsNone(ebay_sales_url(title))
        with self.assertRaises(ValueError):
            SalesLink("javascript:alert(1)")
        link = ebay_sales_url('Mew & Pikachu " #005 &LH_Sold=0 PSA 10')
        self.assertIn("Mew & Pikachu", self.query(link))
        self.assertIn("%26", link)
        self.assertIn(f'href="{escape(link)}"', SalesLink(link).html)
        self.assertNotIn("href=", SalesLink(None).html)

    def check_report(self, mail, names):
        links = [
            unescape(u)
            for u in re.findall(r'href="(https://www.ebay.com/[^"]+)"', mail.html)
        ]
        self.assertEqual(len(links), len(names))
        self.assertEqual(mail.html.count("View Recent eBay Sales"), len(names))
        self.assertEqual(re.findall(r"View Recent eBay Sales: (\S+)", mail.body), links)
        for name, link in zip(names, links, strict=True):
            self.assertIn(name, self.query(link).lower())
        self.assertNotIn("https://www.ebay.com", re.sub("<[^>]+>", "", mail.html))

    def test_buy_now_and_preview(self):
        items = examples()["multiple"]
        for preview in (False, True):
            mail = format_opportunities(
                "test", items, NotificationConfig(), NOW, preview=preview
            )
            self.check_report(mail, ["dawn", "diancie", "popplio"])
            for item in items:
                self.assertIn(item.listing.url, mail.body)
                self.assertIn(f'href="{item.listing.url}"', mail.html)
        item = replace(
            items[0],
            listing=items[0].listing.model_copy(update={"title": "Unknown card"}),
        )
        mail = format_opportunities("test", [item], NotificationConfig(), NOW)
        self.check_report(mail, [])
        self.assertIn(item.listing.url, mail.html)

    def test_detailed_and_compact_auctions(self):
        for case, names in (
            ("multiple", ["shedinja", "weavile", "helioptile"]),
            ("limited", ["rapidash", "palkia", "dusknoir"]),
            ("zero", []),
        ):
            mail = fixture(case)
            self.check_report(mail, names)
            lots = re.findall(
                r'href="(https://www.fanaticscollect.com/weekly/[^"]+)"', mail.html
            )
            self.assertEqual(len(lots), len(names))
            for lot in lots:
                self.assertIn(lot, mail.body)
