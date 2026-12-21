#!/usr/bin/env bash
# Run from the repository root with the Python 3.12 development venv active.
set -euo pipefail
python -m pip check
ruff format --check .
ruff check .
mypy src tools
shellcheck tools/quality.sh
actionlint
python -m compileall -q src tests tools

# No ambient account credentials, local dotenv overrides or hosted job inputs.
offline() {
  env -i PATH="$PATH" PYTHONPATH=src PYTHON_DOTENV_DISABLED=1 "$@"
}
offline python -m coverage run --branch --source=src/automation -m tools.offline_tests
python -m coverage report -m
for config in configs/jobs/*.yaml; do
  offline python -m automation --config "$config" --validate
done

# Only the advisory check needs network access after installation.
pip-audit --strict --disable-pip --no-deps -r requirements.lock -r requirements-dev.lock
