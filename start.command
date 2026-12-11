#!/bin/bash
# Start Strike 7 Music Visualizer on a Mac.
# Run in Terminal:  bash start.command   (or double-click after  chmod +x start.command)
cd "$(dirname "$0")" || exit 1

PY=""
for cand in python3.14 python3.13 python3.12 python3.11 python3; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
        PY="$cand"
        break
    fi
done
if [ -z "$PY" ]; then
    echo "Could not find Python 3.11 or newer."
    echo "Install it from https://www.python.org/downloads/ or with Homebrew:  brew install python"
    exit 1
fi

if [ ! -x .venv/bin/python ]; then
    echo "Creating a separate Python environment in this folder (first run only) ..."
    "$PY" -m venv .venv || exit 1
fi

echo "Checking packages (only the first run takes a while) ..."
.venv/bin/python -m pip install --quiet --disable-pip-version-check hidapi numpy pillow sounddevice certifi || exit 1
.venv/bin/python -m pip install --quiet --disable-pip-version-check catap \
    || echo "(catap was not installed: it needs macOS 14.2 or newer. Use BlackHole, see README.)"

.venv/bin/python strike7_visualizer.py "$@"
