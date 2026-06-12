#!/usr/bin/env bash
# ──────────────────────────────────────────────────────
#  Kunaki Creator — launch
#  Usage: ./run.sh
# ──────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

# Load .env
if [ -f .env ]; then
  set -a
  # shellcheck source=/dev/null
  source .env
  set +a
fi

# Check setup has been run
if [ ! -d ".venv" ]; then
  echo ""
  echo "  Run setup first:  bash install.sh"
  echo ""
  exit 1
fi

echo ""
echo "  Kunaki Creator → http://localhost:${PORT:-5000}"
echo "  Press Ctrl+C to stop."
echo ""

exec .venv/bin/python app.py
