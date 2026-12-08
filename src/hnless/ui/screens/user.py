# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""A user's profile, with submissions, comments and favorites as tabs."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.widgets import Static

from hnless.api import HNError
from hnless.models import Item, User
from hnless.search import SearchQuery, SortOrder
from hnless.text import html_to_rich
from hnless.ui.screens.lists import ItemListScreen
from hnless.ui.widgets.bars import TitleBar


@dataclass
class TabState:
    items: list[Item] = field(default_factory=list)
    page: int = 0
    has_more: bool = False
    loaded: bool = False
    cursor: int = 0


class UserScreen(ItemListScreen):
    KEY_CONTEXTS = ("tabs", "list", "item", "navigation", "global")
    MODE = "USER"
    TABS: ClassVar[tuple[str, ...]] = ("Submissions", "Comments", "Favorites")

    def __init__(self, username: str) -> None:
        super().__init__()
        self.username = username
        self.tab = 0
        self._tabs = [TabState() for _ in self.TABS]

    def make_title_bar(self) -> TitleBar:
        return TitleBar(tabs=[f"{self.username}: {self.TABS[0]}", *self.TABS[1:]])

    def compose_body(self) -> ComposeResult:
        yield Static("", id="profile")
        yield from super().compose_body()

    def on_mount(self) -> None:
        self.items.empty_text = ""
        self.load_profile()
        self.load_tab()

    @property
    def state(self) -> TabState:
        return self._tabs[self.tab]

    @property
    def has_more(self) -> bool:
        return self.state.has_more

    @work(group="profile")
    async def load_profile(self) -> None:
        with self.working("Loading profile…"):
            user = await self.hn_app.services.client.user(self.username)
            if user is None:
                raise HNError(f"No such user: {self.username}")
            self.query_one("#profile", Static).update(self._render_profile(user))

    def _render_profile(self, user: User) -> Text:
        palette = self.items.palette
        created = datetime.fromtimestamp(user.created, tz=UTC)
        joined = f"{created:%B} {created.day}, {created.year}"
        text = Text()
        text.append(user.id, style=palette.op)
        text.append(f"  {user.karma:,} karma  ·  joined {joined}", style=palette.meta)
        if user.about:
            text.append("\n")
            text.append_text(html_to_rich(user.about).text)
        return text

    async def _fetch(self, tab: int, page: int) -> tuple[list[Item], bool]:
        services = self.hn_app.services
        if tab == 2:
            ids, more = await services.web.favorites(self.username, page=page + 1)
            return await services.client.items(ids), more
        kind = "story" if tab == 0 else "comment"
        query = SearchQuery(type_tag=kind, author=self.username, sort=SortOrder.DATE)
        result = await services.client.search(query, page=page)
        return list(result.items), result.has_more

    @work(exclusive=True, group="user-tab")
    async def load_tab(self, *, fresh: bool = False) -> None:
        tab, state = self.tab, self.state
        if state.loaded and not fresh:
            self.items.set_entries(state.items, cursor=state.cursor)
            self._update_empty_text()
            return
        self.items.set_entries([])
        self.items.loading = True
        try:
            with self.working(f"Loading {self.TABS[tab].lower()}…"):
                items, more = await self._fetch(tab, 0)
                self._tabs[tab] = TabState(items, 0, more, loaded=True)
                if tab == self.tab:
                    self.items.set_entries(items, cursor=0)
        finally:
            self.items.loading = False
            self._update_empty_text()

    def _update_empty_text(self) -> None:
        self.items.empty_text = f"No {self.TABS[self.tab].lower()} yet."

    @work(exclusive=True, group="user-more")
    async def load_more(self) -> None:
        tab, state = self.tab, self.state
        with self.working("Loading more…"):
            items, more = await self._fetch(tab, state.page + 1)
            state.page += 1
            state.has_more = more
            state.items.extend(items)
            if tab == self.tab:
                self.items.extend(items)

    def _switch(self, tab: int) -> None:
        if tab == self.tab:
            return
        self.state.cursor = self.items.cursor
        self.tab = tab
        self.query_one(TitleBar).active_tab = tab
        self.workers.cancel_group(self, "user-more")
        self.load_tab()

    @on(TitleBar.TabClicked)
    def _tab_clicked(self, event: TitleBar.TabClicked) -> None:
        self._switch(event.index)

    def action_next_tab(self, count: int | None = None) -> None:
        target = count - 1 if count else (self.tab + 1) % len(self.TABS)
        self._switch(max(0, min(target, len(self.TABS) - 1)))

    def action_prev_tab(self, count: int | None = None) -> None:
        self._switch((self.tab - (count or 1)) % len(self.TABS))

    def action_refresh(self) -> None:
        self.load_profile()
        self.load_tab(fresh=True)
