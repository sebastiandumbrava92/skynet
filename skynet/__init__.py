"""Skynet package metadata, lazy CLI entry point, and Python control client."""

from importlib import import_module

from skynet.version import __version__ as __version__

__all__ = [
    "ChatBusyError",
    "ChatHandle",
    "ChatNotFoundError",
    "ChatNotOwnedError",
    "ChildLimitError",
    "DepthLimitError",
    "FeatureUnavailableError",
    "InvalidArgumentError",
    "ModelRequiredError",
    "OrchestrationError",
    "PromptRejectedError",
    "SelfPromptError",
    "SkynetClient",
    "SkynetNotRunningError",
    "WaitCancelledError",
    "__version__",
    "connect",
    "main",
]

_CONTROL_EXPORTS = {
    "ChatBusyError",
    "ChatHandle",
    "ChatNotFoundError",
    "ChatNotOwnedError",
    "ChildLimitError",
    "DepthLimitError",
    "FeatureUnavailableError",
    "InvalidArgumentError",
    "ModelRequiredError",
    "OrchestrationError",
    "PromptRejectedError",
    "SelfPromptError",
    "SkynetClient",
    "SkynetNotRunningError",
    "WaitCancelledError",
    "connect",
}


def main(argv=None):
    return import_module("skynet.app.cli").main(argv)


def __getattr__(name):
    if name in _CONTROL_EXPORTS:
        value = getattr(import_module("skynet.control"), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
