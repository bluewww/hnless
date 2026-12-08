# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Base screens: vim keys, motions, search, messages and item actions."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING, ClassVar, TypeVar, cast

from textual import events, on, work
from textual.app import ComposeResult
from textual.css.query import NoMatches
from textual.screen import ModalScreen, Screen
from textual.widget import Widget
from textual.widgets import Input, TextArea

from hnless.api import HNError
from hnless.models import Item, ItemType
from hnless.text import html_to_rich, truncate
from hnless.ui.commands import CommandSuggester, run_command
from hnless.ui.navigation import Matcher, Navigable
from hnless.ui.state import Vote
from hnless.ui.widgets.bars import CommandLine, Severity, StatusLine, TitleBar, TrackingInput
from hnless.ui.widgets.virtual_list import VirtualList

if TYPE_CHECKING:
    from hnless.ui.app import HackerNewsApp

ResultT = TypeVar("ResultT")


def _takes_count(handler: Callable[..., object]) -> bool:
    try:
        return "count" in inspect.signature(handler).parameters
    except (TypeError, ValueError):
        return False


class Activity:
    """A background job, shown with a spinner in the status line."""

    def __init__(self, label: str, on_change: Callable[[], None]) -> None:
        self.label = label
        self._on_change = on_change

    def update(self, label: str) -> None:
        self.label = label
        self._on_change()


