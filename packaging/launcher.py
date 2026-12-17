"""Frozen-application entry point used by the PyInstaller bundle."""

from skynet.app.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
