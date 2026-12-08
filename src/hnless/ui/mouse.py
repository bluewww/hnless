# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""The back and forward buttons on the side of a mouse.

Terminals that report these buttons send them in SGR mouse mode as button
codes 128 and 129, which X11 calls buttons 8 and 9. Textual's parser only
looks at the low two bits of the code, so it reports them as a left and a
middle click. `patch_parser` makes it report buttons 8 to 11 as they are.
"""

from __future__ import annotations

import re

from textual import events
from textual._xterm_parser import XTermParser
from textual.message import Message

BACK_BUTTON = 8
FORWARD_BUTTON = 9

_SGR_BUTTONS = re.compile(r"\x1b\[<(\d+);")
_original_parse = XTermParser.parse_mouse_code


def _parse_mouse_code(self: XTermParser, code: str) -> Message | None:
    event = _original_parse(self, code)
    if isinstance(event, events.MouseEvent) and (match := _SGR_BUTTONS.match(code)):
        buttons = int(match[1])
        if buttons & 128 and not buttons & 64:  # 64 is the scroll wheel
            event.button = 8 + (buttons & 3)
    return event


def patch_parser() -> None:
    """Make Textual report mouse buttons 8 to 11. Calling it again does nothing."""
    XTermParser.parse_mouse_code = _parse_mouse_code  # type: ignore[method-assign]
