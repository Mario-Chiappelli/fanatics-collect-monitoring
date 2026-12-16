import argparse
import logging
from pathlib import Path

from dotenv import load_dotenv
from pydantic import ValidationError

from automation.core.exceptions import AutomationError
from automation.runner import run_job


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a configured automation job once.")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Live preview; uses API credits")
    mode.add_argument("--validate", action="store_true", help="Offline configuration check")
    args = parser.parse_args()
    load_dotenv(override=False)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
    # httpx emits full request URLs at INFO. Don't dump them in public logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logger = logging.getLogger("automation")
    try:
        run_job(args.config, args.data_dir, dry_run=args.dry_run, validate_only=args.validate)
    except ValidationError as error:
        # Show the failing field and error type, never the raw payload/input values.
        for detail in error.errors(include_input=False, include_url=False):
            path = ".".join(str(part) for part in detail["loc"]) or "(root)"
            logger.error("Validation failed: %s (%s)", path, detail["type"])
        return 1
    except KeyError as error:
        logger.error("Missing setting or required key: %s", error.args[0])
        return 1
    except AutomationError as error:
        logger.error("%s", error)
        return 1
    except Exception as error:
        # Intentionally omit exception text from public Actions logs.
        logger.error("Job failed (%s); inspect configuration and persisted state locally",
                     type(error).__name__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
