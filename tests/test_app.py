# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Tests that drive the whole TUI against the fake Hacker News."""

from __future__ import annotations

import asyncio
import contextlib
import io
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from rich.console import Console
from textual import events
from textual._xterm_parser import XTermParser
from textual.pilot import Pilot
from textual.screen import Screen
from textual.worker import WorkerCancelled

from fakehn import FakeHN
from hnless.config import Config, parse_config
from hnless.keymap import parse_keys
from hnless.models import CommentNode, Feed
from hnless.services import Services
from hnless.ui.app import HackerNewsApp, Start
from hnless.ui.mouse import BACK_BUTTON, FORWARD_BUTTON, patch_parser
from hnless.ui.screens.dialogs import ComposeScreen, LinkPicker, LoginScreen
from hnless.ui.screens.help import HelpScreen
from hnless.ui.screens.lists import FeedScreen
from hnless.ui.screens.reader import ReaderScreen
from hnless.ui.screens.search import SearchScreen
from hnless.ui.screens.thread import ThreadScreen
from hnless.ui.screens.user import UserScreen
from hnless.ui.widgets.bars import CommandInput, CommandLine, StatusLine, Tab
from hnless.ui.widgets.comment_view import CommentView
from hnless.ui.widgets.item_list import ItemList

SIZE = (100, 30)


