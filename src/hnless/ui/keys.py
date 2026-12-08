# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Send Textual key events through the vim KeySequencer."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import ClassVar, Protocol

from textual import events
from textual.timer import Timer

from hnless.keymap import NOP, Keymap, KeyResult, KeySequencer, Status, key_from_textual


class KeyTarget(Protocol):
    """A screen that has key contexts and runs actions."""

    KEY_CONTEXTS: ClassVar[tuple[str, ...]]

    def show_pending(self, keys: str) -> None: ...
    async def run_vim_action(self, action: str, count: int | None) -> None: ...
    def set_timer(self, delay: float, callback: Callable[[], object]) -> Timer: ...


class KeyDispatcher:
    """Only one per app. Like vim, there is one pending command at a time."""

    def __init__(self, keymap: Keymap, timeoutlen: float) -> None:
        self.keymap = keymap
        self.timeoutlen = timeoutlen
        self._sequencer = KeySequencer(keymap)
        self._timer: Timer | None = None

    def reset(self) -> None:
        self._stop_timer()
        self._sequencer.reset()

    async def handle(self, target: KeyTarget, event: events.Key) -> bool:
        """Handle a key press. Returns True if the key was used."""
        token = key_from_textual(event.key, event.character)
        if token is None:
            return False
        self._stop_timer()
        return await self._apply(target, self._sequencer.feed(token, target.KEY_CONTEXTS))

    async def _apply(self, target: KeyTarget, result: KeyResult) -> bool:
        target.show_pending(self._sequencer.pending)
        if result.status is Status.PENDING:
            if self.timeoutlen > 0:
                self._timer = target.set_timer(self.timeoutlen, partial(self._timeout, target))
            return True
        if result.status is Status.MATCHED:
            if result.action is not None and result.action != NOP:
                await target.run_vim_action(result.action, result.count)
            return True
        return result.status is Status.CANCELLED or result.consumed

    async def _timeout(self, target: KeyTarget) -> None:
        self._timer = None
        await self._apply(target, self._sequencer.timeout(target.KEY_CONTEXTS))

    def _stop_timer(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