class VimScreen(Screen[ResultT]):
    """A screen that uses the vim keymap.

    Subclasses set KEY_CONTEXTS and MODE and implement `compose_body`.
    Motions move through the main widget, which is the first VirtualList.
    """

    KEY_CONTEXTS: ClassVar[tuple[str, ...]] = ("navigation", "global")
    MODE: ClassVar[str] = ""

    def __init__(self) -> None:
        super().__init__()
        self.search: Matcher | None = None
        self.search_forward = True
        self._busy: list[Activity] = []

    @property
    def hn_app(self) -> HackerNewsApp:
        return cast("HackerNewsApp", self.app)

    def compose(self) -> ComposeResult:
        yield self.make_title_bar()
        yield from self.compose_body()
        yield StatusLine(self.mode_label())
        yield CommandLine()

    def mode_label(self) -> str:
        """Text at the left of the status line, like the mode in vim."""
        return self.MODE

    def make_title_bar(self) -> TitleBar:
        return TitleBar()

    def compose_body(self) -> ComposeResult:
        yield from ()

    @property
    def nav(self) -> Navigable:
        return self.query_one(VirtualList)

    @property
    def main_widget(self) -> Widget:
        return self.query_one(VirtualList)

    @property
    def status(self) -> StatusLine | None:
        try:
            return self.query_one(StatusLine)
        except NoMatches:
            return None

    def on_mount(self) -> None:
        # Textual calls on_mount of every class in the MRO, subclasses first.
        # So subclasses set the focus with initial_focus() instead.
        self.watch(self.hn_app, "user", self._user_changed)
        if not isinstance(self, ModalScreen):
            self.hn_app.forget_forward()  # a new page, so nothing to go forward to
        self.initial_focus().focus()

    def initial_focus(self) -> Widget:
        return self.main_widget

    def _user_changed(self, user: str | None) -> None:
        with suppress(NoMatches):
            self.query_one(TitleBar).user = user

    def on_screen_resume(self) -> None:
        self.update_position()

    def message(self, text: str, severity: Severity = "information") -> None:
        if (status := self.status) is not None:
            status.show(text, severity)
        else:
            self.notify(text, severity=severity)

    def show_pending(self, keys: str) -> None:
        if (status := self.status) is not None:
            status.pending = keys

    def update_position(self) -> None:
        if (status := self.status) is not None:
            with suppress(NoMatches):
                status.position = self.position_text()

    def position_text(self) -> str:
        return self.nav.nav_position()

    @contextmanager
    def working(self, label: str) -> Iterator[Activity]:
        """Show a spinner while the block runs. Show any HNError in the status line."""
        activity = Activity(label, self._show_busy)
        self._busy.append(activity)
        self._show_busy()
        try:
            yield activity
        except HNError as error:
            self.message(str(error), "error")
        finally:
            self._busy.remove(activity)
            self._show_busy()

    def _show_busy(self) -> None:
        if (status := self.status) is not None:
            status.busy = self._busy[-1].label if self._busy else ""

    async def on_key(self, event: events.Key) -> None:
        focused = self.focused
        if isinstance(focused, Input | TextArea):
            if isinstance(focused, TrackingInput) and focused.last_key is not event:
                # This key came together with the key that focused the input (a fast
                # ":q<CR>", a paste, or tmux sending buffered input), so it was sent
                # before the focus moved. Send it again from the app, like the terminal
                # driver does. Then it reaches the input and the input's bindings run,
                # so <CR> submits.
                event.stop()
                event.prevent_default()
                replay = events.Key(event.key, event.character).set_sender(self.app)
                self.app.post_message(replay)
            return
        if await self.hn_app.keys.handle(self, event):
            event.stop()
            event.prevent_default()

    async def run_vim_action(self, action: str, count: int | None) -> None:
        handler = getattr(self, f"action_{action}", None) or getattr(
            self.app, f"action_{action}", None
        )
        if handler is None:
            self.message(f"Not available here: {action}", "warning")
            return
        if self.status is not None and self.status.message:
            self.message("")
        result = handler(count=count) if _takes_count(handler) else handler()
        if inspect.isawaitable(result):
            await result
        self.update_position()

    @on(VirtualList.CursorMoved)
    def _cursor_moved(self) -> None:
        self.update_position()

    def action_cursor_down(self, count: int | None = None) -> None:
        self.nav.nav_move(count or 1)

    def action_cursor_up(self, count: int | None = None) -> None:
        self.nav.nav_move(-(count or 1))

    def action_goto_top(self, count: int | None = None) -> None:
        self.nav.nav_goto(count - 1 if count else 0)

    def action_goto_bottom(self, count: int | None = None) -> None:
        self.nav.nav_goto(count - 1 if count else None)

    def action_half_page_down(self, count: int | None = None) -> None:
        self.nav.nav_page(0.5 * (count or 1))

    def action_half_page_up(self, count: int | None = None) -> None:
        self.nav.nav_page(-0.5 * (count or 1))

    def action_page_down(self, count: int | None = None) -> None:
        self.nav.nav_page(float(count or 1))

    def action_page_up(self, count: int | None = None) -> None:
        self.nav.nav_page(-float(count or 1))

    def action_scroll_down(self, count: int | None = None) -> None:
        self.nav.nav_scroll(count or 1)

    def action_scroll_up(self, count: int | None = None) -> None:
        self.nav.nav_scroll(-(count or 1))

    def action_scroll_cursor_top(self) -> None:
        self.nav.nav_align("top")

    def action_scroll_cursor_center(self) -> None:
        self.nav.nav_align("middle")

    def action_scroll_cursor_bottom(self) -> None:
        self.nav.nav_align("bottom")

    def action_cursor_screen_top(self) -> None:
        self.nav.nav_screen("top")

    def action_cursor_screen_middle(self) -> None:
        self.nav.nav_screen("middle")

    def action_cursor_screen_bottom(self) -> None:
        self.nav.nav_screen("bottom")

    def open_command_line(self, prompt: str, value: str = "") -> None:
        state = self.hn_app.state
        if prompt == ":":
            self.query_one(CommandLine).open(
                prompt, value, history=state.command_history, suggester=CommandSuggester(self)
            )
        else:
            self.query_one(CommandLine).open(prompt, value, history=state.search_history)

    def action_command_line(self) -> None:
        self.open_command_line(":")

    def action_goto_user(self) -> None:
        self.open_command_line(":", "user ")

    def action_goto_item(self) -> None:
        self.open_command_line(":", "item ")

    @on(CommandLine.Submitted)
    async def _command_submitted(self, event: CommandLine.Submitted) -> None:
        self.main_widget.focus()
        value = event.value.strip()
        if not value:
            return
        state = self.hn_app.state
        history = state.command_history if event.prompt == ":" else state.search_history
        if value in history:
            history.remove(value)
        history.append(value)
        if event.prompt == ":":
            await run_command(self, value)
        else:
            self.start_search(value, forward=event.prompt == "/")
        self.update_position()

    @on(CommandLine.Cancelled)
    def _command_cancelled(self) -> None:
        self.main_widget.focus()

    def action_search_forward(self) -> None:
        self.open_command_line("/")

    def action_search_backward(self) -> None:
        self.open_command_line("?")

    def start_search(self, text: str, *, forward: bool = True) -> None:
        self.apply_search(Matcher.from_search(text), forward=forward)

    def apply_search(self, matcher: Matcher, *, forward: bool) -> None:
        self.search = matcher
        self.search_forward = forward
        self.nav.set_highlight(matcher)
        self._search_step(forward)

    def _search_step(self, forward: bool) -> None:
        if self.search is None:
            self.message("E35: No previous regular expression", "error")
            return
        prefix = "/" if forward else "?"
        hit = self.nav.nav_search(self.search, forward=forward)
        if hit is None:
            self.message(f"E486: Pattern not found: {self.search.description}", "error")
        elif hit.wrapped:
            edge = "BOTTOM, continuing at TOP" if forward else "TOP, continuing at BOTTOM"
            self.message(f"search hit {edge}", "warning")
        else:
            self.message(f"{prefix}{self.search.description}")

    def action_search_next(self) -> None:
        self._search_step(self.search_forward)

    def action_search_prev(self) -> None:
        self._search_step(not self.search_forward)

    def action_cancel(self) -> None:
        self.nav.set_highlight(None)
        self.message("")

    def action_refresh(self) -> None:
        self.message("Nothing to reload here")


