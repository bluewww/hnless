# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""A story and its comment tree, with folds like vim."""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass

from rich.console import Group, RenderableType
from rich.padding import Padding
from rich.rule import Rule
from rich.style import Style
from rich.text import Text
from textual.theme import Theme

from hnless.models import CommentNode, Item
from hnless.text import RichBody, TextStyles, html_to_plain, html_to_rich, plural, time_ago
from hnless.thread import Thread
from hnless.ui.navigation import Matcher, SearchHit
from hnless.ui.state import UIState
from hnless.ui.widgets.renderables import Gutter
from hnless.ui.widgets.virtual_list import VirtualList

MAX_INDENT = 12
"""Deeper replies are not indented more, so narrow terminals stay readable."""


@dataclass(frozen=True, slots=True)
class StoryHeader:
    story: Item
    poll: tuple[Item, ...] = ()


Entry = StoryHeader | CommentNode


class CommentView(VirtualList[Entry]):
    def __init__(self, thread: Thread, state: UIState, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self.thread = thread
        self.header = StoryHeader(thread.story)
        self.new_since: float | None = None
        """Comments posted after this time are marked as new."""
        self._state = state
        self._bodies: dict[int, RichBody] = {}
        self.empty_text = ""

    def body(self, item: Item) -> RichBody:
        if (body := self._bodies.get(item.id)) is None:
            styles = TextStyles(link=self.palette.link, quote=Style(italic=True, dim=True))
            body = self._bodies[item.id] = html_to_rich(item.text, styles)
        return body

    def rebuild(self, *, focus: Entry | None = None) -> None:
        """Rebuild the visible entries after folding or loading. Keeps the cursor."""
        current = focus if focus is not None else self.current
        entries: list[Entry] = [self.header, *self.thread.visible()]
        if isinstance(current, StoryHeader) or current is None:
            index = 0
        else:
            index = next((i for i, e in enumerate(entries) if e is current), self.cursor)
        self.set_entries(entries, cursor=index)

    def set_header(self, header: StoryHeader) -> None:
        self.header = header
        self._bodies.pop(header.story.id, None)
        self.rebuild()

    def is_new(self, node: CommentNode) -> bool:
        return self.new_since is not None and node.item.time > self.new_since

    def _on_theme_changed(self, theme: Theme) -> None:
        self._bodies.clear()  # link colors come from the theme
        super()._on_theme_changed(theme)

    def entry_key(self, entry: Entry, index: int) -> Hashable:
        if isinstance(entry, StoryHeader):
            story = entry.story.id
            return (entry, self._state.votes.get(story), story in self._state.favorites)
        return (
            "comment",
            entry.id,
            entry.collapsed,
            entry.descendant_count() if entry.collapsed else 0,
            self._state.votes.get(entry.id),
            self.is_new(entry),
        )

    def entry_text(self, entry: Entry) -> str:
        if isinstance(entry, StoryHeader):
            story = entry.story
            return f"{story.display_title}\n{html_to_plain(story.text)}"
        return f"{entry.item.by}\n{self.body(entry.item).plain}"

    def gutter_width(self, entry: Entry) -> int:
        if isinstance(entry, StoryHeader):
            return 0
        return min(entry.depth, MAX_INDENT) * 2

    def render_entry(self, entry: Entry, index: int) -> RenderableType:
        if isinstance(entry, StoryHeader):
            return self._render_header(entry)
        return self._render_comment(entry)

    def _render_header(self, header: StoryHeader) -> RenderableType:
        palette = self.palette
        story = header.story
        parts: list[str | Text] = [Text(story.display_title, style=palette.title)]
        if story.url:
            parts += ["\n", Text(story.url, style=palette.link + Style(link=story.url))]
        meta = Text(style=palette.meta)
        if vote := self._state.votes.get(story.id):
            meta.append("▲ " if vote == "up" else "▼ ", style=palette.accent)
        meta.append(f"{plural(story.score, 'point')} by ")
        meta.append(story.by or "?", style=palette.op)
        meta.append(f" {time_ago(story.time)} | {plural(story.comment_count, 'comment')}")
        if story.id in self._state.favorites:
            meta.append(" ★", style=palette.accent)
        parts += ["\n", meta]
        if story.text:
            parts += ["\n\n", self.body(story).text]
        for option in header.poll:
            parts += ["\n", Text(f"  • {html_to_plain(option.text)}  ")]
            parts.append(Text(plural(option.score, "point"), style=palette.meta))
        text = self.mark_matches(Text.assemble(*parts))
        return Group(text, Rule(style=palette.meta))

    def _render_comment(self, node: CommentNode) -> RenderableType:
        palette = self.palette
        item = node.item
        head = Text()
        is_op = item.by is not None and item.by == self.thread.story.by
        head.append(item.by or "[deleted]", style=palette.op if is_op else palette.author)
        if is_op:
            head.append(" (OP)", style=palette.op)
        head.append(f"  {time_ago(item.time)}", style=palette.meta)
        if vote := self._state.votes.get(item.id):
            head.append("  ▲" if vote == "up" else "  ▼", style=palette.accent)
        if self.is_new(node):
            head.append("  new", style=palette.new)
        parts: list[str | Text] = [head]
        if node.collapsed:
            hidden = node.descendant_count()
            head.append(f"  [+{hidden} {'reply' if hidden == 1 else 'replies'}]", palette.meta)
        elif item.deleted:
            parts += ["\n", Text("[deleted]", style="dim italic")]
        elif item.dead and not item.text:
            parts += ["\n", Text("[dead]", style="dim italic")]
        else:
            body = self.body(item).text
            if item.dead:
                body = body.copy()
                body.stylize("dim")
            parts += ["\n", body]
        text = self.mark_matches(Text.assemble(*parts))
        depth = min(node.depth, MAX_INDENT)
        return Gutter(Padding(text, (0, 0, 1, 0)), depth, palette.gutters)

    def nav_search(self, matcher: Matcher, *, forward: bool) -> SearchHit | None:
        """Search all comments, and open the fold around a match (like vim's foldopen)."""
        nodes = list(self.thread.nodes())
        if not nodes:
            return super().nav_search(matcher, forward=forward)
        current = self.current
        start = nodes.index(current) if isinstance(current, CommentNode) else -1
        count = len(nodes)
        for offset in range(1, count + 1):
            raw = start + offset if forward else start - offset
            node = nodes[raw % count]
            if matcher.matches(self.entry_text(node)):
                self.thread.reveal(node)
                self.rebuild(focus=node)
                return SearchHit(self.cursor, wrapped=raw >= count or raw < 0)
        return None
