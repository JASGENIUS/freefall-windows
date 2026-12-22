import json

import pytest

from freefall_win import protocol


def test_encode_then_decode_round_trips_type_session_and_data():
    text = protocol.encode("input.text.append", "s1", 1.23456789, 7, {"text": "hi"})

    event = protocol.decode(text)

    assert (event.type, event.session, event.data) == ("input.text.append", "s1", {"text": "hi"})
    assert json.loads(text)["id"] == "a_00000007"


@pytest.mark.parametrize("bad", ["not json", "[]", '{"data": {}}', '{"type": "say", "data": []}'])
def test_decode_rejects_malformed_envelopes(bad):
    with pytest.raises(ValueError):
        protocol.decode(bad)


def test_media_frame_has_the_thirteen_byte_header_then_the_payload():
    frame = protocol.media(protocol.MEDIA_SCREEN_FRAME, 2.5, 9, b"jpeg")

    assert protocol.MEDIA_HEADER.unpack_from(frame) == (1, 2.5, 9)
    assert frame[protocol.MEDIA_HEADER.size :] == b"jpeg"


def test_brain_proof_is_accepted_only_for_the_same_token_and_nonce():
    token, nonce = protocol.new_owner_token(), protocol.new_nonce()
    answer = protocol.owner_proof(token, protocol.OWNER_BRAIN_ROLE, nonce)

    assert protocol.brain_proved_owner(token, nonce, answer)
    assert not protocol.brain_proved_owner(token, protocol.new_nonce(), answer)
    assert not protocol.brain_proved_owner(protocol.new_owner_token(), nonce, answer)
    assert not protocol.brain_proved_owner(token, nonce, None)


def test_the_apps_own_proof_cannot_stand_in_for_the_brains():
    token, nonce = protocol.new_owner_token(), protocol.new_nonce()

    assert not protocol.brain_proved_owner(token, nonce, protocol.owner_proof(token, protocol.OWNER_APP_ROLE, nonce))


def create(**changes):
    args = {
        "client": "t",
        "mode": protocol.MODE_DRY_RUN,
        "displays": [],
        "owner_token": "k" * 64,
        "nonce": "n" * 48,
        "drive_consent": False,
    }
    return protocol.session_create(**(args | changes))


def test_session_create_without_consent_offers_dry_run_only():
    data = create()

    assert data["modes"] == ["dry-run"] and data["drive_consent"] is False and data["confirmations"] is True


def test_session_create_refuses_drive_without_consent():
    with pytest.raises(ValueError):
        create(mode=protocol.MODE_DRIVE)


def test_session_create_with_consent_offers_drive_and_proves_ownership():
    data = create(mode=protocol.MODE_DRIVE, drive_consent=True)

    assert data["mode"] == "drive" and "drive" in data["modes"]
    assert data["owner_proof"] == protocol.owner_proof("k" * 64, protocol.OWNER_APP_ROLE, "n" * 48)
    assert "owner_token" not in data


def test_session_create_rejects_an_unknown_mode():
    with pytest.raises(ValueError):
        create(mode="background")


def test_display_payload_matches_the_protocol_fields():
    display = protocol.DisplayInfo(2, 1920.0, 1080.0, 1.0, (-1920.0, 136.0))

    assert display.payload() == {
        "id": 2,
        "width_pt": 1920.0,
        "height_pt": 1080.0,
        "scale": 1.0,
        "origin": [-1920.0, 136.0],
    }


def test_command_result_marks_an_error_as_not_ok():
    ok = protocol.command_result("c1", 1.0, error=None, via="hid-events")
    failed = protocol.command_result("c2", 1.0, error="stale_target", via="hid-events")

    assert ok["ok"] is True and "error" not in ok
    assert failed["ok"] is False and failed["error"] == "stale_target"


def test_session_create_can_ask_the_brain_to_stop_confirming():
    assert create(confirmations=False)["confirmations"] is False
