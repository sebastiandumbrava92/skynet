"""Qt-free command-line entrypoint.

Argument parsing and ``--help``/``--version`` handling deliberately avoid
importing PySide6 so metadata works in headless installs.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from skynet.version import __version__


def build_parser():
    parser = argparse.ArgumentParser(
        prog="skynet",
        description="A desktop client for local and hosted AI model endpoints.",
    )
    parser.add_argument(
        "--data-dir",
        metavar="PATH",
        help="store configuration and conversation history in PATH",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"Skynet {__version__}",
    )
    return parser


def main(argv=None):
    argv = list(sys.argv) if argv is None else list(argv)
    if not argv:
        argv = ["skynet"]
    args, remaining = build_parser().parse_known_args(argv[1:])
    if args.data_dir:
        os.environ["SKYNET_HOME"] = str(Path(args.data_dir).expanduser())
        os.environ["SKYNET_HOME_SOURCE"] = "cli"

    # Import Qt and the application only after parsing succeeds. This keeps
    # `python -m skynet --version` and `--help` usable without PySide6.
    from skynet.app.api import main as application_main

    return application_main([argv[0], *remaining])


if __name__ == "__main__":
    raise SystemExit(main())
