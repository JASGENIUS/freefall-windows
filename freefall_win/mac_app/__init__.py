"""Freefall as an app on a Mac: a small folder around the launcher (launcher/launcher.c), in the user's Applications.

It is made on the user's own Mac, so macOS has no download to warn about, and signed there without an identity. macOS
ties the permissions to exactly these files. So nothing in here says which version of Freefall it opens, making it
again gives the same files, and an update leaves it alone.
"""

from __future__ import annotations

import hashlib
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from ..words import PRODUCT

HERE = Path(__file__).parent
IDENTIFIER = "io.github.jasgenius.freefall"
CODESIGN = "/usr/bin/codesign"
SIGN_LIMIT_S = 60
LAUNCHER, ICON, INFO, ENVIRONMENT = "MacOS/Freefall", "Resources/Freefall.icns", "Info.plist", "Resources/environment"
LAUNCHER_IS = "Resources/launcher.sha256"  # as it was before signing changed it: which launcher this app has
MICROPHONE = (
    "Freefall listens while you hold the shortcut, or always when you turn that on. The sound stays on this Mac."
)


class AppError(RuntimeError):
    """The app could not be made. The message is for the user."""


def place() -> Path:
    return Path.home() / "Applications" / f"{PRODUCT}.app"


def _info() -> bytes:
    return plistlib.dumps(
        {
            "CFBundleExecutable": Path(LAUNCHER).name,
            "CFBundleIconFile": Path(ICON).name,
            "CFBundleIdentifier": IDENTIFIER,
            "CFBundleInfoDictionaryVersion": "6.0",
            "CFBundleName": PRODUCT,
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": "1.0",  # of the launcher. Freefall's own is in its menu
            "CFBundleVersion": "1",
            "LSMinimumSystemVersion": "14.0",
            "LSUIElement": True,  # lives in the menu bar, not in the Dock
            "NSHighResolutionCapable": True,
            "NSMicrophoneUsageDescription": MICROPHONE,
        }
    )


def parts(environment: Path) -> dict[str, bytes]:
    """The files of the app, by their place in it. `environment`: where uv installed Freefall."""
    launcher = (HERE / "launcher").read_bytes()
    return {
        LAUNCHER: launcher,
        LAUNCHER_IS: hashlib.sha256(launcher).hexdigest().encode(),
        ICON: (HERE / "Freefall.icns").read_bytes(),
        INFO: _info(),
        ENVIRONMENT: f"{environment}\n".encode(),
    }


def _identifier(app: Path) -> str:
    try:
        return str(plistlib.loads((app / "Contents" / INFO).read_bytes()).get("CFBundleIdentifier"))
    except (OSError, plistlib.InvalidFileException, ValueError):
        return ""


def _is_there(app: Path, wanted: dict[str, bytes]) -> bool:
    """Whether this very app is there already. Signing changes the launcher, so that one goes by its note."""
    try:
        same = all((app / "Contents" / name).read_bytes() == data for name, data in wanted.items() if name != LAUNCHER)
        return same and (app / "Contents" / LAUNCHER).is_file() and _sign("--verify", "--strict", str(app))
    except OSError:
        return False


def _sign(*words: str) -> bool:
    done = subprocess.run([CODESIGN, *words], capture_output=True, timeout=SIGN_LIMIT_S, check=False)
    return done.returncode == 0


def install(environment: Path | None = None, app: Path | None = None) -> Path:
    """Put the app in the user's Applications folder. One that is right already stays as it is, with its permissions."""
    app = app or place()
    wanted = parts(environment or Path(sys.prefix))
    if _is_there(app, wanted):
        return app
    if app.exists() and _identifier(app) != IDENTIFIER:
        raise AppError(f"{app} is another app, so it is left alone. Move it away and run this again.")
    new = app.with_name(f".{app.name}-new")
    shutil.rmtree(new, ignore_errors=True)
    for name, data in wanted.items():
        file = new / "Contents" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    (new / "Contents" / LAUNCHER).chmod(0o755)
    if not _sign("--force", "--sign", "-", "--identifier", IDENTIFIER, str(new)):
        shutil.rmtree(new, ignore_errors=True)
        raise AppError("macOS would not sign the app.")
    if app.exists():
        shutil.rmtree(app)
    new.rename(app)
    return app
