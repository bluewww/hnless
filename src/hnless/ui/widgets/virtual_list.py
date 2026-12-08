# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""A virtual list: entries of any height, with vim motions.

Only the visible lines are drawn (Textual's line API), and each entry is
rendered once per width and cached. This keeps threads with thousands of
comments fast. The list implements the Navigable protocol that the vim
motions use.

In pager mode (the reader and the help screen) there is no cursor.
Motions scroll line by line like `less`, and a search highlights the
entry it finds.
"""

from __future__ import annotations

import bisect
import itertools
from collections.abc import Hashable, Iterable, Sequence
from typing import Any, ClassVar, Generic, TypeVar

from rich.console import RenderableType
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual import events
from textual.geometry import Region, Size
from textual.message import Message
from textual.reactive import reactive
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.theme import Theme

from hnless.cache import MISSING, TTLCache
from hnless.ui.navigation import Matcher, ScreenEdge, SearchHit
from hnless.ui.theme import Palette

EntryT = TypeVar("EntryT")


class VirtualList(ScrollView, Generic[EntryT], can_focus=True):
    DEFAULT_CSS = """
    VirtualList {
        height: 1fr;
        background: $background;
        overflow-x: hidden;
        overflow-y: auto;
        scrollbar-gutter: stable;
        scrollbar-size-vertical: 1;
        padding: 0 0 0 1;
    }
    VirtualList > .virtual-list--cursor {
        background: $primary 14%;
    }
    VirtualList:focus > .virtual-list--cursor {
        background: $primary 22%;
    }
    VirtualList > .virtual-list--match {
        background: $warning 55%;
        color: $background;
    }
    VirtualList > .virtual-list--empty {
        color: $text-muted;
        text-style: italic;
    }
    """
    COMPONENT_CLASSES: ClassVar[set[str]] = {
        "virtual-list--cursor",
        "virtual-list--match",
        "virtual-list--empty",
    }

    PAGER: ClassVar[bool] = False
    """Scroll like a pager instead of moving a cursor."""

    cursor: reactive[int] = reactive(0, init=False)
    empty_text: reactive[str] = reactive("Nothing here.")

    class CursorMoved(Message):
        def __init__(self, virtual_list: VirtualList[Any], index: int) -> None:
            super().__init__()
            self.virtual_list = virtual_list
            self.index = index

        @property
        def control(self) -> VirtualList[Any]:
            return self.virtual_list

    class Selected(CursorMoved):
        """An entry was double-clicked."""

    def __init__(self, *, name: str | None = None, id: str | None = None) -> None:
        super().__init__(name=name, id=id)
        self._entries: list[EntryT] = []
        self._heights: list[int] = []
        self._starts: list[int] = [0]
        self._layout_width = 0
        self._strip_cache: TTLCache[tuple[Hashable, int], list[Strip]] = TTLCache(
            4096, ttl=float("inf")
        )
        self._layout_strips: dict[int, list[Strip]] = {}
        """Strips per entry index for the current layout (avoids recomputing keys)."""
        self._cursor_strips: tuple[list[Strip], Style, list[Strip]] | None = None
        self._base_style = Style()
        self._cursor_style = Style()
        self._lenient_scroll = False
        self._show_cursor = not self.PAGER
        self._palette: Palette | None = None
        self.highlight: Matcher | None = None

    @property
    def palette(self) -> Palette:
        """Rich styles for the current theme."""
        if self._palette is None:
            self._palette = Palette.from_variables(self.app.get_css_variables())
        return self._palette

    def render_entry(self, entry: EntryT, index: int) -> RenderableType:
        return Text(str(entry))

    def entry_key(self, entry: EntryT, index: int) -> Hashable:
        """Cache key for an entry's rendering. Include any state that changes it."""
        return (id(entry), index)

    def entry_text(self, entry: EntryT) -> str:
        """Plain text that searches look at."""
        return str(entry)

    def gutter_width(self, entry: EntryT) -> int:
        """Number of leading cells the cursor does not highlight (the thread indent)."""
        return 0

    def mark_matches(self, text: Text) -> Text:
        """Highlight the current search pattern in `text`."""
        if self.highlight is None or self.highlight.pattern is None:
            return text
        text = text.copy()
        text.highlight_regex(
            self.highlight.pattern, style=self.get_component_rich_style("virtual-list--match")
        )
        return text

    @property
    def entries(self) -> Sequence[EntryT]:
        return self._entries

    @property
    def current(self) -> EntryT | None:
        if not self._entries:
            return None
        return self._entries[self.current_index]

    @property
    def current_index(self) -> int:
        if self.PAGER and not self._show_cursor:
            return self._index_at_line(round(self.scroll_y))
        return self.cursor

    def set_entries(self, entries: Iterable[EntryT], *, cursor: int | None = None) -> None:
        self._entries = list(entries)
        self.invalidate()
        target = self.cursor if cursor is None else cursor
        self.set_reactive(VirtualList.cursor, self._clamp(target))
        self._cursor_changed()

    def extend(self, entries: Iterable[EntryT]) -> None:
        self._entries.extend(entries)
        self.refresh()

    def invalidate(self, start: int = 0, *, clear_cache: bool = False) -> None:
        """Measure entries again from `start` on, after their state changed."""
        if clear_cache:
            self._strip_cache.clear()
        for index in [i for i in self._layout_strips if i >= start]:
            del self._layout_strips[index]
        del self._heights[start:]
        self._starts = self._starts[: start + 1]
        self.refresh()

    def set_highlight(self, matcher: Matcher | None) -> None:
        self.highlight = matcher
        if matcher is None and self.PAGER:
            self._show_cursor = False
        self.invalidate(clear_cache=True)

    def on_mount(self) -> None:
        self.app.theme_changed_signal.subscribe(self, self._on_theme_changed)

    def _on_theme_changed(self, theme: Theme) -> None:
        self._palette = None
        self.invalidate(clear_cache=True)

    def on_resize(self, event: events.Resize) -> None:
        self.refresh()
        self.call_after_refresh(self._ensure_visible)

    def _render_strips(self, index: int, width: int) -> list[Strip]:
        if width == self._layout_width and (strips := self._layout_strips.get(index)):
            return strips
        entry = self._entries[index]
        key = (self.entry_key(entry, index), width)
        if (cached := self._strip_cache.get(key)) is not MISSING:
            self._layout_strips[index] = cached
            return cached
        console = self.app.console
        options = console.options.update_width(width).update(highlight=False, height=None)
        lines = console.render_lines(self.render_entry(entry, index), options, pad=True)
        strips = [Strip(line, width) for line in lines] or [Strip.blank(width)]
        self._strip_cache.set(key, strips)
        self._layout_strips[index] = strips
        return strips

    def _update_layout(self) -> None:
        width = self.scrollable_content_region.width
        if width <= 0:
            return
        if width != self._layout_width:
            first_layout = self._layout_width == 0
            self._layout_width = width
            self._layout_strips.clear()
            del self._heights[:]
            if first_layout:
                self.call_after_refresh(self._ensure_visible)
        if len(self._heights) == len(self._entries) and len(self._starts) == len(self._heights) + 1:
            return
        for index in range(len(self._heights), len(self._entries)):
            self._heights.append(len(self._render_strips(index, width)))
        self._starts = list(itertools.accumulate(self._heights, initial=0))
        self.virtual_size = Size(width, self._starts[-1])

    @property
    def total_lines(self) -> int:
        self._update_layout()
        return self._starts[-1]

    @property
    def _viewport_height(self) -> int:
        return max(1, self.scrollable_content_region.height)

    def _index_at_line(self, line: int) -> int:
        self._update_layout()
        if not self._entries:
            return 0
        return self._clamp(bisect.bisect_right(self._starts, max(0, line)) - 1)

    def _span(self, index: int) -> tuple[int, int]:
        self._update_layout()
        if not self._entries or index >= len(self._heights):
            return 0, 0
        return self._starts[index], self._heights[index]

    def _clamp(self, index: int) -> int:
        return max(0, min(index, len(self._entries) - 1)) if self._entries else 0

    def render_lines(self, crop: Region) -> list[Strip]:
        self._update_layout()
        # Look these up once per redraw, not once per line.
        self._base_style = self.rich_style
        self._cursor_style = self.get_component_rich_style("virtual-list--cursor")
        return super().render_lines(crop)

    def render_line(self, y: int) -> Strip:
        width = self.scrollable_content_region.width
        base = self._base_style
        line = round(self.scroll_y) + y
        if not self._entries:
            if y == 0 and self.empty_text and not self.loading:
                style = self.get_component_rich_style("virtual-list--empty")
                strip = Strip([Segment(self.empty_text, style)])
                return strip.extend_cell_length(width).apply_style(base)
            return Strip.blank(width, base)
        if line >= self._starts[-1]:
            return Strip.blank(width, base)
        index = self._index_at_line(line)
        start, _ = self._span(index)
        strips = self._render_strips(index, width)
        offset = line - start
        if index == self.cursor and self._show_cursor:
            strips = self._highlighted(index, strips)
        strip = strips[offset] if offset < len(strips) else Strip.blank(width)
        return strip.apply_style(base)

    def _highlighted(self, index: int, strips: list[Strip]) -> list[Strip]:
        """The cursor entry's lines with the cursor style, except the gutter. Cached."""
        style = self._cursor_style
        cached = self._cursor_strips
        if cached is not None and cached[0] is strips and cached[1] == style:
            return cached[2]
        gutter = min(self.gutter_width(self._entries[index]), self._layout_width)
        highlighted = [
            Strip.join([strip.crop(0, gutter), strip.crop(gutter).apply_style(style)])
            if gutter
            else strip.apply_style(style)
            for strip in strips
        ]
        self._cursor_strips = (strips, style, highlighted)
        return highlighted

    def validate_cursor(self, value: int) -> int:
        return self._clamp(value)

    def watch_cursor(self) -> None:
        self._cursor_changed()

    def _cursor_changed(self) -> None:
        self._ensure_visible(lenient=self._lenient_scroll)
        self._lenient_scroll = False
        self.refresh()
        self.post_message(self.CursorMoved(self, self.cursor))

    def _move_cursor(self, index: int, *, lenient: bool = False) -> None:
        self._lenient_scroll = lenient
        if self._clamp(index) == self.cursor:
            self._cursor_changed()
        else:
            self.cursor = index

    def _ensure_visible(self, lenient: bool = False) -> None:
        """Scroll so the first line of the cursor entry is visible.

        With `lenient`, it is enough that any part of the entry is visible. Page
        motions use this, so they can scroll through one very tall comment.
        """
        if self.PAGER and not self._show_cursor:
            return
        start, height = self._span(self.cursor)
        top, viewport = round(self.scroll_y), self._viewport_height
        end = start + height
        if lenient and start < top + viewport and end > top:
            return
        if start < top:
            self._scroll_to_line(start)
        elif end > top + viewport:
            self._scroll_to_line(min(start, end - viewport))

    def _scroll_to_line(self, y: float) -> None:
        self.scroll_to(y=max(0, min(y, self.max_scroll_y)), animate=False, immediate=True)

    def nav_move(self, delta: int) -> None:
        if self.PAGER:
            self.nav_scroll(delta)
        else:
            self._move_cursor(self.cursor + delta)

    def nav_goto(self, index: int | None) -> None:
        """Go to entry `index` (a line number in pager mode). None means the end."""
        if self.PAGER:
            self._scroll_to_line(self.max_scroll_y if index is None else index)
        else:
            self._move_cursor(len(self._entries) - 1 if index is None else index)

    def nav_page(self, fraction: float) -> None:
        """Scroll by part of a screen and move the cursor with it (`<C-d>`)."""
        lines = int(self._viewport_height * fraction) or (1 if fraction > 0 else -1)
        if self.PAGER or not self._entries:
            self.nav_scroll(lines)
            return
        top = round(self.scroll_y)
        start, _ = self._span(self.cursor)
        self._scroll_to_line(top + lines)
        target = self._index_at_line(max(0, min(start + lines, self.total_lines - 1)))
        if target == self.cursor and round(self.scroll_y) == top:
            target = self.cursor + (1 if lines > 0 else -1)
        self._move_cursor(target, lenient=True)

    def nav_scroll(self, lines: int) -> None:
        """Scroll the view and keep the cursor on screen (`<C-e>`, `<C-y>`)."""
        self._scroll_to_line(round(self.scroll_y) + lines)
        if self.PAGER or not self._entries:
            return
        top = round(self.scroll_y)
        bottom = top + self._viewport_height - 1
        start, height = self._span(self.cursor)
        if start + height - 1 < top:
            self._move_cursor(self._index_at_line(top), lenient=True)
        elif start > bottom:
            self._move_cursor(self._index_at_line(bottom), lenient=True)

    def nav_align(self, edge: ScreenEdge) -> None:
        """Scroll so the cursor is at the top, middle or bottom (`zt`, `zz`, `zb`)."""
        start, height = self._span(self.current_index)
        viewport = self._viewport_height
        if edge == "top":
            self._scroll_to_line(start)
        elif edge == "middle":
            self._scroll_to_line(start - (viewport - min(height, viewport)) // 2)
        else:
            self._scroll_to_line(start + height - viewport)

    def nav_screen(self, edge: ScreenEdge) -> None:
        """Move the cursor to the top, middle or bottom of the screen (`H`, `M`, `L`)."""
        if self.PAGER or not self._entries:
            return
        top = round(self.scroll_y)
        viewport = self._viewport_height
        if edge == "top":
            index = self._index_at_line(top)
            if self._span(index)[0] < top and index + 1 < len(self._entries):
                index += 1
        elif edge == "middle":
            index = self._index_at_line(top + viewport // 2)
        else:
            index = self._index_at_line(min(top + viewport - 1, self.total_lines - 1))
        self._move_cursor(index, lenient=True)

    def nav_search(self, matcher: Matcher, *, forward: bool) -> SearchHit | None:
        count = len(self._entries)
        start = self.current_index
        for offset in range(1, count + 1):
            raw = start + offset if forward else start - offset
            index = raw % count
            if matcher.matches(self.entry_text(self._entries[index])):
                self.jump_to(index)
                return SearchHit(index, wrapped=raw >= count or raw < 0)
        return None

    def jump_to(self, index: int) -> None:
        """Move the cursor to `index`. In pager mode, scroll it to the top."""
        if self.PAGER:
            self._show_cursor = True
            self.set_reactive(VirtualList.cursor, self._clamp(index))
            self._scroll_to_line(self._span(self.cursor)[0])
            self.refresh()
        else:
            self._move_cursor(index)

    def nav_position(self) -> str:
        if self.PAGER:
            if self.max_scroll_y <= 0:
                return "All"
            if self.scroll_y <= 0:
                return "Top"
            if self.scroll_y >= self.max_scroll_y:
                return "Bot"
            return f"{round(100 * self.scroll_y / self.max_scroll_y)}%"
        if not self._entries:
            return ""
        return f"{self.cursor + 1}/{len(self._entries)}"

    def on_click(self, event: events.Click) -> None:
        offset = event.get_content_offset(self)
        if offset is None or not self._entries or self.PAGER:
            return
        line = round(self.scroll_y) + offset.y
        if line >= self.total_lines:
            return
        self._move_cursor(self._index_at_line(line))
        if event.chain >= 2:
            self.post_message(self.Selected(self, self.cursor))
