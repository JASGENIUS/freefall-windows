"""Secrets in Windows Credential Manager, for this Windows user on this PC. Nothing here says what is in one."""

from __future__ import annotations

import sys

NOT_FOUND = 1168  # ERROR_NOT_FOUND


class CredentialError(OSError):
    """Windows would not keep or remove it. The message is Windows' own and never holds the secret."""


def save(target: str, user: str, secret: str, comment: str) -> None:
    if sys.platform != "win32":
        raise CredentialError("Only Windows has a Credential Manager.")
    import pywintypes
    import win32cred

    credential = {
        "Type": win32cred.CRED_TYPE_GENERIC,
        "TargetName": target,
        "UserName": user,
        "CredentialBlob": secret,
        "Comment": comment,
        "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,  # stays on this PC
    }
    try:
        win32cred.CredWrite(credential, 0)
    except pywintypes.error as exc:
        raise CredentialError(exc.strerror) from None


def remove(target: str) -> None:
    """Harmless when there is none."""
    if sys.platform != "win32":
        return
    import pywintypes
    import win32cred

    try:
        win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC, 0)
    except pywintypes.error as exc:
        if exc.winerror != NOT_FOUND:
            raise CredentialError(exc.strerror) from None


def read(target: str) -> str:
    """Empty when there is none, or when Windows cannot read it: either way there is nothing to use."""
    if sys.platform != "win32":
        return ""
    import pywintypes
    import win32cred

    try:
        blob = win32cred.CredRead(target, win32cred.CRED_TYPE_GENERIC, 0)["CredentialBlob"]
    except pywintypes.error:
        return ""
    return blob.decode("utf-16-le", errors="ignore")
