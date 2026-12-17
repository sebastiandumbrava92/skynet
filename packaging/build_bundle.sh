#!/usr/bin/env bash
# Build the one-directory Skynet desktop bundle with PyInstaller.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ -n "${PYTHON:-}" ]]; then
    INTERPRETER="$PYTHON"
elif command -v python3 >/dev/null 2>&1; then
    INTERPRETER=python3
else
    INTERPRETER=python
fi

if ! "$INTERPRETER" -c "import PyInstaller" >/dev/null 2>&1; then
    echo "PyInstaller is required. Install it with:" >&2
    echo "    $INTERPRETER -m pip install -e '.[release]'" >&2
    exit 1
fi

exec "$INTERPRETER" -m PyInstaller --clean --noconfirm packaging/skynet.spec "$@"
