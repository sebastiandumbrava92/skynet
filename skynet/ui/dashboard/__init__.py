"""Public dashboard presentation API."""

from importlib import import_module

_EXPORTS = {'DashboardFeature': 'skynet.ui.dashboard.feature', 'UsageFeature': 'skynet.ui.dashboard.usage'}
__all__ = list(_EXPORTS)


def __getattr__(name):
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value