class ItemScreen(VimScreen[ResultT]):
    """A screen where the cursor is on a story or comment."""

    def current_item(self) -> Item | None:
        raise NotImplementedError

    def link_item(self) -> Item | None:
        """The item whose link `o`, `v` and `yy` use."""
        return self.current_item()

    def refresh_item(self, item_id: int) -> None:
        """Redraw `item_id` after its vote, favorite or read state changed."""

    def mark_read(self, item: Item) -> None:
        history = self.hn_app.services.history
        if item.type is not ItemType.COMMENT and item.id not in history:
            history.mark(item.id, item.comment_count)
            self.refresh_item(item.id)

    def item_links(self) -> list[str]:
        item = self.current_item()
        if item is None:
            return []
        links = [item.url] if item.url else []
        links += [link for link in html_to_rich(item.text).links if link not in links]
        return links

    def action_open_link(self) -> None:
        if (item := self.link_item()) is not None:
            self.hn_app.open_url(item.link)
            self.mark_read(item)

    def action_open_hn(self) -> None:
        if (item := self.current_item()) is not None:
            self.hn_app.open_url(item.hn_url)

    def action_open_links(self) -> None:
        links = self.item_links()
        if not links:
            self.message("No links here", "warning")
        elif len(links) == 1:
            self.hn_app.open_url(links[0])
        else:
            self.hn_app.pick_link(links)

    def action_read_article(self) -> None:
        item = self.link_item()
        if item is None:
            return
        if not item.url:
            self.message("This is a text post. Its text is shown with the comments.", "warning")
            return
        self.mark_read(item)
        self.hn_app.open_reader(item)

    def action_view_author(self) -> None:
        item = self.current_item()
        if item is not None and item.by:
            self.hn_app.open_user(item.by)

    def _yank(self, text: str) -> None:
        self.app.copy_to_clipboard(text)
        self.message(f"Copied {truncate(text, 60)}")

    def action_yank_link(self) -> None:
        if (item := self.link_item()) is not None:
            self._yank(item.link)

    def action_yank_hn_link(self) -> None:
        if (item := self.current_item()) is not None:
            self._yank(item.hn_url)

    @work(group="item-action")
    async def action_upvote(self) -> None:
        item = self.current_item()
        if item is None or not await self.hn_app.ensure_login():
            return
        with self.working("Voting…"):
            voted = await self.hn_app.services.web.toggle_upvote(item.id)
            self._set_vote(item.id, "up" if voted else None)
            self.message("Upvoted" if voted else "Vote removed")

    def _set_vote(self, item_id: int, vote: Vote | None) -> None:
        votes = self.hn_app.state.votes
        if vote is None:
            votes.pop(item_id, None)
        else:
            votes[item_id] = vote
        self.refresh_item(item_id)

    @work(group="item-action")
    async def action_favorite(self) -> None:
        item = self.current_item()
        if item is None or not await self.hn_app.ensure_login():
            return
        with self.working("Saving favorite…"):
            favorited = await self.hn_app.services.web.toggle_favorite(item.id)
            favorites = self.hn_app.state.favorites
            (favorites.add if favorited else favorites.discard)(item.id)
            self.refresh_item(item.id)
            self.message("Added to favorites" if favorited else "Removed from favorites")


class VimModal(VimScreen[ResultT], ModalScreen[ResultT]):
    """A modal dialog that uses the vim keymap."""

    def compose(self) -> ComposeResult:
        yield from self.compose_body()

    def action_back(self) -> None:
        self.dismiss(None)
