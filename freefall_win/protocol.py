"""The wire format of the Freefall v1 protocol, as plain functions.

One WebSocket per session. Text frames are JSON envelopes
`{type, id, session, ts, data}`; binary frames are media with a 13-byte header.
The contract lives in the Freefall repo: protocol/freefall-protocol.v1.json.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import struct
from dataclasses import dataclass
from typing import Any

from .words import IS_MAC

MEDIA_HEADER = struct.Struct(">BdI")  # kind, ts (seconds), seq
MEDIA_SCREEN_FRAME = 1
MEDIA_AUDIO_IN = 2
AUDIO_RATE_HZ = 24_000

MODE_DRY_RUN = "dry-run"
MODE_DRIVE = "drive"
MODES = (MODE_DRY_RUN, MODE_DRIVE)

# The two sides of the owner handshake sign different labels, so one side's
# proof cannot be replayed as the other's (freefall/server/__init__.py).
OWNER_APP_ROLE = b"freefall owner app\n"
OWNER_BRAIN_ROLE = b"freefall owner brain\n"
OWNER_TOKEN_BYTES = 32
OWNER_NONCE_BYTES = 24


@dataclass(frozen=True)
class DisplayInfo:
    """One display as session.create describes it."""

    id: int
    width: float
    height: float
    scale: float
    origin: tuple[float, float]

    def payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "width_pt": self.width,
            "height_pt": self.height,
            "scale": self.scale,
            "origin": [self.origin[0], self.origin[1]],
        }


@dataclass(frozen=True)
class Envelope:
    """A decoded text frame from the brain."""

    type: str
    data: dict[str, Any]
    session: str | None = None


def new_owner_token() -> str:
    return secrets.token_hex(OWNER_TOKEN_BYTES)


def new_nonce() -> str:
    return secrets.token_hex(OWNER_NONCE_BYTES)


def owner_proof(token: str, role: bytes, nonce: str) -> str:
    return hmac.new(token.encode(), role + nonce.encode(), hashlib.sha256).hexdigest()


def brain_proved_owner(token: str, nonce: str, answer: object) -> bool:
    """True when `answer` is the brain's proof that it holds our token."""
    if not isinstance(answer, str):
        return False
    expected = owner_proof(token, OWNER_BRAIN_ROLE, nonce)
    return hmac.compare_digest(answer.encode(), expected.encode())


def encode(kind: str, session: str | None, ts: float, serial: int, data: dict[str, Any]) -> str:
    """One JSON envelope, ready to send as a text frame."""
    return json.dumps({"type": kind, "id": f"a_{serial:08d}", "session": session, "ts": round(ts, 4), "data": data})


def decode(text: str) -> Envelope:
    """Parse a text frame from the brain. Raises ValueError on a malformed one."""
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("not JSON") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("type"), str):
        raise ValueError("envelope without a type")  # noqa: TRY004 - one error type for any malformed frame
    data = raw.get("data")
    if not isinstance(data, dict):
        raise ValueError("envelope without data")  # noqa: TRY004 - one error type for any malformed frame
    session = raw.get("session")
    return Envelope(raw["type"], data, session if isinstance(session, str) else None)


def media(kind: int, ts: float, seq: int, payload: bytes) -> bytes:
    """A binary media frame: the 13-byte header, then the payload."""
    return MEDIA_HEADER.pack(kind, ts, seq) + payload


def session_create(
    *,
    client: str,
    mode: str,
    displays: list[DisplayInfo],
    owner_token: str | None,
    nonce: str | None,
    drive_consent: bool,
    confirmations: bool = True,
) -> dict[str, Any]:
    """The first event of a session.

    Drive (real mouse and keyboard) is offered only with `drive_consent`, and
    the brain grants it only to the app that proves the owner token. The same
    goes for `confirmations=False`: the safety gate then stops asking before
    steps it finds risky (closing an app or window still asks, and what it
    refuses outright stays refused).
    """
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode}")
    if mode == MODE_DRIVE and not drive_consent:
        raise ValueError("drive needs the user's consent")
    data: dict[str, Any] = {
        "client": client,
        "platform": "macos" if IS_MAC else "windows",
        "mode": mode,
        "modes": [MODE_DRY_RUN, MODE_DRIVE] if drive_consent else [MODE_DRY_RUN],
        "input_backend": "cgevent" if IS_MAC else "sendinput",
        "displays": [d.payload() for d in displays],
        "capture": "screen",
        "capabilities": [],
        "drive_consent": drive_consent,
        "confirmations": confirmations,
    }
    if owner_token and nonce:
        data["owner_nonce"] = nonce
        data["owner_proof"] = owner_proof(owner_token, OWNER_APP_ROLE, nonce)
    return data


def command_result(cmd_id: str, at: float, *, error: str | None, via: str) -> dict[str, Any]:
    """One entry of computer.command.results."""
    result: dict[str, Any] = {"cmd_id": cmd_id, "ok": error is None, "at": round(at, 4), "observed": {"via": via}}
    if error is not None:
        result["error"] = error[:300]
    return result
