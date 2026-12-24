"""What macOS lets Freefall do, and asking for it. macOS decides, and only the user can say yes, in its settings."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

SETTINGS = "x-apple.systempreferences:com.apple.preference.security?Privacy_{}"
ALLOWED, NOT_ASKED = 3, 0  # AVAuthorizationStatus


@dataclass(frozen=True)
class Permission:
    name: str  # as macOS has it in its settings
    why: str
    allowed: Callable[[], bool]
    ask: Callable[[], None]


def _open(page: str) -> None:
    import AppKit

    AppKit.NSWorkspace.sharedWorkspace().openURL_(AppKit.NSURL.URLWithString_(SETTINGS.format(page)))


def can_see() -> bool:
    import Quartz

    return bool(Quartz.CGPreflightScreenCaptureAccess())


def _ask_to_see() -> None:
    import Quartz

    if not Quartz.CGRequestScreenCaptureAccess():  # puts Freefall in the list, where the user turns it on
        _open("ScreenCapture")


def can_act() -> bool:
    import ApplicationServices

    return bool(ApplicationServices.AXIsProcessTrusted())


def _ask_to_act() -> None:
    import ApplicationServices

    prompt = {ApplicationServices.kAXTrustedCheckOptionPrompt: True}
    if not ApplicationServices.AXIsProcessTrustedWithOptions(prompt):
        _open("Accessibility")


def can_hear() -> bool:
    import AVFoundation

    audio = AVFoundation.AVMediaTypeAudio
    return AVFoundation.AVCaptureDevice.authorizationStatusForMediaType_(audio) == ALLOWED


def _ask_to_hear() -> None:
    import AVFoundation

    device, audio = AVFoundation.AVCaptureDevice, AVFoundation.AVMediaTypeAudio
    if device.authorizationStatusForMediaType_(audio) == NOT_ASKED:
        device.requestAccessForMediaType_completionHandler_(audio, lambda _yes: None)
    else:
        _open("Microphone")


SCREEN = Permission(
    "Screen Recording", "To see what is on the screen. macOS closes Freefall once: open it again.", can_see, _ask_to_see
)
ACCESSIBILITY = Permission("Accessibility", "To use the mouse and keyboard, in Act mode.", can_act, _ask_to_act)
MICROPHONE = Permission("Microphone", "To hear you. The sound stays on this Mac.", can_hear, _ask_to_hear)
ALL = (SCREEN, ACCESSIBILITY, MICROPHONE)


def problem(acting: bool) -> str:
    """Why a request cannot run yet, or nothing. `acting`: it will use the mouse and keyboard."""
    missing = [p.name for p in (SCREEN, *((ACCESSIBILITY,) if acting else ())) if not p.allowed()]
    if not missing:
        return ""
    return f"macOS does not let Freefall do this yet. Allow {' and '.join(missing)}, then ask again."
