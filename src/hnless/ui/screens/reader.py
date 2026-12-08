# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Read the linked article in the terminal."""

from __future__ import annotations

from collections.abc import Hashable

from rich.console import RenderableType
from rich.markdown import Markdown
from rich.padding import Padding
from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal

from hnless.api import HNError
from hnless.models import Item
from hnless.reader import fetch_article
from hnless.ui.screens.base import ItemScreen
from hnless.ui.screens.thread import ThreadScreen
from hnless.ui.widgets.bars import TitleBar
from hnless.ui.widgets.renderables import Trimmed
from hnless.ui.widgets.virtual_list import VirtualList


def split_markdown(markdown: str) -> list[str]:
    """Split Markdown into blocks at blank lines. Fenced code stays in one block."""
    blocks: list[str] = []
    current: list[str] = []
    fenced = False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if not fenced and not line.strip():
            if current:
                blocks.append("\n".join(current))
                current = []
        else:
            current.append(line)
    if current:
        blocks.append("\n".join(current))
    return blocks


class ReaderView(VirtualList[str]):
    PAGER = True

    def entry_key(self, entry: str, index: int) -> Hashable:
        return (entry, index == self.cursor and self.highlight is not None)

    def entry_text(self, entry: str) -> str:
        return entry

    def render_entry(self, entry: str, index: int) -> RenderableType:
        return Padding(Trimmed(Markdown(entry, hyperlinks=True)), (0, 1, 1, 1))


class ReaderScreen(ItemScreen[None]):
    KEY_CONTEXTS = ("reader", "item", "navigation", "global")
    MODE = "READER"

    def __init__(self, story: Item) -> None:
        super().__init__()
        self.story = story

    def make_title_bar(self) -> TitleBar:
        return TitleBar(title=self.story.display_title)

    def compose_body(self) -> ComposeResult:
        with Horizontal(id="reader-frame"):
            yield ReaderView()

    @property
    def view(self) -> ReaderView:
        return self.query_one(ReaderView)

    def on_mount(self) -> None:
        self.view.empty_text = ""
        self.load()

    @work(exclusive=True, group="article")
    async def load(self) -> None:
        url = self.story.url
        if url is None:
            return
        self.view.loading = True
        try:
            article = await fetch_article(self.hn_app.services.http, url)
        except HNError as error:
            self.view.empty_text = f"{error}. Press o to open it in your browser."
            self.message(str(error), "error")
            return
        finally:
            self.view.loading = False
        blocks = split_markdown(article.markdown)
        if article.title and not (blocks and blocks[0].startswith("#")):
            blocks.insert(0, f"# {article.title}")
        self.view.set_entries(blocks)
        self.message(article.url)
        self.update_position()

    def current_item(self) -> Item | None:
        return self.story

    def action_read_article(self) -> None:
        self.message("Already reading it")

    def action_refresh(self) -> None:
        self.load()

    def action_open_thread(self) -> None:
        below = self.app.screen_stack[-2] if len(self.app.screen_stack) > 1 else None
        if isinstance(below, ThreadScreen) and below.thread.story.id == self.story.id:
            self.app.pop_screen()
        else:
            self.app.push_screen(ThreadScreen(self.story))
