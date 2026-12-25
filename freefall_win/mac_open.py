"""What the brain asks of a Mac besides the mouse and keyboard: open "Name", and copy a part of the screen.

An app that is opened by its name is in front in one step. Spotlight takes four, and the safety check asks the user
about it every time, because Cmd+Space has a key in it that can press a button.
"""

from __future__ import annotations

import base64
import binascii
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from freefall.open_links import instant_link, link_error

from .words import IS_MAC

if IS_MAC:
    import AppKit
    import objc

VERBS = frozenset({"open", "copy"})
APP, FOLDER, LINK = "app", "folder", "link"

FINDER = "com.apple.finder"
APP_FOLDERS = (
    "/Applications",
    "/Applications/Utilities",
    "/System/Applications",
    "/System/Applications/Utilities",
    "/System/Cryptexes/App/System/Applications",  # Safari
    "/System/Library/CoreServices",  # Finder
)
FOLDERS = {"home": "", "home folder": "", "desktop": "Desktop", "documents": "Documents", "downloads": "Downloads"}
FOLDERS |= {"pictures": "Pictures", "music folder": "Music", "movies": "Movies", "applications": "/Applications"}
ALSO_CALLED = {
    "settings": "system settings",
    "preferences": "system settings",
    "system preferences": "system settings",
    "file explorer": "finder",
    "files": "finder",
    "vs code": "visual studio code",
    "vscode": "visual studio code",
}
BETWEEN_WORDS = re.compile(r"[\s\-_.]+")

STARTS_WITHIN_S = 10.0  # the brain gives a line 30; an app that takes longer is still on its way
IN_FRONT_WITHIN_S = 2.0
LOOK_EVERY_S = 0.02
MAX_PICTURE_BYTES = 12 << 20
NOT_FOUND, FAILED, NO_PICTURE = "open_not_found", "open_failed", "copy_failed"  # upstream has words for the first two


@dataclass(frozen=True)
class Target:
    kind: str
    where: str  # a path or an address


# ----------------------------------------------------------------- finding
def find(name: str, home: Path | None = None, places: Iterable[str] = APP_FOLDERS) -> Target | None:
    """The app, folder or web page of that name; None when this Mac has none. Never a file, and nothing is started."""
    name, home = name.strip(), home or Path.home()
    if link := instant_link(name):
        return Target(LINK, link) if link_error(link) is None else None
    if name.startswith(("/", "~")):
        path = home / name[2:] if name == "~" or name.startswith("~/") else Path(name)
        return _plain_folder(path)
    folder = FOLDERS.get(name.casefold())
    if folder is not None and (there := _plain_folder(home / folder)):
        return there
    apps = _apps([*places, str(home / "Applications")])
    app = _called(name, apps, lambda path: path.stem) or _called(name, apps, _shown_name)
    return Target(APP, str(app)) if app else None


def _plain_folder(path: Path) -> Target | None:
    """That folder, unless it is an app or another bundle, by its real name. One we may not look into is not found."""
    try:
        path = path.resolve()
        plain = path.is_dir() and not path.suffix and not (path / "Contents").exists()
    except (OSError, RuntimeError, ValueError):  # not ours to read, links in a circle, or no name for a folder at all
        return None
    return Target(FOLDER, str(path)) if plain else None


def _apps(places: Iterable[str]) -> list[Path]:
    """Every app in those folders, and one folder down: some come in a folder of their own."""
    found = []
    for place in places:
        for entry in _entries(Path(place)):
            inside = [entry] if entry.suffix == ".app" else _entries(entry) if not entry.suffix else []
            found += [path for path in inside if path.suffix == ".app"]
    return found


def _entries(folder: Path) -> list[Path]:
    try:
        return sorted(folder.iterdir())
    except OSError:  # not there, not a folder or not ours to read
        return []


def _called(name: str, apps: list[Path], shown: Callable[[Path], str]) -> Path | None:
    """The app of that name, or the only one with these words in its name: "Chrome" is Google Chrome."""
    wanted = name.casefold().removesuffix(".app")
    wanted = ALSO_CALLED.get(wanted, wanted)
    names: dict[str, Path] = {}
    for path in apps:
        names.setdefault(shown(path).casefold(), path)
    if wanted in names:
        return names[wanted]
    words = set(BETWEEN_WORDS.split(wanted)) - {""}
    near = [each for each in names if words and words <= set(BETWEEN_WORDS.split(each))]
    best = min(near, key=len, default="")
    return names[best] if best and all(each.startswith(best) for each in near) else None


def _shown_name(path: Path) -> str:
    """What the user sees under the icon, in their own language."""
    if not IS_MAC:
        return path.stem
    return str(AppKit.NSFileManager.defaultManager().displayNameAtPath_(str(path))).removesuffix(".app")


# ----------------------------------------------------------------- doing
def run(verb: str, args: dict[str, Any], image: Any) -> str | None:
    """Run such a line. Returns what went wrong. Waits, so not for the thread that draws or listens."""
    with objc.autorelease_pool():
        if verb == "copy":
            return _copy(image)
        target = find(str(args.get("text", "")))
        return _open(target) if target else NOT_FOUND


def _open(target: Target) -> str | None:
    space, how = AppKit.NSWorkspace.sharedWorkspace(), AppKit.NSWorkspaceOpenConfiguration.configuration()
    how.setActivates_(True)
    over = threading.Event()
    said: list[tuple[Any, Any]] = []

    def opened(app: Any, error: Any) -> None:
        said.append((app, error))
        over.set()

    if target.kind == LINK:
        url = AppKit.NSURL.URLWithString_(target.where)
        if url is None:
            return FAILED
        space.openURL_configuration_completionHandler_(url, how, opened)
    elif target.kind == APP:
        url = AppKit.NSURL.fileURLWithPath_(target.where)
        space.openApplicationAtURL_configuration_completionHandler_(url, how, opened)
    else:  # in Finder, whatever program says it can open folders
        url, finder = AppKit.NSURL.fileURLWithPath_(target.where), space.URLForApplicationWithBundleIdentifier_(FINDER)
        space.openURLs_withApplicationAtURL_configuration_completionHandler_([url], finder, how, opened)
    if not over.wait(STARTS_WITHIN_S):
        return None  # macOS took it; the next picture shows how far it is
    app, error = said[0]
    if error is not None:
        return FAILED
    _wait_until_in_front(app, space)
    return None


def _wait_until_in_front(app: Any, space: Any) -> None:
    """Keys pressed before that would go to the program the user was in."""
    end = time.monotonic() + IN_FRONT_WITHIN_S
    while app is not None and time.monotonic() < end:
        front = space.frontmostApplication()
        if front is not None and front.processIdentifier() == app.processIdentifier() and app.isFinishedLaunching():
            return
        time.sleep(LOOK_EVERY_S)


def _copy(image: Any) -> str | None:
    """Put the picture the brain cut out of the screen on the clipboard."""
    try:
        png = base64.b64decode(image["png"], validate=True)
    except (TypeError, KeyError, binascii.Error, ValueError):
        return NO_PICTURE
    data = AppKit.NSData.dataWithBytes_length_(png, len(png))
    if len(png) > MAX_PICTURE_BYTES or AppKit.NSImage.alloc().initWithData_(data) is None:
        return NO_PICTURE
    board = AppKit.NSPasteboard.generalPasteboard()
    board.clearContents()
    return None if board.setData_forType_(data, AppKit.NSPasteboardTypePNG) else NO_PICTURE
