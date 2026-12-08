# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Full text search with the Algolia HN Search API."""

from __future__ import annotations

from typing import ClassVar

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widget import Widget
from textual.widgets import Input

from hnless.models import SearchPage
from hnless.search import SearchQuery, SearchSyntaxError
from hnless.ui.screens.lists import ItemListScreen
from hnless.ui.widgets.bars import TitleBar, TrackingInput

PLACEHOLDER = "Search HN, like: rust async author:pg type:comment sort:date points>100 after:30d"


class SearchScreen(ItemListScreen):
    KEY_CONTEXTS = ("search", "list", "item", "navigation", "global")
    MODE = "SEARCH"
    BINDINGS: ClassVar = [Binding("escape", "leave_query", "Results", show=False)]

    def __init__(self, query: str = "") -> None:
        super().__init__()
        self._initial = query
        self._query: SearchQuery | None = None
        self._page: SearchPage | None = None

    def make_title_bar(self) -> TitleBar:
        return TitleBar(title="Search")

    def compose_body(self) -> ComposeResult:
        yield TrackingInput(self._initial, placeholder=PLACEHOLDER, id="query")
        yield from super().compose_body()

    @property
    def query_input(self) -> Input:
        return self.query_one("#query", Input)

    def on_mount(self) -> None:
        self.items.empty_text = "Type a query and press Enter. Esc returns to the results."
        if self._initial:
            self.run_search(self._initial)

    def initial_focus(self) -> Widget:
        return self.items if self._initial else self.query_input

    @property
    def has_more(self) -> bool:
        return self._page is not None and self._page.has_more

    def position_text(self) -> str:
        position = self.items.nav_position()
        if self._page is None or not position:
            return position
        return f"{position} of {self._page.total:,}"

    @on(Input.Submitted, "#query")
    def _submitted(self, event: Input.Submitted) -> None:
        if event.value.strip():
            self.run_search(event.value)
            self.items.focus()

    def action_leave_query(self) -> None:
        self.items.focus()

    def action_edit_query(self) -> None:
        self.query_input.focus()
        self.query_input.cursor_position = len(self.query_input.value)

    def action_search_hn(self) -> None:
        self.action_edit_query()

    @work(exclusive=True, group="search")
    async def run_search(self, raw: str) -> None:
        try:
            query = SearchQuery.parse(raw)
        except SearchSyntaxError as error:
            self.message(str(error), "error")
            return
        self.query_input.value = raw
        self.items.loading = True
        try:
            with self.working("Searching…"):
                page = await self.hn_app.services.client.search(query)
                self._query, self._page = query, page
                self.items.set_entries(page.items, cursor=0)
                self.items.empty_text = f"No results for {query.describe()}"
                self.message(f"{page.total:,} results · {query.describe()}")
        finally:
            self.items.loading = False
        self.update_position()

    @work(exclusive=True, group="search-more")
    async def load_more(self) -> None:
        query, page = self._query, self._page
        if query is None or page is None:
            return
        with self.working("Loading more…"):
            next_page = await self.hn_app.services.client.search(query, page=page.page + 1)
            if self._query is query:
                self._page = next_page
                self.items.extend(next_page.items)
        self.update_position()

    def action_refresh(self) -> None:
        if self.query_input.value.strip():
            self.run_search(self.query_input.value)
