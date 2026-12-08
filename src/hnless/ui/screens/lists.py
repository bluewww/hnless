# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Screens with a list of stories or comments: feeds, search results, profiles."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from textual import on, work
from textual.app import ComposeResult
from textual.worker import Worker

from hnless.models import Feed, Item
from hnless.ui.screens.base import ItemScreen
from hnless.ui.widgets.bars import TitleBar
from hnless.ui.widgets.item_list import ItemList
from hnless.ui.widgets.virtual_list import VirtualList

LOAD_AHEAD = 5
"""Load the next page when the cursor is this close to the end."""


class ItemListScreen(ItemScreen[None]):
    """Shared code: open with `<CR>`, hide with `x`, load more near the end."""

    KEY_CONTEXTS: ClassVar[tuple[str, ...]] = ("list", "item", "navigation", "global")

    def compose_body(self) -> ComposeResult:
        app = self.hn_app
        yield ItemList(app.services.history, app.state, id="items")

    @property
    def items(self) -> ItemList:
        return self.query_one(ItemList)

    def current_item(self) -> Item | None:
        return self.items.current

    def refresh_item(self, item_id: int) -> None:
        for index, item in enumerate(self.items.entries):
            if item.id == item_id:
                self.items.invalidate(index)

    @property
    def has_more(self) -> bool:
        return False

    def load_more(self) -> Worker[None] | None:
        """Load the next page. Subclasses run this as an exclusive worker."""
        return None

    @on(VirtualList.CursorMoved)
    def _maybe_load_more(self, event: VirtualList.CursorMoved) -> None:
        if self.has_more and event.index >= len(self.items.entries) - LOAD_AHEAD:
            self.load_more()

    @on(VirtualList.Selected)
    def _double_clicked(self) -> None:
        self.action_open()

    def action_open(self) -> None:
        item = self.current_item()
        if item is None:
            return
        if item.is_comment:
            self.hn_app.open_item(item.id)
        else:
            self.hn_app.open_thread(item)

    @work(group="item-action")
    async def action_hide(self) -> None:
        item = self.current_item()
        if item is None or not await self.hn_app.ensure_login():
            return
        with self.working("Hiding…"):
            await self.hn_app.services.web.hide(item.id)
            entries = [entry for entry in self.items.entries if entry.id != item.id]
            self.items.set_entries(entries)
            self.message(f"Hid “{item.display_title}”")


@dataclass
class FeedState:
    ids: list[int] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    cursor: int = 0


class FeedScreen(ItemListScreen):
    """The front page and the other story lists, as tabs."""

    KEY_CONTEXTS = ("tabs", "list", "item", "navigation", "global")
    FEEDS: ClassVar[tuple[Feed, ...]] = tuple(Feed)

    def __init__(self, feed: Feed = Feed.TOP) -> None:
        super().__init__()
        self.feed = feed
        self._feeds: dict[Feed, FeedState] = {}

    def mode_label(self) -> str:
        return self.feed.label.upper()

    def make_title_bar(self) -> TitleBar:
        title_bar = TitleBar(tabs=[feed.label for feed in self.FEEDS])
        title_bar.active_tab = self.FEEDS.index(self.feed)
        return title_bar

    def on_mount(self) -> None:
        self.load()

    @property
    def state(self) -> FeedState:
        return self._feeds.setdefault(self.feed, FeedState())

    @property
    def has_more(self) -> bool:
        return len(self.state.items) < len(self.state.ids)

    def position_text(self) -> str:
        position = self.items.nav_position()
        total = len(self.state.ids)
        return f"{position} of {total}" if position and total > len(self.state.items) else position

    @work(exclusive=True, group="feed")
    async def load(self, *, fresh: bool = False) -> None:
        feed, state = self.feed, self.state
        client = self.hn_app.services.client
        self.items.loading = not state.items
        try:
            with self.working(f"Loading {feed.label.lower()} stories…"):
                ids = await client.feed_ids(feed)
                count = max(self.hn_app.config.page_size, len(state.items) if fresh else 0)
                items = await client.items(ids[:count], fresh=fresh)
                state.ids, state.items = ids, items
                if feed is self.feed:
                    self.items.set_entries(items, cursor=state.cursor if fresh else 0)
                    if fresh:
                        self.message(f"Reloaded {feed.label.lower()} stories")
        finally:
            self.items.loading = False
        self.update_position()

    @work(exclusive=True, group="feed-more")
    async def load_more(self) -> None:
        feed, state = self.feed, self.state
        start = len(state.items)
        batch = state.ids[start : start + self.hn_app.config.page_size]
        with self.working("Loading more…"):
            items = await self.hn_app.services.client.items(batch)
            if feed is self.feed and len(state.items) == start:
                state.items.extend(items)
                self.items.extend(items)
        self.update_position()

    def switch_feed(self, feed: Feed) -> None:
        if feed is self.feed:
            return
        self.state.cursor = self.items.cursor
        self.feed = feed
        self.query_one(TitleBar).active_tab = self.FEEDS.index(feed)
        if (status := self.status) is not None:
            status.mode = self.mode_label()
        self.workers.cancel_group(self, "feed-more")
        if self.state.items:
            self.items.set_entries(self.state.items, cursor=self.state.cursor)
            self.update_position()
        else:
            self.items.set_entries([])
            self.load()

    @on(TitleBar.TabClicked)
    def _tab_clicked(self, event: TitleBar.TabClicked) -> None:
        self.switch_feed(self.FEEDS[event.index])

    def action_next_tab(self, count: int | None = None) -> None:
        index = self.FEEDS.index(self.feed)
        target = count - 1 if count else (index + 1) % len(self.FEEDS)
        self.switch_feed(self.FEEDS[max(0, min(target, len(self.FEEDS) - 1))])

    def action_prev_tab(self, count: int | None = None) -> None:
        index = self.FEEDS.index(self.feed)
        self.switch_feed(self.FEEDS[(index - (count or 1)) % len(self.FEEDS)])

    def action_refresh(self) -> None:
        self.state.cursor = self.items.cursor
        self.load(fresh=True)
