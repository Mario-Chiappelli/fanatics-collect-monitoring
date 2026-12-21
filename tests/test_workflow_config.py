"""Exercise the actual YAML → dispatch environment → registry → runner path."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from pydantic import ValidationError

from automation.runner import run_job

ROOT = Path(__file__).resolve().parents[1]


class WorkflowConfigTests(unittest.TestCase):
    def test_complete_auction_dispatch(self):
        workflows = ROOT / ".github/workflows"
        spec = yaml.safe_load((workflows / "auction-scanner.yml").read_text())
        inputs = spec[True]["workflow_dispatch"]["inputs"]
        defaults = {name: field["default"] for name, field in inputs.items()}
        numbers = [name for name, field in inputs.items() if field["type"] == "number"]
        self.assertEqual(len(numbers), 6)
        config = ROOT / spec["jobs"]["scan"]["with"]["config"]
        runner = yaml.safe_load((workflows / "run-job.yml").read_text())
        for job, step in (("execute", "execute"), ("branch_preview", "preview")):
            steps = runner["jobs"][job]["steps"]
            env = next(s["env"] for s in steps if s.get("id") == step)
            self.assertEqual(env["AUCTION_INPUTS"], "${{ inputs.auction_inputs }}")

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, clear=True):

            def validate(payload):
                os.environ["AUCTION_INPUTS"] = json.dumps(payload)
                run_job(config, Path(tmp), validate_only=True)

            for encode in (int, str, float, lambda n: f"{n}.00"):
                with self.subTest(encoding=encode):
                    validate(defaults | {k: encode(defaults[k]) for k in numbers})
            for name in numbers:
                for invalid in (None, False, "", "1.5", 1.5, "999999.00"):
                    with self.subTest(field=name, value=invalid):
                        with self.assertRaises(ValidationError) as error:
                            validate(defaults | {name: invalid})
                        self.assertEqual(
                            [e["loc"] for e in error.exception.errors()], [(name,)]
                        )
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_buy_now_dispatch_defaults(self):
        workflows = ROOT / ".github/workflows"
        spec = yaml.safe_load((workflows / "fanatics-monitor.yml").read_text())
        inputs = spec[True]["workflow_dispatch"]["inputs"]
        payload = {name: field["default"] for name, field in inputs.items()}
        args = spec["jobs"]["monitor"]["with"]
        for name in ("dry_run", "email_preview", "max_price"):
            self.assertIsNotNone(payload[name])
        self.assertIs(payload["dry_run"], True)
        self.assertIn("inputs.max_price", args["buy_now_max_price"])
        runner = yaml.safe_load((workflows / "run-job.yml").read_text())
        for job, step in (("execute", "execute"), ("branch_preview", "preview")):
            steps = runner["jobs"][job]["steps"]
            env = next(s["env"] for s in steps if s.get("id") == step)
            self.assertEqual(
                env["BUY_NOW_MAX_PRICE"], "${{ inputs.buy_now_max_price }}"
            )
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, clear=True):
            for price in (payload["max_price"], "120.25"):
                os.environ["BUY_NOW_MAX_PRICE"] = price
                run_job(ROOT / args["config"], Path(tmp), validate_only=True)
            os.environ["BUY_NOW_MAX_PRICE"] = "10.001"
            with self.assertRaises(ValueError):
                run_job(ROOT / args["config"], Path(tmp), validate_only=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_quality_job_is_read_only(self):
        text = (ROOT / ".github/workflows/ci.yml").read_text()
        ci = yaml.safe_load(text)
        self.assertEqual(ci["permissions"], {"contents": "read"})
        self.assertNotRegex(text.lower(), r"\bsecrets\s*[.\[:]")
        self.assertEqual(set(ci[True]), {"push", "pull_request", "merge_group"})
        for job in ci["jobs"].values():
            self.assertEqual(
                job.get("permissions", ci["permissions"]), {"contents": "read"}
            )
            for step in job["steps"]:
                if "uses" in step:
                    self.assertRegex(step["uses"], r"@[a-f0-9]{40}$")
        job = ci["jobs"]["test"]
        self.assertEqual(job["name"], "Engineering quality")
        self.assertIn("bash tools/quality.sh", [s.get("run") for s in job["steps"]])
