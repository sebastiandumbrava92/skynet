#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [[ -n "${PYTHON:-}" ]]; then
    INTERPRETER="$PYTHON"
elif command -v python >/dev/null 2>&1; then
    INTERPRETER=python
else
    INTERPRETER=python3
fi

exec "$INTERPRETER" -m skynet "$@"
