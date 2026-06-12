#!/usr/bin/env bash
# ──────────────────────────────────────────────────────
#  Kunaki Creator — one-time setup
#  Run once: bash install.sh
# ──────────────────────────────────────────────────────
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

echo ""
echo "  ┌─────────────────────────────────┐"
echo "  │  Kunaki Creator — Setup         │"
echo "  └─────────────────────────────────┘"
echo ""

# ── Python check (prefer 3.11 / 3.10 — nodriver requires 3.10+) ──────────────
PYTHON=""
for candidate in python3.13 python3.12 python3.11 python3.10; do
  if command -v "$candidate" &>/dev/null; then
    PYTHON="$candidate"
    break
  fi
done

# Fall back to plain python3 if nothing newer found
if [ -z "$PYTHON" ]; then
  PYTHON=python3
fi

if ! command -v "$PYTHON" &>/dev/null; then
  echo "  ✗ Python 3.10+ is required."
  echo "    Download: https://python.org/downloads"
  exit 1
fi

PY_MINOR=$("$PYTHON" -c "import sys; print(sys.version_info.minor if sys.version_info.major==3 else 0)")
PY_MAJOR=$("$PYTHON" -c "import sys; print(sys.version_info.major)")
if [ "$PY_MAJOR" -lt 3 ] || [ "$PY_MINOR" -lt 10 ]; then
  echo "  ✗ Python 3.10+ required (found $($PYTHON --version))"
  echo "    Install Python 3.11: brew install python@3.11"
  echo "    Or download: https://python.org/downloads"
  exit 1
fi

echo "  ✓ $($PYTHON --version)"

# ── Virtual environment ───────────────────────────────
if [ ! -d ".venv" ]; then
  echo "  → Creating virtual environment…"
  "$PYTHON" -m venv .venv
  echo "  ✓ .venv created"
else
  echo "  ✓ .venv already exists"
fi

# ── Dependencies ──────────────────────────────────────
echo "  → Installing Python dependencies…"
.venv/bin/pip install --upgrade pip -q --disable-pip-version-check
.venv/bin/pip install -r requirements-ui.txt -q --disable-pip-version-check
echo "  ✓ Dependencies installed"
echo "    (nodriver uses your system Chrome — no separate browser download)"

# ── Credentials ───────────────────────────────────────
echo ""
echo "  ┌─────────────────────────────────┐"
echo "  │  Kunaki Account                 │"
echo "  └─────────────────────────────────┘"
echo ""

if [ -f ".env" ]; then
  echo "  .env already exists — credentials are saved."
  read -r -p "  Update credentials? [y/N] " UPDATE_CREDS
  if [[ "$UPDATE_CREDS" =~ ^[Yy]$ ]]; then
    rm .env
  else
    echo "  Skipping."
  fi
fi

if [ ! -f ".env" ]; then
  echo "  Enter your Kunaki login (kunaki.com):"
  echo ""
  read -r -p "  Email:    " KUNAKI_EMAIL
  read -r -s -p "  Password: " KUNAKI_PASS
  echo ""
  printf "KUNAKI_USER_ID=%s\nKUNAKI_PASSWORD=%s\n" "$KUNAKI_EMAIL" "$KUNAKI_PASS" > .env
  chmod 600 .env
  echo "  ✓ Credentials saved to .env"
fi

# ── Registry path (optional) ─────────────────────────
if [ ! -f "kunaki-products.json" ] && [ -z "$KUNAKI_REGISTRY_PATH" ]; then
  printf '{\n  "_readme": "Kunaki Product ID registry. Add entries after running the creator."\n}\n' > kunaki-products.json
fi

# ── Make run.sh executable ───────────────────────────
chmod +x run.sh 2>/dev/null || true

# ── Done ──────────────────────────────────────────────
echo ""
echo "  ┌─────────────────────────────────┐"
echo "  │  ✓ Setup complete               │"
echo "  └─────────────────────────────────┘"
echo ""
echo "  Start the app:"
echo "    ./run.sh"
echo ""
echo "  Or open http://localhost:5000 after starting."
echo ""
