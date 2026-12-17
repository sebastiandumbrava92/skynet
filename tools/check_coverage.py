"""Enforce per-module coverage floors that an aggregate gate can hide.

These are ratchets, not targets: raise a floor when a module improves, and
lower one only with a written reason. Run this after a coverage-producing
pytest run from the repository root.
"""

from __future__ import annotations

import sys
from pathlib import Path

import coverage

# Reviewed low-coverage or newly-covered modules. Keep this list focused on
# modules whose regressions would otherwise disappear into a healthy package
# average.
FLOORS = {
    "skynet/providers/opencode/events.py": 28,
    "skynet/providers/opencode/client.py": 38,
    "skynet/providers/opencode/subagent.py": 8,
    "skynet/providers/worker.py": 32,
    "skynet/platform/files.py": 37,
    "skynet/storage/paged_messages.py": 25,
    "skynet/storage/lazy_messages.py": 28,
    "skynet/ui/connections/feature.py": 18,
    "skynet/ui/history/search.py": 44,
    "skynet/ui/settings/animations_page.py": 10,
    "skynet/ui/shared/motion/overlay.py": 8,
    "skynet/ui/models/feature.py": 72,
    "skynet/ui/models/options.py": 92,
    "skynet/ui/agent/tools.py": 88,
    "skynet/ui/settings/providers_page.py": 85,
}


def main() -> int:
    data = coverage.Coverage()
    data.load()
    failures: list[str] = []
    for relative, floor in FLOORS.items():
        path = Path(relative).resolve()
        try:
            _, statements, _, missing, _ = data.analysis2(str(path))
        except Exception as exc:  # noqa: BLE001 - report the file, keep checking
            failures.append(f"{relative}: could not read coverage ({exc})")
            continue
        total = len(statements)
        if not total:
            failures.append(f"{relative}: no executable statements measured")
            continue
        percent = (total - len(missing)) / total * 100
        state = "ok" if percent >= floor else "FAIL"
        print(f"{state:4} {relative:48} {percent:5.1f}% (floor {floor}%)")
        if percent < floor:
            failures.append(f"{relative}: {percent:.1f}% < {floor}%")
    if failures:
        print("\nCoverage floors failed:", file=sys.stderr)
        for failure in failures:
            print(f"  - {failure}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