class RecordingApp(HackerNewsApp):
    """Records URLs instead of opening a browser."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.opened: list[str] = []

    def open_url(self, url: str, *, new_tab: bool = True) -> None:
        self.opened.append(url)


AppFactory = Callable[..., RecordingApp]


@pytest.fixture
def make_app(hn: FakeHN, tmp_path: Path) -> AppFactory:
    def factory(config: Config | None = None, **kwargs: Any) -> RecordingApp:
        services = Services.create(state_dir=tmp_path / "state", http=hn.client())
        return RecordingApp(services, config, **kwargs)

    return factory


async def settle(pilot: Pilot[None]) -> None:
    """Let workers and messages run.

    Workers that wait for a dialog never finish, so there is a timeout. The
    wait is shielded, because cancelling `Worker.wait()` cancels the worker.
    """
    for _ in range(3):
        waiting = asyncio.shield(pilot.app.workers.wait_for_complete())
        with contextlib.suppress(TimeoutError, WorkerCancelled):
            await asyncio.wait_for(waiting, timeout=0.3)
        await pilot.pause()


_SPECIAL_KEYS = {
    "<CR>": "enter",
    "<Esc>": "escape",
    "<Tab>": "tab",
    "<S-Tab>": "shift+tab",
    "<Space>": "space",
    "<BS>": "backspace",
    "<Up>": "up",
    "<Down>": "down",
    "<lt>": "<",
}


def textual_key(token: str) -> str:
    """Turn a vim key token back into a Textual key name."""
    if token in _SPECIAL_KEYS:
        return _SPECIAL_KEYS[token]
    if token.startswith("<C-"):
        return f"ctrl+{token[3:-1].lower()}"
    return token  # Pilot takes single characters as they are


async def keys(pilot: Pilot[None], *presses: str) -> None:
    """Type keys in vim notation, like "5j", ":item 42<CR>" or "<C-d>"."""
    for press in presses:
        for token in parse_keys(press):
            await pilot.press(textual_key(token))
    await settle(pilot)


def current(app: HackerNewsApp) -> Screen[Any]:
    """The current screen, typed loosely so isinstance() does not narrow `app.screen`."""
    return app.screen


def status_line(app: HackerNewsApp) -> StatusLine:
    return current(app).query_one(StatusLine)


def status(app: HackerNewsApp) -> str:
    return status_line(app).message


def rendered(widget: ItemList, index: int) -> str:
    """An entry of a list as plain text."""
    console = Console(width=SIZE[0], record=True, file=io.StringIO())
    console.print(widget.render_entry(widget.entries[index], index))
    return console.export_text()


def side_button(app: HackerNewsApp, button: int) -> None:
    """Press and release a mouse button over the list, as the terminal driver sends it."""
    for event_class in (events.MouseDown, events.MouseUp):
        app.post_message(event_class(None, 10, 10, 0, 0, button, False, False, False))


def item_list(app: HackerNewsApp) -> ItemList:
    return app.screen.query_one(ItemList)


def comments(app: HackerNewsApp) -> CommentView:
    return app.screen.query_one(CommentView)


def current_author(app: HackerNewsApp) -> str | None:
    entry = comments(app).current
    return entry.item.by if isinstance(entry, CommentNode) else None


async def test_front_page_motions_counts_and_paging(make_app: AppFactory) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        assert isinstance(current(app), FeedScreen)
        items = item_list(app)
        assert len(items.entries) == 30
        assert items.current is not None
        assert items.current.title == "Rust 2.0 released"
        assert status_line(app).position == "1/30 of 43"
        await keys(pilot, "5j")
        assert items.cursor == 5
        await keys(pilot, "2k")
        assert items.cursor == 3
        await keys(pilot, "G")  # the last entry loads the next page
        assert len(items.entries) == 43
        await keys(pilot, "G")
        assert items.cursor == 42
        await keys(pilot, "gg")
        assert items.cursor == 0
        await keys(pilot, "10G")
        assert items.cursor == 9
        await keys(pilot, ":3<CR>")
        assert items.cursor == 2
        await keys(pilot, "<C-d>")
        assert items.cursor > 2
        await keys(pilot, "k" * 50)
        assert items.cursor == 0  # j and k stop at the ends, they don't wrap


async def test_tabs_switch_feeds_and_remember_position(make_app: AppFactory) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        screen = app.screen
        assert isinstance(screen, FeedScreen)
        await keys(pilot, "3j", "gt")
        assert screen.feed is Feed.NEW
        assert item_list(app).entries[0].title == "Filler story number 39"
        await keys(pilot, "6gt")
        assert screen.feed.value == "jobs"
        assert [item.title for item in item_list(app).entries] == ["Acme (YC S24) is hiring"]
        await keys(pilot, "gT", "gT", "gT", "gT", "gT")
        assert screen.feed.value == "top"
        assert item_list(app).cursor == 3
        await keys(pilot, ":jobs<CR>")
        assert screen.feed.value == "jobs"


async def test_clicking_a_tab_selects_it(make_app: AppFactory) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        screen = current(app)
        assert isinstance(screen, FeedScreen)
        tabs = list(screen.query(Tab))
        assert [str(tab.content) for tab in tabs[:3]] == ["Top", "New", "Best"]
        await keys(pilot, "3j")
        await pilot.click(tabs[5])
        await settle(pilot)
        assert screen.feed.value == "jobs"
        assert status_line(app).mode == "JOBS"
        assert [tab.has_class("-active") for tab in tabs] == [False] * 5 + [True]
        assert app.focused is item_list(app)
        await pilot.click(tabs[0])
        await settle(pilot)
        assert screen.feed.value == "top"
        assert item_list(app).cursor == 3
        await keys(pilot, "u")
        assert isinstance(current(app), UserScreen)
        await pilot.click(list(current(app).query(Tab))[1])
        await settle(pilot)
        assert all(item.is_comment for item in item_list(app).entries)


def test_parser_reports_the_side_buttons() -> None:
    patch_parser()
    parser = XTermParser()
    sequences = ["\x1b[<128;10;5M", "\x1b[<129;10;5m", "\x1b[<0;10;5M", "\x1b[<65;10;5M"]
    parsed = [event for sequence in sequences for event in parser.feed(sequence)]
    assert [(type(event), getattr(event, "button", None)) for event in parsed] == [
        (events.MouseDown, BACK_BUTTON),
        (events.MouseUp, FORWARD_BUTTON),
        (events.MouseDown, 1),
        (events.MouseScrollDown, 0),
    ]


async def test_side_buttons_go_back_and_forward(make_app: AppFactory) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "<CR>")
        thread = current(app)
        assert isinstance(thread, ThreadScreen)
        await keys(pilot, "j", "za")
        cursor, folded = comments(app).cursor, thread.thread.folded_ids()
        side_button(app, BACK_BUTTON)
        await settle(pilot)
        assert isinstance(current(app), FeedScreen)
        side_button(app, BACK_BUTTON)  # on the first screen it does nothing, it doesn't quit
        await settle(pilot)
        assert isinstance(current(app), FeedScreen)
        assert item_list(app).cursor == 0  # and it is not a click on the list
        side_button(app, FORWARD_BUTTON)
        await settle(pilot)
        assert folded
        assert thread.thread.folded_ids() == folded
        assert current(app) is thread
        assert comments(app).cursor == cursor
        await keys(pilot, "q", "j", "<CR>")  # q goes back too; a new thread forgets the old one
        assert not app.is_screen_installed(thread)
        second = current(app)
        side_button(app, BACK_BUTTON)
        side_button(app, FORWARD_BUTTON)
        await settle(pilot)
        assert current(app) is second
        side_button(app, FORWARD_BUTTON)
        await settle(pilot)
        assert status(app) == "Nothing to go forward to"


async def test_pending_keys_are_shown_and_cancelled(make_app: AppFactory) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "12g")
        assert status_line(app).pending == "12g"
        await keys(pilot, "<Esc>")
        assert status_line(app).pending == ""
        assert item_list(app).cursor == 0


async def test_open_link_marks_story_read(make_app: AppFactory, hn: FakeHN) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "o")
        assert app.opened == ["https://blog.example.com/rust-2"]
        assert hn.ids["rust"] in app.services.history
        await keys(pilot, "j", "O", "yy")
        assert app.opened[-1] == f"https://news.ycombinator.com/item?id={hn.ids['ask']}"
        assert app.clipboard == app.opened[-1]  # a text post links to its HN page


async def test_thread_folds_and_structural_motions(make_app: AppFactory, hn: FakeHN) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "<CR>")
        assert isinstance(current(app), ThreadScreen)
        view = comments(app)
        assert len(view.entries) == 6  # the story and 5 comments
        await keys(pilot, "j")
        assert current_author(app) == "carol"
        await keys(pilot, "J")
        assert current_author(app) == "erin"
        await keys(pilot, "K", "l")  # l on an open fold goes to the first reply
        assert current_author(app) == "steve"
        await keys(pilot, "h")  # steve has replies, so h folds them first
        assert len(view.entries) == 5
        await keys(pilot, "h")  # then goes to the parent
        assert current_author(app) == "carol"
        await keys(pilot, "zM")
        assert len(view.entries) == 3
        await keys(pilot, "]]")
        assert current_author(app) == "erin"
        await keys(pilot, "zR")
        assert len(view.entries) == 6
        await keys(pilot, "za")
        assert len(view.entries) == 5
        await keys(pilot, "<CR>")
        assert len(view.entries) == 6
        await keys(pilot, "gg", "<CR>")  # <CR> on the story opens its link
        assert app.opened == ["https://blog.example.com/rust-2"]


async def test_search_in_thread_opens_folds_and_wraps(make_app: AppFactory) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "<CR>", "zM")
        await keys(pilot, "/me too<CR>")
        assert current_author(app) == "dave"  # found inside a fold, which is now open
        assert status(app) == "/me too"
        await keys(pilot, "n")
        assert current_author(app) == "dave"
        assert "search hit BOTTOM" in status(app)
        await keys(pilot, "/nothing like this<CR>")
        assert status(app) == "E486: Pattern not found: nothing like this"
        await keys(pilot, "gg", "J", "J", "*")  # erin wrote only one comment, so * wraps
        assert current_author(app) == "erin"
        assert "search hit BOTTOM" in status(app)


async def test_new_comments_since_last_visit(make_app: AppFactory, hn: FakeHN) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "<CR>", "q")
        # Someone replies after our visit.
        app.services.history.mark(hn.ids["rust"], 6)
        visit = app.services.history.get(hn.ids["rust"])
        assert visit is not None
        hn.comment(hn.ids["second_root"], "Fresh reply", by="zoe", time=int(visit.visited_at) + 60)
        await keys(pilot, "R")
        assert "(+1 new)" in rendered(item_list(app), 0)
        await keys(pilot, "<CR>")
        assert "1 new since your last visit" in status(app)
        await keys(pilot, "]n")
        assert current_author(app) == "zoe"


async def test_item_command_focuses_a_comment(make_app: AppFactory, hn: FakeHN) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "zM")  # does nothing here; then open a reply by id
        await keys(pilot, f":item https://news.ycombinator.com/item?id={hn.ids['reply']}<CR>")
        assert isinstance(current(app), ThreadScreen)
        assert current_author(app) == "steve"
        await keys(pilot, "gp")
        assert current_author(app) == "carol"


async def test_polls_and_jobs(make_app: AppFactory, hn: FakeHN) -> None:
    app = make_app(start=Start(item=hn.ids["poll"]))
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        view = comments(app)
        header = view.render_entry(view.entries[0], 0)
        console = Console(width=SIZE[0], record=True, file=io.StringIO())
        console.print(header)
        text = console.export_text()
        assert "• vim  60 points" in text
        assert "• emacs  17 points" in text
        assert "No comments yet" in status(app)
        await keys(pilot, f":item {hn.ids['job']}<CR>")
        assert status(app) == ""  # jobs have no comments, so no prompt


async def test_link_picker(make_app: AppFactory, hn: FakeHN) -> None:
    hn.comment(
        hn.ids["ask"],
        '<a href="https://a.example">a</a> and <a href="https://b.example">b</a>',
        by="links",
    )
    app = make_app(start=Start(item=hn.ids["ask"]))
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "j", "gx")
        assert isinstance(current(app), LinkPicker)
        await keys(pilot, "j", "<CR>")
        assert app.opened == ["https://b.example"]
        assert isinstance(current(app), ThreadScreen)
        await keys(pilot, "gx")
        side_button(app, BACK_BUTTON)  # closes the picker, like q
        await settle(pilot)
        assert isinstance(current(app), ThreadScreen)
        assert app.opened == ["https://b.example"]


async def test_upvote_asks_for_login_then_votes(make_app: AppFactory, hn: FakeHN) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "+")
        assert isinstance(current(app), LoginScreen)
        await keys(pilot, "bluewww", "<CR>", "wrong", "<CR>")
        assert isinstance(current(app), LoginScreen)  # stays open and shows the error
        for _ in "wrong":
            await pilot.press("backspace")
        await keys(pilot, "hunter2", "<CR>")
        assert isinstance(current(app), FeedScreen)
        assert app.user == "bluewww"
        assert hn.votes == {hn.ids["rust"]: "up"}
        assert status(app) == "Upvoted"
        assert app.state.votes == {hn.ids["rust"]: "up"}
        await keys(pilot, "+")
        assert hn.votes == {}


async def test_reply_and_draft(make_app: AppFactory, hn: FakeHN) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, ":login bluewww<CR>", "hunter2", "<CR>")
        assert app.user == "bluewww"
        await keys(pilot, "<CR>", "j", "r")
        assert isinstance(current(app), ComposeScreen)
        await keys(pilot, "Half a thought", "<Esc>")
        assert isinstance(current(app), ThreadScreen)
        assert app.state.drafts == {hn.ids["first_comment"]: "Half a thought"}
        await keys(pilot, "r")
        compose = app.screen
        assert isinstance(compose, ComposeScreen)
        assert compose.text == "Half a thought"
        await keys(pilot, " finished.")
        await pilot.press("ctrl+s")
        await settle(pilot)
        assert hn.replies == [(hn.ids["first_comment"], "Half a thought finished.")]
        assert app.state.drafts == {}
        assert isinstance(current(app), ThreadScreen)


async def test_hide_and_logout(make_app: AppFactory, hn: FakeHN) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, ":login bluewww<CR>", "hunter2", "<CR>", "x")
        assert hn.hidden == {hn.ids["rust"]}
        assert item_list(app).entries[0].id == hn.ids["ask"]
        await keys(pilot, ":logout<CR>")
        assert app.user is None
        assert status(app) == "Logged out"


async def test_search_screen(make_app: AppFactory) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "s")
        assert isinstance(current(app), SearchScreen)
        await keys(pilot, "filler sort:date", "<CR>")
        items = item_list(app)
        assert len(items.entries) == 30
        assert app.focused is items
        await keys(pilot, "G")
        assert len(items.entries) == 40  # the next Algolia page
        await keys(pilot, "i", "<Esc>")
        assert app.focused is items
        await keys(pilot, "i")
        assert app.focused is current(app).query_one("#query")
        await keys(pilot, " type:bogus", "<CR>")
        assert "Unknown type" in status(app)


async def test_user_screen_tabs(make_app: AppFactory, hn: FakeHN) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "u")
        assert isinstance(current(app), UserScreen)
        assert [item.title for item in item_list(app).entries] == ["Rust 2.0 released"]
        await keys(pilot, "gt")
        assert all(item.is_comment for item in item_list(app).entries)
        await keys(pilot, "gt")
        assert [item.id for item in item_list(app).entries] == [hn.ids["ask"]]
        await keys(pilot, "2gt", "<CR>")  # a comment opens in its thread
        assert isinstance(current(app), ThreadScreen)
        assert current_author(app) == "steve"


async def test_reader_help_and_back(make_app: AppFactory) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "v")
        reader = current(app)
        assert isinstance(reader, ReaderScreen)
        blocks = reader.view.entries
        assert blocks[0] == "# Rust 2.0 is here"
        assert "- Faster builds\n- Better errors" in blocks
        await keys(pilot, "c")
        assert isinstance(current(app), ThreadScreen)
        await keys(pilot, "?")
        assert isinstance(current(app), HelpScreen)
        await keys(pilot, "/fold<CR>")
        assert status(app) == "/fold"
        await keys(pilot, "q", "gh")
        assert isinstance(current(app), FeedScreen)
        await keys(pilot, "q")
    assert app.return_code == 0


async def test_command_line(make_app: AppFactory) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, ":colo nord<CR>")
        assert app.theme == "nord"
        await keys(pilot, ":colo nope<CR>")
        assert status(app) == "E185: Cannot find color scheme 'nope'"
        await keys(pilot, ":frobnicate<CR>")
        assert status(app) == "E492: Not an editor command: frobnicate"
        await keys(pilot, ":cursor_down 4<CR>")
        assert item_list(app).cursor == 4
        await keys(pilot, ":user steve<CR>")
        assert isinstance(current(app), UserScreen)
        await keys(pilot, ":abc<BS>")
        assert app.screen.query_one(CommandInput).value == "ab"
        await keys(pilot, "<BS>", "<BS>", "<BS>")  # backspace on an empty line cancels
        assert not app.screen.query_one(CommandLine).is_open
        await keys(pilot, ":colo no<Tab>")
        assert app.screen.query_one(CommandInput).value == "colo nord"
        await keys(pilot, "<Esc>")
        await keys(pilot, ":", "<Up>", "<CR>")  # <Up> brings back the last command
        assert isinstance(current(app), UserScreen)
        assert len(app.screen_stack) == 4


async def test_keys_typed_in_one_burst_reach_the_command_line(make_app: AppFactory) -> None:
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        for key in (":", "3", "enter"):  # sent together, like fast typing or a paste
            app.post_message(events.Key(key, key if len(key) == 1 else None))
        await settle(pilot)
        assert item_list(app).cursor == 2


async def test_network_errors_are_reported(make_app: AppFactory, hn: FakeHN) -> None:
    hn.offline = True
    app = make_app()
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        assert "Network error" in status(app)
        hn.offline = False
        await keys(pilot, "R")
        assert len(item_list(app).entries) == 30


async def test_custom_keymap(make_app: AppFactory) -> None:
    config, warnings = parse_config(
        {"keys": {"navigation": {"<C-j>": "cursor_down", "j": "<Nop>"}, "global": {"Q": "quit"}}}
    )
    assert warnings == []
    app = make_app(config)
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        await keys(pilot, "j")
        assert item_list(app).cursor == 0
        await pilot.press("ctrl+j")
        await settle(pilot)
        assert item_list(app).cursor == 1
        await keys(pilot, "Q")
    assert app.return_code == 0


async def test_start_targets(make_app: AppFactory, hn: FakeHN) -> None:
    app = make_app(start=Start(search="rust"))
    async with app.run_test(size=SIZE) as pilot:
        await settle(pilot)
        assert isinstance(current(app), SearchScreen)
        assert [i.title for i in item_list(app).entries] == ["Rust 2.0 released"]
        await keys(pilot, "q")
        assert isinstance(current(app), FeedScreen)
