"""Locale and Qt translation loading.

Skynet's own strings currently ship in English. This module still applies the
selected locale to Qt and loads Qt's standard-dialog translations when the
PySide6 installation provides them. Application catalogs can be added as
``locales/skynet_<language>.qm`` files.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator

LOCALES = (("", "System default (Qt dialogs)"), ("en", "English (Qt dialogs)"))
_TRANSLATORS: list[QTranslator] = []


def available_languages():
    """Return ``(code, label)`` pairs offered by the settings UI.

    Includes Qt standard-dialog catalogs found in the PySide6 installation and
    any application catalogs under ``skynet/locales``.
    """
    entries = list(LOCALES)
    seen = {code for code, _label in entries}

    translations = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
    for catalog in sorted(translations.glob("qtbase_*.qm")):
        code = catalog.stem.removeprefix("qtbase_")
        if code not in seen:
            entries.append((code, QLocale(code).nativeLanguageName() or code))
            seen.add(code)

    local = Path(__file__).resolve().parents[1] / "locales"
    for catalog in sorted(local.glob("skynet_*.qm")):
        code = catalog.stem.removeprefix("skynet_")
        if code not in seen:
            entries.append((code, QLocale(code).nativeLanguageName() or code))
            seen.add(code)
    return entries


def apply_language(app, language):
    """Apply ``language`` to Qt and load available translation catalogs.

    Returns whether any catalog was loaded. Selection takes effect for newly
    created widgets and standard dialogs; restart the application for a full
    relayout.
    """
    for translator in _TRANSLATORS:
        try:
            app.removeTranslator(translator)
        except (AttributeError, RuntimeError):
            pass
    _TRANSLATORS.clear()

    selected = str(language or "").strip()
    locale = QLocale(selected) if selected else QLocale.system()
    QLocale.setDefault(locale)
    code = selected or locale.name()
    if app is None or not code:
        return False

    # Qt catalogs are commonly named for the language ("qtbase_de.qm") rather
    # than the full locale ("qtbase_de_DE.qm"), so try both forms.
    candidates = [code]
    language = code.split("_", 1)[0]
    if language and language != code:
        candidates.append(language)

    loaded = False
    translations_path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    for candidate in candidates:
        qt_translator = QTranslator(app)
        if qt_translator.load(f"qtbase_{candidate}", translations_path):
            app.installTranslator(qt_translator)
            _TRANSLATORS.append(qt_translator)
            loaded = True
            break

    for candidate in candidates:
        catalog = (
            Path(__file__).resolve().parents[1] / "locales"
            / f"skynet_{candidate}.qm"
        )
        if not catalog.is_file():
            continue
        app_translator = QTranslator(app)
        if app_translator.load(str(catalog)):
            app.installTranslator(app_translator)
            _TRANSLATORS.append(app_translator)
            loaded = True
        break
    return loaded
