"""The phone as a walkie-talkie: what is said into it, and what it gets to see.

One part of the Controller, like speech_control.py: it shares the controller's windows, settings and state, and runs
on the interface thread. What a phone says goes the way of what is said with the shortcut held.
"""

from __future__ import annotations

import logging
from collections import deque

from PySide6.QtCore import QTimer

from . import phone_link, phone_server, voice
from .phone_link import LinkState, PhoneLink
from .ui.hud import Card
from .words import COMPUTER

log = logging.getLogger("freefall_win")

MAX_CARD_CHARS = 4000
TALK_LIMIT_MS = 75_000  # a phone that went away while the button was held must not keep the microphone here shut
WAITING = 3  # sentences that wait for the one before them to become text
FIRST_REQUEST = f"Type your first request on the {COMPUTER}. Freefall has a question to ask before it starts."


class PhoneControl:
    def _set_up_phone(self) -> None:
        self.board = phone_server.Board()
        self.phone = PhoneLink(self.board, self.phoned.emit, self.phone_link_changed.emit)
        self._phone_talking = False  # its button is held
        self._phone_said: deque[bytes] = deque(maxlen=WAITING)
        self._phone_talk = 0  # the last sentence from the phone that was sent to become text
        self._phone_limit = QTimer(self)
        self._phone_limit.setSingleShot(True)
        self._phone_limit.setInterval(TALK_LIMIT_MS)
        self._phone_limit.timeout.connect(lambda: self._set_phone_talking(False))
        self.phoned.connect(self._on_phone)
        self.phone_link_changed.connect(self._on_phone_link)
        self.hud.says.connect(self._show_on_phone)
        self.window.phone.switched.connect(lambda on: self._apply(self.settings.with_(phone=on)))
        self.window.phone.is_here = lambda: self.phone.phone_is_here
        self._show_on_phone(Card())

    def _set_phone(self) -> None:
        """Open or close the way for the phone, as the settings say."""
        if self.settings.phone:
            log.info("phone: on")
            self.phone.open(self.settings.phone_port)
        else:
            log.info("phone: off")
            self._set_phone_talking(False)
            self._phone_said.clear()
            self._hearing.discard(self._phone_talk)
            self.phone.shut()

    def _on_phone_link(self, state: LinkState) -> None:
        if self._closing:
            return
        if state.phase == phone_link.OPEN and state.port != self.settings.phone_port and self.settings.phone:
            self._apply(self.settings.with_(phone_port=state.port))  # the same place next time
        self.window.phone.show_link(state)

    def _show_on_phone(self, card: Card) -> None:
        self.board.put({name: value[:MAX_CARD_CHARS] for name, value in card.as_dict().items()})

    # ------------------------------------------------------------- what it sends
    def _on_phone(self, what: str, payload: object) -> None:
        if self._closing or not self.settings.phone:
            return  # it was on its way while the switch was turned
        match what:
            case phone_server.TALKING:
                self._set_phone_talking(bool(payload))
            case phone_server.SOUND:
                self._set_phone_talking(False)
                self._phone_said.append(payload)
                self._next_from_phone()
            case phone_server.STOP:
                self.stop()
            case phone_server.ANSWER:
                self.hud.answer(*payload)

    def _set_phone_talking(self, talking: bool) -> None:
        """While the phone is talked into, always listening here would hear the same words and do them twice."""
        self._phone_talking = talking
        if talking:
            voice.wake(self.settings.speech_model)
            self._speech_used()
        if talking:
            self._phone_limit.start()
        else:
            self._phone_limit.stop()
        self.listener.pause(talking or self.recorder.recording)

    def _next_from_phone(self) -> None:
        """Turn the next sentence into text, once the one before it is through and nobody talks at the PC."""
        if not self._phone_said or self._talking or self.hud.asking:
            return
        pcm = self._phone_said.popleft()
        problem = voice.speech_problem(self.settings.speech_model)
        if problem:
            self._back_from_talking(problem)
        elif self.settings.planner not in self.settings.accepted_planners:
            self._notice(FIRST_REQUEST, tone="wait", label="Heard you")
        elif not voice.long_enough(pcm):
            self._back_from_talking("Hold the button while you talk.")
        else:
            log.info("phone: %.1f s of speech", len(pcm) / voice.BYTES_PER_SAMPLE / voice.RATE_HZ)
            self.hud.set_screen(self._screen_rect())
            self._phone_talk = self._to_text(pcm)
