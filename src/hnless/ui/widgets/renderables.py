# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Custom Rich renderables."""

from __future__ import annotations

from collections.abc import Sequence

from rich.console import Console, ConsoleOptions, RenderableType, RenderResult
from rich.measure import Measurement
from rich.segment import Segment
from rich.style import Style


class Gutter:
    """Indent a renderable with one colored line per depth.

    Every wrapped line gets the lines too, so long comments stay attached to
    their thread:

        │ │ steve  2 hours ago
        │ │ A long reply that wraps onto
        │ │ several lines
    """

    def __init__(
        self, renderable: RenderableType, depth: int, colors: Sequence[Style], char: str = "│"
    ) -> None:
        self.renderable = renderable
        self.depth = depth
        self.colors = colors or (Style(),)
        self.char = char

    @property
    def width(self) -> int:
        return self.depth * 2

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        if self.depth <= 0:
            yield self.renderable
            return
        inner_width = max(1, options.max_width - self.width)
        lines = console.render_lines(self.renderable, options.update_width(inner_width), pad=True)
        prefix = [
            Segment(f"{self.char} ", self.colors[level % len(self.colors)])
            for level in range(self.depth)
        ]
        newline = Segment.line()
        for line in lines:
            yield from prefix
            yield from line
            yield newline

    def __rich_measure__(self, console: Console, options: ConsoleOptions) -> Measurement:
        inner = Measurement.get(console, options, self.renderable)
        return Measurement(inner.minimum + self.width, inner.maximum + self.width)


class Trimmed:
    """Remove blank lines around a renderable. Rich's Markdown adds some.

    Lines with a background color, like the padding of code blocks, are kept.
    """

    def __init__(self, renderable: RenderableType) -> None:
        self.renderable = renderable

    @staticmethod
    def _is_blank(line: list[Segment]) -> bool:
        return all(
            not segment.text.strip() and not (segment.style and segment.style.bgcolor)
            for segment in line
        )

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        lines = console.render_lines(self.renderable, options, pad=False)
        start, end = 0, len(lines)
        while start < end and self._is_blank(lines[start]):
            start += 1
        while end > start and self._is_blank(lines[end - 1]):
            end -= 1
        newline = Segment.line()
        for line in lines[start:end]:
            yield from line
            yield newline

    def __rich_measure__(self, console: Console, options: ConsoleOptions) -> Measurement:
        return Measurement.get(console, options, self.renderable)
