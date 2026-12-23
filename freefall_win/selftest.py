"""Does this Freefall work on this PC? Run as `python -m freefall_win.selftest`.

An update is run through this before it takes the place of a Freefall that works, and GitHub runs it on the installed
package before a release is made. Nothing is shown, no microphone or keyboard is opened, and nothing is sent.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

PASSED = "works"


def main() -> int:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"  # windows are drawn in memory, never on the desktop
    from PySide6.QtWidgets import QApplication

    from . import __version__, brainproc, phone_server, update_helper
    from .controller import Controller
    from .ui import theme

    app = QApplication(sys.argv[:1])
    theme.dress(app)
    if missing := theme.missing_pictures():
        raise RuntimeError(f"pictures of the controls are missing: {', '.join(missing)}")
    if missing := phone_server.missing_files():
        raise RuntimeError(f"files of the phone's page are missing: {', '.join(missing)}")
    controller = Controller(app)  # every window, the tray menu and all that they need
    if not Path(update_helper.__file__).is_file():
        raise RuntimeError("the update helper is missing: this version could never be updated")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        brainproc.stop(brainproc.start(brainproc.BrainSpec("fake:demo"), Path(folder)))
    del controller
    print(f"freefall-win {__version__} {PASSED}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
