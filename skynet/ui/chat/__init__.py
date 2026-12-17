"""Public chat presentation API."""

from importlib import import_module

_EXPORTS = {
    'ChatPageFeature': 'skynet.ui.chat.feature',
    'MirrorController': 'skynet.ui.chat.mirror',
    'MirrorHost': 'skynet.ui.chat.mirror',
    'MirrorWindow': 'skynet.ui.chat.mirror',
    'MirrorGlyph': 'skynet.ui.chat.mirror_glyph',
}
__all__ = list(_EXPORTS)


def __getattr__(name):
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value
