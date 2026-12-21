import json
import re
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from html import escape
from pathlib import Path
from unittest.mock import patch

from automation.__main__ import main
from automation.jobs.fanatics.config import NotificationConfig
from automation.jobs.fanatics.formatter import format_opportunities
from automation.jobs.fanatics.report import comparison_url
from automation.notifications.email import EmailNotifier
from tools.preview_email import NOW, examples


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.cases = examples()
        self.dawn = self.cases["single"][0]

    def mail(self, name="single", **options):
        return format_opportunities(
            "fanatics-pokemon-deals",
            self.cases[name],
            NotificationConfig(**options),
            NOW,
        )

    def test_comparison_search_in_both_email_formats(self):
        link = comparison_url(self.dawn.listing.title)
        self.assertIsNotNone(link)
        self.assertIn(f'href="{escape(link)}"', self.mail().html)
        self.assertIn(f"Compare Buy Now listings: {link}", self.mail().body)
        self.assertIsNone(comparison_url("Unidentified card"))
        expected = (
            "https://www.fanaticscollect.com/marketplace?type=FIXED"
            "&q=Ascended+Heroes+Psyduck+%23226+PSA+10&sortBy=prod_item_state_v1_price_asc"
        )
        for title in (
            "2026 Pokemon Ascended Heroes #226/217 Psyduck Illustration Rare PSA 10",
            "2026 Pokemon Ascended Heroes IR Psyduck #226 PSA 10 GEM MINT",
        ):
            self.assertEqual(comparison_url(title), expected)

    def test_name_first_search_keeps_printed_numbers(self):
        for title, query in (
            (
                "Charizard VMAX Pokemon Darkness Ablaze Full Art #020 PSA 10",
                "Charizard+VMAX+%23020",
            ),
            (
                "Charizard GX Pokemon Hidden Fates Promo #SM211 PSA 10",
                "Charizard+GX+%23SM211",
            ),
            (
                "Popplio Pokemon First Partner Illustration Collection Series 1 #045 PSA 10",
                "Popplio+%23045",
            ),
        ):
            with self.subTest(title=title):
                self.assertEqual(
                    comparison_url(title),
                    f"https://www.fanaticscollect.com/marketplace?type=FIXED&q={query}+PSA+10&sortBy=prod_item_state_v1_price_asc",
                )

    def test_comparison_links_for_mixed_seller_titles(self):
        titles = [
            "2025 Pokemon Mega Evolution Garganacl Illustration Rare PSA 10 #147",
            "PSA 10 Rotom ex - 126/094 [ME02: Phantasmal Flames] - [Pokemon]",
            "2019 Pokemon Old Maid Meowth PSA 10",
        ]
        self.cases["six"] = [self.dawn] * 3 + [
            replace(
                self.dawn, listing=self.dawn.listing.model_copy(update={"title": title})
            )
            for title in titles
        ]
        report = self.mail("six")
        self.assertEqual(report.html.count("Compare Buy Now listings"), 6)
        self.assertEqual(report.body.count("Compare Buy Now listings"), 6)
        for query in (
            "Garganacl+Illustration+Rare+%23147",
            "Rotom+ex+%23126+Phantasmal+Flames",
            "Old+Maid+Meowth",
        ):
            self.assertIn(
                f"{query}+PSA+10&sortBy=prod_item_state_v1_price_asc", report.body
            )

    def test_dawn_and_common_scale(self):
        report = self.mail()
        html = report.html
        for value in (
            "Dawn #118",
            "PSA 10 · Phantasmal Flames · 2025",
            "Great Deal",
            "1 new opportunity",
            "9:30 AM EST",
            "+$10.00",
            "20% markup",
            "14.5% above Card Ladder",
            "Target above 90-day high",
            "Nov 23, 2026",
            ">7</b>",
            ">0%</b>",
            "Hypothetical",
        ):
            self.assertIn(value, html)
        bars = re.findall(
            r'width="(\d+\.\d+)%"[^>]*bgcolor=.*?\$(\d+\.\d+)</td>', html, re.DOTALL
        )
        self.assertEqual(
            [p for _, p in bars], ["31.20", "38.40", "43.20", "43.66", "50.00", "60.00"]
        )
        for width, price in bars:
            self.assertAlmostEqual(float(width), float(price) / 60 * 100, places=3)
        self.assertNotIn("List $", html)
        self.assertNotIn("Vault metadata", report.body)
        self.assertIn("90-day hit rate: 0%", report.body)
        self.assertIn(self.dawn.listing.url, report.body)
        self.assertNotIn("<table", report.body)

    def test_multiple_and_missing(self):
        html = self.mail("multiple").html
        self.assertIn("2 new · 1 repriced", html)
        self.assertEqual(html.count("View on Fanatics Collect"), 3)
        for item in self.cases["multiple"]:
            self.assertIn(f'href="{item.listing.url}"', html)
            self.assertNotIn(f">{item.listing.url}", html)
        for label in (
            "Great Deal",
            "Hit rate",
            "90-day sales",
            "Valuation · USD",
            "Tracker",
        ):
            self.assertNotIn(label, self.mail("missing-market").html)
        self.assertNotIn("Tracker", self.mail("unavailable-external").html)
        self.assertNotIn("View on Fanatics", self.mail("zero").html)
        self.assertIn("No new or repriced listings", self.mail("zero").html)

    def test_listing_status_uses_alert_prices_before_fees(self):
        mail = self.mail("multiple", acquisition_fee_rate=Decimal("0.05"))
        for part in (mail.html, mail.body):
            self.assertEqual(part.count("New listing"), 2)
            self.assertEqual(part.count("Price reduction"), 1)
            self.assertEqual(part.count("Previous alert"), 1)
            self.assertIn("Now $32.00", part)
            self.assertIn("$33.60", part)
            self.assertLess(part.index("Price reduction"), part.index("$33.60"))
        self.assertEqual(mail.html.count("New listing</b></div>"), 2)
        self.assertEqual(mail.body.splitlines().count("New listing"), 2)
        self.assertIn("Previous alert: $36.00 → Now $32.00", mail.html)
        self.assertIn(
            "Price reduction · Now $32.00\nPrevious alert price: $36.00", mail.body
        )
        for part in (self.mail().html, self.mail().body):
            self.assertIn("New listing", part)
            self.assertNotIn("Previous alert", part)

    def test_market_and_fees(self):
        positive = self.mail("positive").html
        for label in (
            "80%",
            "27.3% below Card Ladder",
            "High confidence",
            "83 historical sales",
            "$42.50",
            "Tracker 7d median",
            "Previous alert: $36.00",
        ):
            self.assertIn(label, positive)
        self.assertNotIn("Stale tracker", positive)
        self.assertIn("Stale tracker data", self.mail("negative").html)
        fee = self.mail(acquisition_fee_rate=Decimal("0.0501")).html
        for value in ("List $50.00", "$52.51", "$63.02", "+$10.51"):
            self.assertIn(value, fee)

    def test_no_comps_returned(self):
        analysis = replace(
            self.dawn.analysis,
            windows=tuple(replace(w, sales=()) for w in self.dawn.analysis.windows),
            sales=0,
            median_price=None,
            latest=None,
            vault_value=self.dawn.analysis.ladder,
        )
        self.cases["none"] = [replace(self.dawn, analysis=analysis)]
        mail = self.mail("none")
        for label in ("Hit rate", "Target above", "Vault value", "Last sale"):
            self.assertNotIn(label, mail.html)
        self.assertIn("no comparable USD sales returned", mail.body)
        self.assertNotIn("Comparable USD sales (90 days): 0", mail.body)

    def test_escaping_and_urls(self):
        listing = self.dawn.listing.model_copy(
            update={
                "title": '<img src=x onerror="unsafe"> & friends',
                "url": "https://www.fanaticscollect.com.evil.test/buy-now/one",
            }
        )
        item = replace(self.dawn, listing=listing, grader="A&B")
        for url in (
            "javascript:bad",
            "https://fanaticscollect.com@evil.test/x",
            "https://evil.test/img.jpg",
            "https://[invalid",
        ):
            self.cases["bad"] = [replace(item, image_url=url)]
            html = self.mail("bad").html
            self.assertNotIn("<img", html)
            self.assertNotIn("href=", html)
            self.assertIn(
                "&lt;img src=x onerror=&quot;unsafe&quot;&gt; &amp; friends", html
            )
            self.assertIn("A&amp;B", html)
        self.cases["image"] = [
            replace(
                self.dawn,
                image_url="https://images.fanaticscollect.com/a.jpg?token=secret",
            )
        ]
        self.assertIn('alt="Dawn #118"', self.mail("image").html)
        self.assertNotIn("secret", self.mail("image").html)

    @patch("automation.notifications.email.smtplib.SMTP_SSL")
    def test_multipart(self, smtp):
        conn = smtp.return_value.__enter__.return_value
        conn.send_message.return_value = {}
        mail = self.mail()
        EmailNotifier("a@example.com", "password", "b@example.com").send(mail)
        message = conn.send_message.call_args.args[0]
        self.assertEqual(message.get_content_type(), "multipart/alternative")
        text, html = message.iter_parts()
        self.assertEqual(text.get_content_type(), "text/plain")
        self.assertEqual(html.get_content_type(), "text/html")
        self.assertEqual(text.get_content().strip(), mail.body)
        self.assertEqual(html.get_content().strip(), mail.html)

    @patch("automation.__main__.logging.basicConfig")
    @patch("automation.__main__.run_job")
    def test_cli_preview_formats_and_dst(self, run, _logging):
        report = format_opportunities(
            "test",
            [self.dawn],
            NotificationConfig(),
            datetime(2026, 7, 1, 13, tzinfo=UTC),
            preview=True,
        )
        self.assertIn("9:00 AM EDT", report.html)
        self.assertIn("PREVIEW", report.html)
        run.side_effect = lambda *a, **kw: kw["preview_notification"](report)
        with tempfile.TemporaryDirectory() as tmp:
            for suffix in ("html", "txt", "json"):
                path = Path(tmp) / f"report.{suffix}"
                with patch(
                    "sys.argv",
                    [
                        "automation",
                        "--config",
                        "fixture",
                        "--dry-run",
                        "--preview-report",
                        str(path),
                    ],
                ):
                    self.assertEqual(main(), 0)
                value = path.read_text()
                if suffix == "json":
                    self.assertEqual(json.loads(value)["html"], report.html)
                else:
                    self.assertEqual(
                        value, report.html if suffix == "html" else report.body
                    )
