"""Exercise the GitHub Actions mail step across the text-to-HTML rollout."""

import json
import os
import tempfile
import unittest
from dataclasses import asdict, dataclass
from pathlib import Path
from unittest.mock import patch

import yaml

from automation.jobs.fanatics.config import NotificationConfig
from automation.jobs.fanatics.formatter import format_opportunities
from automation.notifications.models import Notification
from tools.preview_email import NOW, examples


@dataclass(frozen=True)
class TextOnlyNotification:
    subject: str
    body: str


class PreviewDeliveryTests(unittest.TestCase):
    @patch("smtplib.SMTP_SSL")
    def test_workflow_preserves_html_with_both_mailer_versions(self, smtp):
        path = Path(__file__).resolve().parents[1] / ".github/workflows/run-job.yml"
        workflow = yaml.safe_load(path.read_text())
        step = workflow["jobs"]["email_preview"]["steps"][-1]["run"]
        script = step.split("<<'PYTHON'\n")[1].split("\nPYTHON")[0]
        report = format_opportunities(
            "test", examples()["multiple"], NotificationConfig(), NOW, preview=True
        )
        connection = smtp.return_value.__enter__.return_value
        connection.send_message.return_value = {}
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                RUNNER_TEMP=tmp,
                EMAIL_ADDRESS="test@example.org",
                EMAIL_APP_PASSWORD="dummy",
                EMAIL_RECIPIENT="recipient@example.org",
                GITHUB_REF_NAME="feature/email-enhancements",
                clear=True,
            ),
        ):
            for model, legacy in (
                (TextOnlyNotification, False),
                (Notification, False),
                (Notification, True),
            ):
                with (
                    self.subTest(model=model, legacy=legacy),
                    patch("automation.notifications.models.Notification", model),
                ):
                    connection.reset_mock()
                    payload = report.body if legacy else json.dumps(asdict(report))
                    Path(tmp, "report.txt").write_text(payload, encoding="utf-8")
                    exec(script, {})  # noqa: S102 - exercise the checked-in workflow with mocked SMTP
                    connection.send_message.assert_called_once()
                    message = connection.send_message.call_args.args[0]
                    self.assertTrue(message["Subject"].startswith("[PREVIEW]"))
                    if legacy:
                        self.assertEqual(message.get_content_type(), "text/plain")
                    else:
                        self.assertEqual(
                            message.get_content_type(), "multipart/alternative"
                        )
                        plain, html = message.iter_parts()
                        self.assertEqual(plain.get_content().strip(), report.body)
                        self.assertEqual(html.get_content_type(), "text/html")
                        self.assertEqual(html.get_content().strip(), report.html)
