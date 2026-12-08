# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Lists of stories and comments: feeds, search results, user pages."""

from __future__ import annotations

from collections.abc import Hashable

from rich.console import RenderableType
from rich.table import Table
from rich.text import Text

from hnless.history import History
from hnless.models import Item, ItemType
from hnless.text import html_to_plain, plural, time_ago, truncate
from hnless.ui.state import UIState
from hnless.ui.widgets.virtual_list import VirtualList


class ItemList(VirtualList[Item]):
    """Two lines per row, like the HN front page:

    1. Rust 2.0 released (blog.example.com)
       512 points by steve 2 hours ago | 41 comments (+3 new)
    """

    def __init__(self, history: History, state: UIState, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self._history = history
        self._state = state

    @property
    def _rank_width(self) -> int:
        return len(str(len(self.entries))) + 1

    def _new_comments(self, item: Item) -> int:
        visit = self._history.get(item.id)
        return max(0, item.comment_count - visit.comment_count) if visit else 0

    def entry_key(self, entry: Item, index: int) -> Hashable:
        return (
            entry,
            index,
            self._rank_width,
            entry.id in self._history,
            self._new_comments(entry),
            self._state.votes.get(entry.id),
            entry.id in self._state.favorites,
        )

    def entry_text(self, entry: Item) -> str:
        if entry.is_comment:
            return f"{entry.by}\n{html_to_plain(entry.text)}"
        return f"{entry.display_title} {entry.domain or ''} {entry.by}"

    def render_entry(self, entry: Item, index: int) -> RenderableType:
        grid = Table.grid(padding=(0, 1), expand=True)
        grid.add_column(justify="right", width=self._rank_width, no_wrap=True)
        grid.add_column(ratio=1)
        body = self._comment_row(entry) if entry.is_comment else self._story_row(entry)
        grid.add_row(Text(f"{index + 1}.", style=self.palette.meta), body)
        return grid

    def _story_row(self, item: Item) -> Text:
        palette = self.palette
        read = item.id in self._history
        title = Text(item.display_title, style=palette.title_read if read else palette.title)
        if item.domain:
            title.append(f" ({item.domain})", style=palette.meta)
        meta = Text(style=palette.meta)
        vote = self._state.votes.get(item.id)
        if vote:
            meta.append("▲ " if vote == "up" else "▼ ", style=palette.accent)
        if item.type is not ItemType.JOB:
            meta.append(f"{plural(item.score, 'point')} by {item.by} ")
        meta.append(time_ago(item.time))
        if item.type is not ItemType.JOB:
            meta.append(f" | {plural(item.comment_count, 'comment')}")
        if new := self._new_comments(item):
            meta.append(f" (+{new} new)", style=palette.new)
        if item.id in self._state.favorites:
            meta.append(" ★", style=palette.accent)
        return self.mark_matches(Text.assemble(title, "\n", meta))

    def _comment_row(self, item: Item) -> Text:
        palette = self.palette
        head = Text()
        head.append(item.by or "[deleted]", style=palette.author)
        head.append(f" {time_ago(item.time)}", style=palette.meta)
        if item.story_title:
            head.append(" on: ", style=palette.meta)
            head.append(item.story_title, style=palette.title)
        body = Text(truncate(html_to_plain(item.text), 280))
        return self.mark_matches(Text.assemble(head, "\n", body))
