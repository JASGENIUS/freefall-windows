"""Who may replace a file or folder, on Windows.

Upstream's check reads the POSIX owner and mode bits. Windows has neither, so
this reads the security descriptor: the owner must be this user or
a system principal, and the access list must give nobody else a right that
changes the object. A path that cannot be read counts as not trusted.

pywin32 only, which upstream already pins on Windows.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Principals that can already act as the system. A path they may write to is as
# trusted as one only this user may write to.
SYSTEM_SID = "S-1-5-18"
ADMINISTRATORS_SID = "S-1-5-32-544"
TRUSTED_INSTALLER_SID = "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"
TRUSTED_SIDS = frozenset({SYSTEM_SID, ADMINISTRATORS_SID, TRUSTED_INSTALLER_SID})

# Rights that let a principal change or replace the object, or rewrite who may.
FILE_WRITE_DATA = 0x0002  # on a folder: add a file
FILE_APPEND_DATA = 0x0004  # on a folder: add a subfolder
FILE_WRITE_EA = 0x0010
FILE_DELETE_CHILD = 0x0040
DELETE = 0x0001_0000
WRITE_DAC = 0x0004_0000
WRITE_OWNER = 0x0008_0000
GENERIC_ALL = 0x1000_0000
GENERIC_WRITE = 0x4000_0000
CHANGE_MASK = (
    FILE_WRITE_DATA
    | FILE_APPEND_DATA
    | FILE_WRITE_EA
    | FILE_DELETE_CHILD
    | DELETE
    | WRITE_DAC
    | WRITE_OWNER
    | GENERIC_ALL
    | GENERIC_WRITE
)

ACCESS_ALLOWED_ACE_TYPE = 0
ACCESS_ALLOWED_OBJECT_ACE_TYPE = 5
ALLOW_ACE_TYPES = frozenset({ACCESS_ALLOWED_ACE_TYPE, ACCESS_ALLOWED_OBJECT_ACE_TYPE})
INHERIT_ONLY_ACE = 0x08  # applies to children, not to this object

# App-container capability SIDs. The Codex desktop app grants its own sandbox
# capability write access to its install folder, so a strict reading refuses
# the one install most people have. A caller may ask for these entries to be
# skipped (`allow_capabilities`), and must then prove the program some other
# way: codex_win.py requires the publisher's code signature. Package SIDs
# (S-1-15-2-*, which include "all application packages") are never skipped.
CAPABILITY_SID_PREFIX = "S-1-15-3-"


def available() -> bool:
    """True when this is Windows and the security API can be loaded."""
    if sys.platform != "win32":
        return False
    try:
        import win32security  # noqa: F401
    except ImportError:
        return False
    return True


def current_user_sid() -> str | None:
    """This process's user as a SID string, or None when it cannot be read."""
    try:
        import win32api
        import win32security

        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
        sid, _attributes = win32security.GetTokenInformation(token, win32security.TokenUser)
        return win32security.ConvertSidToStringSid(sid)
    except Exception:  # noqa: BLE001 - pywin32 raises its own error type; any failure means "unknown"
        return None


def aces_are_safe(
    owner: str,
    aces: list[tuple[int, int, int, str]] | None,
    trusted: frozenset[str],
    *,
    allow_capabilities: bool = False,
) -> bool:
    """The rule itself, on plain data so it can be tested anywhere.

    `aces` is (type, flags, mask, sid) per entry, or None for a missing access
    list, which Windows reads as "everyone may do anything"."""
    if owner not in trusted or aces is None:
        return False
    for ace_type, flags, mask, sid in aces:
        if ace_type not in ALLOW_ACE_TYPES or flags & INHERIT_ONLY_ACE:
            continue
        if allow_capabilities and sid.startswith(CAPABILITY_SID_PREFIX):
            continue
        if mask & CHANGE_MASK and sid not in trusted:
            return False
    return True


def safe_owner(path: Path, *, allow_capabilities: bool = False) -> bool:
    """Owned by this user or the system, and changeable by nobody else.

    With `allow_capabilities`, write access held by an app-container capability
    is not counted: see CAPABILITY_SID_PREFIX for what the caller then owes."""
    if not available():
        return False
    user = current_user_sid()
    if user is None:
        return False
    try:
        import win32security

        descriptor = win32security.GetNamedSecurityInfo(
            str(path),
            win32security.SE_FILE_OBJECT,
            win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION,
        )
        owner = win32security.ConvertSidToStringSid(descriptor.GetSecurityDescriptorOwner())
        dacl = descriptor.GetSecurityDescriptorDacl()
        aces = None
        if dacl is not None:
            aces = []
            for i in range(dacl.GetAceCount()):
                ace = dacl.GetAce(i)
                (ace_type, flags), mask, sid = ace[0], ace[1], ace[-1]
                aces.append((ace_type, flags, mask, win32security.ConvertSidToStringSid(sid)))
    except Exception:  # noqa: BLE001 - unreadable descriptor: not trusted
        return False
    return aces_are_safe(owner, aces, TRUSTED_SIDS | {user}, allow_capabilities=allow_capabilities)


