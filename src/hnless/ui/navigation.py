# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""The link between vim motions and the widgets they move in."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

ScreenEdge = Literal["top", "middle", "bottom"]


@dataclass(frozen=True, slots=True)
class Matcher:
    """What `/`, `n`, `N` and `*` search for."""

    description: str
    pattern: re.Pattern[str] | None = None
    predicate: Callable[[str], bool] | None = None

    @classmethod
    def from_search(cls, text: str) -> Matcher:
        """Compile a `/` search with vim's smartcase. A bad regex is matched as plain text."""
        flags = 0 if any(char.isupper() for char in text) else re.IGNORECASE
        try:
            pattern = re.compile(text, flags)
        except re.error:
            pattern = re.compile(re.escape(text), flags)
        return cls(text, pattern)

    def matches(self, text: str) -> bool:
        if self.predicate is not None:
            return self.predicate(text)
        return self.pattern is not None and self.pattern.search(text) is not None


@dataclass(frozen=True, slots=True)
class SearchHit:
    index: int
    wrapped: bool


class Navigable(Protocol):
    """Something vim motions can move in: lists, threads, the reader."""

    def nav_move(self, delta: int) -> None: ...
    def nav_goto(self, index: int | None) -> None: ...
    def nav_page(self, fraction: float) -> None: ...
    def nav_scroll(self, lines: int) -> None: ...
    def nav_align(self, edge: ScreenEdge) -> None: ...
    def nav_screen(self, edge: ScreenEdge) -> None: ...
    def nav_search(self, matcher: Matcher, *, forward: bool) -> SearchHit | None: ...
    def nav_position(self) -> str: ...
    def set_highlight(self, matcher: Matcher | None) -> None: ...
