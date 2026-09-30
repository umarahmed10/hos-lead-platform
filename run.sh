#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

echo
echo "========================================================="
echo "  HOS Scraper Master - Launcher"
echo "========================================================="
echo

# Detect Python
if command -v python3 >/dev/null 2>&1; then
    PY=python3
elif command -v python >/dev/null 2>&1; then
    PY=python
else
    echo "ERROR: Python is not installed."
    echo "Install Python 3.10+ from https://python.org and try again."
    exit 1
fi

# Re-install deps if requirements.txt is newer than the marker, OR if marker is missing
NEEDS_INSTALL=0
if [ ! -f ".deps_installed" ]; then
    NEEDS_INSTALL=1
elif [ requirements.txt -nt .deps_installed ]; then
    NEEDS_INSTALL=1
    echo "requirements.txt updated since last run — reinstalling deps..."
fi

if [ $NEEDS_INSTALL -eq 1 ]; then
    echo "Installing dependencies (~30 sec)..."
    $PY -m pip install --upgrade pip --quiet
    $PY -m pip install -r requirements.txt --quiet
    touch .deps_installed
    echo "Dependencies installed."
fi

echo
echo "Starting server at http://localhost:5050"
echo "Press CTRL+C to stop."
echo

# Try to open browser (best-effort)
if command -v open >/dev/null 2>&1; then
    (sleep 1 && open http://localhost:5050) &
elif command -v xdg-open >/dev/null 2>&1; then
    (sleep 1 && xdg-open http://localhost:5050) &
fi

$PY -m uvicorn main:app --host 0.0.0.0 --port 5050
