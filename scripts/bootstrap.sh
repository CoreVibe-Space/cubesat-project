#!/usr/bin/env bash
# Bootstrap a reproducible Python 3.12 environment for this repository.
# Usage: scripts/bootstrap.sh   (override interpreter with PYTHON_BIN=python3.12.16)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$REPO_ROOT"

PYTHON_BIN="${PYTHON_BIN:-python3.12}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "[bootstrap] '$PYTHON_BIN' not found. Python 3.12 is required (set PYTHON_BIN to override)." >&2
  exit 1
fi

if [ ! -d .venv ]; then
  echo "[bootstrap] Creating .venv with $("$PYTHON_BIN" --version)..."
  "$PYTHON_BIN" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate

echo "[bootstrap] Installing dependencies..."
python -m pip install --upgrade pip
python -m pip install -r requirements.txt -r requirements-dev.txt

echo "[bootstrap] Done."
echo "[bootstrap] Activate: source .venv/bin/activate"
echo "[bootstrap] Tests:    python -m pytest tests/ --no-cov"
