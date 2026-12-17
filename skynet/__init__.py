"""Skynet package metadata and lazy command-line entry point."""

from importlib import import_module

from skynet.version import __version__ as __version__

__all__ = ["__version__", "main"]


def main(argv=None):
    return import_module("skynet.app.cli").main(argv)
