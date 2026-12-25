"""Entry point: one instance, a tray icon, no main window."""

from __future__ import annotations

import argparse
import faulthandler
import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from . import settings, update_helper, updates
from .controller import Controller
from .system import desk
from .ui import theme
from .ui.widgets import app_icon
from .words import CORNER, PRODUCT

APP_NAME = "Freefall"
LOCK_STALE_MS = 0  # never treat a live lock as stale
UPDATING = "Freefall is changing to a new version. It opens by itself in a moment."
LOG_BYTES = 512_000
LOG_BACKUPS = 2


def configure_logging() -> None:
    """A small local log of what happened, for working out why something went wrong."""
    log_dir = settings.log_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_dir / "app.log", maxBytes=LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger = logging.getLogger("freefall_win")
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    # Written only when "transcript" is on in settings.json: the words themselves, unlike app.log.
    words = RotatingFileHandler(
        log_dir / "transcript.log", maxBytes=LOG_BYTES, backupCount=1, encoding="utf-8", delay=True
    )
    words.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    transcript = logging.getLogger("freefall_win.transcript")
    transcript.propagate = False
    transcript.addHandler(words)


def keep_crash_reports() -> None:
    """Without a console an error would vanish. Keep Python errors in app.log
    and a hard crash's stack in crash.log, so a window that disappears can be explained."""
    log = logging.getLogger("freefall_win")

    def report(kind, error, trace) -> None:
        log.error("unhandled %s", kind.__name__, exc_info=(kind, error, trace))

    sys.excepthook = report
    threading.excepthook = lambda args: report(args.exc_type, args.exc_value, args.exc_traceback)
    crash_file = (settings.log_dir() / "crash.log").open("a", encoding="utf-8")
    try:
        faulthandler.enable(file=crash_file)
    except (OSError, RuntimeError) as exc:  # macOS 15 can refuse the memory for it. Its own crash reports still work
        log.info("hard crashes are not kept in crash.log: %s", exc)
    log.info("started")


def main() -> int:
    parser = argparse.ArgumentParser(prog="freefall_win", description=PRODUCT)
    parser.add_argument("--ask", default="", metavar="TEXT", help="send this request as soon as Freefall is ready")
    parser.add_argument(update_helper.BY_HELPER, action="store_true", help=argparse.SUPPRESS)
    args, qt_args = parser.parse_known_args()
    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())
    theme.dress(app)
    desk.start_up()

    settings.data_dir().mkdir(parents=True, exist_ok=True)
    # Programs are looked up on PATH only, never in whatever folder this was started from.
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    os.chdir(settings.data_dir())
    if not args.by_update_helper and updates.is_changing_over():
        QMessageBox.information(None, APP_NAME, UPDATING)
        return 0
    lock = QLockFile(str(settings.data_dir() / "freefall.lock"))
    lock.setStaleLockTime(LOCK_STALE_MS)
    if not lock.tryLock(0):
        QMessageBox.information(None, APP_NAME, f"Freefall is already running. Look for its icon {CORNER}.")
        return 0
    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, APP_NAME, "Freefall needs the notification area, which is not available.")
        return 1

    configure_logging()
    keep_crash_reports()
    controller = Controller(app)
    controller.start(args.ask)
    code = app.exec()
    lock.unlock()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
