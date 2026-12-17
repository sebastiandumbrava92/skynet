"""Qt application bootstrap; CLI metadata remains Qt-free."""

import logging
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from skynet.app.cli import build_parser
from skynet.app.window import SkynetWindow
from skynet.platform.brand import DEFAULT_BRAND_ICON
from skynet.platform.logging import (
    _redacted_traceback,
    configure_logging,
    install_excepthook,
)
from skynet.platform.redaction import redact_text
from skynet.ui.shared.theme import SkynetStyle, build_stylesheet, icon
from skynet.ui.shared.theme import color as theme_color
from skynet.version import __version__


def _parse_arguments(argv):
    """Parse Skynet options, leaving Qt options for QApplication."""
    args, remaining = build_parser().parse_known_args(argv[1:])
    return args, [argv[0], *remaining]


def _ensure_application(qt_argv):
    try:
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except (ImportError, AttributeError):
        pass
    existing = QApplication.instance()
    app = existing if isinstance(existing, QApplication) else QApplication(qt_argv)
    app.setApplicationName("Skynet")
    app.setApplicationDisplayName("Skynet")
    app.setOrganizationName("Skynet")
    app.setApplicationVersion(__version__)
    app.setStyle(SkynetStyle("Fusion"))
    app.setWindowIcon(icon(DEFAULT_BRAND_ICON, theme_color("accent"), 48))
    return app


def _show_fatal_dialog(app, message: str) -> None:
    try:
        from PySide6.QtWidgets import QMessageBox
        if app is not None and not app.styleSheet():
            app.setStyleSheet(build_stylesheet())
        QMessageBox.critical(None, "Skynet", message)
    except Exception:  # noqa: S110,BLE001 - best-effort when headless
        pass


def main(argv=None):
    argv = list(sys.argv) if argv is None else list(argv)
    if not argv:
        argv = ["skynet"]
    args, qt_argv = _parse_arguments(argv)
    if args.data_dir:
        os.environ["SKYNET_HOME"] = str(Path(args.data_dir).expanduser())
        os.environ["SKYNET_HOME_SOURCE"] = "cli"

    from skynet.storage.paths import StorageError, ensure_home, resolve_storage

    try:
        storage = resolve_storage()
        ensure_home(storage)
    except (StorageError, OSError) as exc:
        print(f"skynet: {exc}", file=sys.stderr)
        try:
            app = _ensure_application(qt_argv)
            _show_fatal_dialog(app, str(exc))
        except Exception:  # noqa: S110,BLE001
            pass
        return 2
    configure_logging(storage.logs_dir)
    install_excepthook()
    logger = logging.getLogger("skynet")
    logger.info(
        "Starting Skynet %s with profile %s (%s)",
        __version__,
        storage.home,
        storage.describe_source(),
    )

    app = _ensure_application(qt_argv)
    try:
        window = SkynetWindow()
    except (StorageError, OSError) as exc:
        logger.error("Could not open profile: %s", exc)
        _show_fatal_dialog(app, str(exc))
        return 1
    except Exception as exc:  # noqa: BLE001 - surface fatal GUI startup failure
        logger.critical(
            "Startup failed\n%s",
            _redacted_traceback(type(exc), exc, exc.__traceback__),
        )
        _show_fatal_dialog(
            app,
            f"Skynet could not start: {redact_text(str(exc) or type(exc).__name__)}",
        )
        return 1
    window.show()
    window._apply_startup_visibility()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
