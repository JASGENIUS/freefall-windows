"""The Windows "who may replace this file" rule, on plain data (runs on any OS)."""

import sys
from pathlib import Path

import pytest

from freefall_win import trust_win as trust

ME = "S-1-5-21-1-2-3-1001"
OTHER_USER = "S-1-5-21-1-2-3-1003"
EVERYONE = "S-1-1-0"
USERS = "S-1-5-32-545"
ALL_APP_PACKAGES = "S-1-15-2-1"
CAPABILITY = "S-1-15-3-600613-1-3-1145470112"
TRUSTED = trust.TRUSTED_SIDS | {ME}

FULL = 0x1F01FF
READ_EXECUTE = 0x1200A9
ALLOW, DENY = trust.ACCESS_ALLOWED_ACE_TYPE, 1


def ace(sid: str, mask: int, ace_type: int = ALLOW, flags: int = 0) -> tuple[int, int, int, str]:
    return (ace_type, flags, mask, sid)


def test_owned_by_me_and_writable_only_by_trusted_principals_is_safe():
    aces = [ace(ME, FULL), ace(trust.SYSTEM_SID, FULL), ace(trust.ADMINISTRATORS_SID, FULL)]
    assert trust.aces_are_safe(ME, aces, TRUSTED)


def test_read_and_execute_for_another_user_is_safe():
    assert trust.aces_are_safe(ME, [ace(ME, FULL), ace(OTHER_USER, READ_EXECUTE)], TRUSTED)


@pytest.mark.parametrize("sid", [OTHER_USER, EVERYONE, USERS, ALL_APP_PACKAGES])
def test_write_access_for_anyone_else_is_refused(sid):
    assert not trust.aces_are_safe(ME, [ace(ME, FULL), ace(sid, FULL)], TRUSTED)


@pytest.mark.parametrize(
    "mask",
    [
        trust.FILE_WRITE_DATA,
        trust.FILE_APPEND_DATA,
        trust.DELETE,
        trust.WRITE_DAC,
        trust.WRITE_OWNER,
        trust.GENERIC_ALL,
    ],
)
def test_each_changing_right_alone_is_enough_to_refuse(mask):
    assert not trust.aces_are_safe(ME, [ace(USERS, READ_EXECUTE | mask)], TRUSTED)


def test_an_owner_who_is_not_trusted_is_refused():
    assert not trust.aces_are_safe(OTHER_USER, [ace(ME, FULL)], TRUSTED)


def test_a_missing_access_list_is_refused():
    assert not trust.aces_are_safe(ME, None, TRUSTED)


def test_an_inherit_only_entry_does_not_apply_to_the_object_itself():
    assert trust.aces_are_safe(ME, [ace(USERS, FULL, flags=trust.INHERIT_ONLY_ACE)], TRUSTED)


def test_a_deny_entry_never_grants_anything():
    assert trust.aces_are_safe(ME, [ace(USERS, FULL, ace_type=DENY)], TRUSTED)


def test_an_app_container_capability_with_write_access_is_refused_unless_the_caller_allows_it():
    aces = [ace(ME, FULL), ace(CAPABILITY, FULL)]

    assert not trust.aces_are_safe(ME, aces, TRUSTED)
    assert trust.aces_are_safe(ME, aces, TRUSTED, allow_capabilities=True)


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Authenticode is a Windows API")


@windows_only
def test_a_file_with_no_signature_has_no_signer(tmp_path):
    unsigned = tmp_path / "tool.exe"
    unsigned.write_bytes(b"MZ" + b"\0" * 512)

    assert trust.signer_name(unsigned) is None
    assert trust.signer_name(tmp_path / "missing.exe") is None
    assert not trust.signed_by(unsigned, frozenset({"OpenAI OpCo, LLC"}))


@windows_only
def test_a_signed_program_names_its_signer_and_a_changed_copy_does_not(tmp_path):
    signed = Path(sys.base_prefix) / "python.exe"
    name = trust.signer_name(signed)
    if name is None:
        pytest.skip("this Python build is not code-signed")
    changed = tmp_path / "python.exe"
    data = bytearray(signed.read_bytes())
    data[len(data) // 2] ^= 0xFF
    changed.write_bytes(data)

    assert trust.signed_by(signed, frozenset({name}))
    assert not trust.signed_by(signed, frozenset({"Somebody Else"}))
    assert trust.signer_name(changed) is None
