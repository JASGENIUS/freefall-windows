"""Secrets in the system's own safe, for this user on this computer. Nothing here says what is in one.

Windows Credential Manager on a PC, the login keychain on a Mac."""

from __future__ import annotations

import sys

NOT_FOUND = 1168  # ERROR_NOT_FOUND
IS_MAC = sys.platform == "darwin"


class CredentialError(OSError):
    """The system would not keep or remove it. The message is the system's own and never holds the secret."""


def save(target: str, user: str, secret: str, comment: str) -> None:
    if IS_MAC:
        return _save_on_mac(target, user, secret, comment)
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
    if IS_MAC:
        return _remove_on_mac(target)
    import pywintypes
    import win32cred

    try:
        win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC, 0)
    except pywintypes.error as exc:
        if exc.winerror != NOT_FOUND:
            raise CredentialError(exc.strerror) from None


def is_there(target: str) -> bool:
    """Whether something is kept under this name. On a Mac this doesn't read it: macOS lets only the app that saved it
    do so, and would ask the user when it is setup or the test of an update that wants to know."""
    if not IS_MAC:
        return bool(read(target))
    import Security

    status, _found = Security.SecItemCopyMatching(_named(target) | {Security.kSecReturnAttributes: True}, None)
    return status == Security.errSecSuccess


def read(target: str) -> str:
    """Empty when there is none, or when it cannot be read: either way there is nothing to use."""
    if IS_MAC:
        return _read_on_mac(target)
    import pywintypes
    import win32cred

    try:
        blob = win32cred.CredRead(target, win32cred.CRED_TYPE_GENERIC, 0)["CredentialBlob"]
    except pywintypes.error:
        return ""
    return blob.decode("utf-16-le", errors="ignore")


# ----------------------------------------------------------------- a Mac's keychain
def _named(target: str) -> dict:
    import Security

    return {Security.kSecClass: Security.kSecClassGenericPassword, Security.kSecAttrService: target}


def _check(status: int) -> None:
    import Security

    if status not in (Security.errSecSuccess, Security.errSecItemNotFound):
        raise CredentialError(str(Security.SecCopyErrorMessageString(status, None) or f"error {status}"))


def _save_on_mac(target: str, user: str, secret: str, comment: str) -> None:
    import Security

    _remove_on_mac(target)
    new = {
        Security.kSecAttrAccount: user,
        Security.kSecAttrComment: comment,
        Security.kSecValueData: secret.encode(),
        Security.kSecAttrSynchronizable: False,  # stays on this Mac
    }
    status, _item = Security.SecItemAdd(_named(target) | new, None)
    _check(status)


def _remove_on_mac(target: str) -> None:
    import Security

    _check(Security.SecItemDelete(_named(target)))


def _read_on_mac(target: str) -> str:
    import Security

    question = {Security.kSecReturnData: True, Security.kSecMatchLimit: Security.kSecMatchLimitOne}
    status, found = Security.SecItemCopyMatching(_named(target) | question, None)
    return bytes(found).decode(errors="ignore") if status == Security.errSecSuccess and found is not None else ""