# ---------------------------------------------------------------- code signatures
WTD_UI_NONE = 2
WTD_REVOKE_NONE = 0
WTD_CHOICE_FILE = 1
WTD_STATEACTION_VERIFY = 1
WTD_STATEACTION_CLOSE = 2
WTD_CACHE_ONLY_URL_RETRIEVAL = 0x1000  # never go to the network to check
CERT_NAME_SIMPLE_DISPLAY_TYPE = 4
MAX_NAME_CHARS = 256


def signer_name(path: Path) -> str | None:
    """Who signed this program, when Windows accepts the signature as valid for
    the file as it is now and chained to a trusted root. Else None.

    The name comes from the same verification that accepted the signature, so
    it is the signer that was checked and not a second reading of the file."""
    if sys.platform != "win32":
        return None
    try:
        return _verified_signer(str(path))
    except (OSError, ValueError, AttributeError):
        return None


def signed_by(path: Path, publishers: frozenset[str]) -> bool:
    return signer_name(path) in publishers


def _verified_signer(path: str) -> str | None:
    import ctypes
    from ctypes import wintypes

    class Guid(ctypes.Structure):
        _fields_ = (
            ("a", wintypes.DWORD),
            ("b", wintypes.WORD),
            ("c", wintypes.WORD),
            ("d", ctypes.c_ubyte * 8),
        )

    class FileInfo(ctypes.Structure):
        _fields_ = (
            ("size", wintypes.DWORD),
            ("path", wintypes.LPCWSTR),
            ("file", wintypes.HANDLE),
            ("subject", ctypes.c_void_p),
        )

    class TrustData(ctypes.Structure):
        _fields_ = (
            ("size", wintypes.DWORD),
            ("policy_data", ctypes.c_void_p),
            ("sip_data", ctypes.c_void_p),
            ("ui_choice", wintypes.DWORD),
            ("revocation", wintypes.DWORD),
            ("union_choice", wintypes.DWORD),
            ("file", ctypes.POINTER(FileInfo)),
            ("state_action", wintypes.DWORD),
            ("state", wintypes.HANDLE),
            ("url", wintypes.LPCWSTR),
            ("flags", wintypes.DWORD),
            ("ui_context", wintypes.DWORD),
            ("signature_settings", ctypes.c_void_p),
        )

    class ProviderCert(ctypes.Structure):  # CRYPT_PROVIDER_CERT, first fields
        _fields_ = (("size", wintypes.DWORD), ("cert", ctypes.c_void_p))

    class ProviderSigner(ctypes.Structure):  # CRYPT_PROVIDER_SGNR, first fields
        _fields_ = (
            ("size", wintypes.DWORD),
            ("verify_as_of", wintypes.FILETIME),
            ("chain_count", wintypes.DWORD),
            ("chain", ctypes.POINTER(ProviderCert)),
        )

    wintrust = ctypes.WinDLL("wintrust", use_last_error=True)
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    wintrust.WinVerifyTrust.argtypes = (wintypes.HWND, ctypes.POINTER(Guid), ctypes.POINTER(TrustData))
    wintrust.WinVerifyTrust.restype = wintypes.LONG
    wintrust.WTHelperProvDataFromStateData.argtypes = (wintypes.HANDLE,)
    wintrust.WTHelperProvDataFromStateData.restype = ctypes.c_void_p
    wintrust.WTHelperGetProvSignerFromChain.argtypes = (ctypes.c_void_p, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    wintrust.WTHelperGetProvSignerFromChain.restype = ctypes.POINTER(ProviderSigner)
    crypt32.CertGetNameStringW.argtypes = (
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPWSTR,
        wintypes.DWORD,
    )
    crypt32.CertGetNameStringW.restype = wintypes.DWORD

    # WINTRUST_ACTION_GENERIC_VERIFY_V2: the Authenticode policy.
    action = Guid(0x00AAC56B, 0xCD44, 0x11D0, (ctypes.c_ubyte * 8)(0x8C, 0xC2, 0x00, 0xC0, 0x4F, 0xC2, 0x95, 0xEE))
    info = FileInfo(ctypes.sizeof(FileInfo), path, None, None)
    data = TrustData(size=ctypes.sizeof(TrustData))
    data.ui_choice, data.revocation, data.union_choice = WTD_UI_NONE, WTD_REVOKE_NONE, WTD_CHOICE_FILE
    data.file = ctypes.pointer(info)
    data.state_action, data.flags = WTD_STATEACTION_VERIFY, WTD_CACHE_ONLY_URL_RETRIEVAL
    try:
        if wintrust.WinVerifyTrust(None, ctypes.byref(action), ctypes.byref(data)) != 0:
            return None
        provider = wintrust.WTHelperProvDataFromStateData(data.state)
        signer = wintrust.WTHelperGetProvSignerFromChain(provider, 0, False, 0) if provider else None
        if not signer or not signer.contents.chain_count or not signer.contents.chain:
            return None
        name = ctypes.create_unicode_buffer(MAX_NAME_CHARS)
        crypt32.CertGetNameStringW(
            signer.contents.chain[0].cert, CERT_NAME_SIMPLE_DISPLAY_TYPE, 0, None, name, MAX_NAME_CHARS
        )
        return name.value or None
    finally:
        data.state_action = WTD_STATEACTION_CLOSE
        wintrust.WinVerifyTrust(None, ctypes.byref(action), ctypes.byref(data))
