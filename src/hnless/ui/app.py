# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""The Textual app."""

from __future__ import annotations

import logging
import subprocess
import webbrowser
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from textual import events, work
from textual.app import App, SuspendNotSupported
from textual.binding import BindingType
from textual.reactive import reactive
from textual.screen import ModalScreen, Screen

from hnless.api import HNError
from hnless.config import Config
from hnless.models import Feed, Item, ItemType
from hnless.services import Services
from hnless.ui.keys import KeyDispatcher
from hnless.ui.mouse import BACK_BUTTON, FORWARD_BUTTON, patch_parser
from hnless.ui.screens.base import VimScreen
from hnless.ui.screens.dialogs import LinkPicker, LoginScreen, SubmitScreen
from hnless.ui.screens.help import HelpScreen
from hnless.ui.screens.lists import FeedScreen
from hnless.ui.screens.reader import ReaderScreen
from hnless.ui.screens.search import SearchScreen
from hnless.ui.screens.thread import ThreadScreen
from hnless.ui.screens.user import UserScreen
from hnless.ui.state import UIState
from hnless.ui.system import (
    browser_command,
    editor_command,
    is_console_browser,
    run_editor,
    spawn_detached,
)
from hnless.ui.theme import THEMES
from hnless.ui.widgets.bars import Severity

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Start:
    """What to show at startup. It always opens on top of the front page."""

    feed: Feed = Feed.TOP
    item: int | None = None
    user: str | None = None
    search: str | None = None


class HackerNewsApp(App[None]):
    CSS_PATH = Path(__file__).with_name("app.tcss")  # absolute, so it also works in subclasses
    TITLE = "Hacker News"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS: ClassVar[list[BindingType]] = []  # all keys go through the vim keymap

    user: reactive[str | None] = reactive(None)
    """The logged-in username."""

    def __init__(
        self,
        services: Services,
        config: Config | None = None,
        *,
        start: Start | None = None,
        warnings: Sequence[str] = (),
    ) -> None:
        super().__init__()
        self.services = services
        self.config = config or Config()
        self.state = UIState()
        self.keys = KeyDispatcher(self.config.keymap, self.config.timeoutlen / 1000)
        self._start = start or Start()
        self._warnings = list(warnings)
        self._forward: list[tuple[Screen[Any], Screen[Any]]] = []
        """Screens closed with `back`, each with the screen it went back to."""
        patch_parser()

    def on_mount(self) -> None:
        for theme in THEMES:
            self.register_theme(theme)
        if self.config.theme in self.available_themes:
            self.theme = self.config.theme
        else:
            self._warnings.append(f"Unknown theme {self.config.theme!r}. :colorscheme lists them")
            self.theme = THEMES[0].name
        if self.services.history.warning:
            self._warnings.append(self.services.history.warning)
        self.services.web.restore()
        self.user = self.services.web.username
        self.push_screen(FeedScreen(self._start.feed))
        if self._start.item is not None:
            self.open_item(self._start.item)
        elif self._start.user:
            self.open_user(self._start.user)
        elif self._start.search is not None:
            self.open_search(self._start.search)
        self.call_after_refresh(self._greet)

    def _greet(self) -> None:
        screen = self.screen
        if isinstance(screen, VimScreen) and screen.status is not None and screen.status.message:
            return  # keep a message that is already there, like an error
        if self._warnings:
            self.show_message(" · ".join(self._warnings), "warning")
            return
        keymap = self.keys.keymap
        help_key = keymap.first_key("help", ["global"]) or ":help"
        self.show_message(f"{help_key} for help · :q to quit")

    async def on_unmount(self) -> None:
        await self.services.aclose()

    def show_message(self, text: str, severity: Severity = "information") -> None:
        """Show `text` in the status line of the top vim screen."""
        for screen in reversed(self.screen_stack):
            if isinstance(screen, VimScreen) and screen.status is not None:
                screen.message(text, severity)
                return
        self.notify(text, severity=severity)

    async def on_event(self, event: events.Event) -> None:
        # The side buttons of a mouse go back and forward. Catch them here,
        # before Textual turns them into clicks on the widget under the mouse.
        if isinstance(event, events.MouseDown | events.MouseUp) and event.button in (
            BACK_BUTTON,
            FORWARD_BUTTON,
        ):
            if isinstance(event, events.MouseDown):
                await self._mouse_back_or_forward(forward=event.button == FORWARD_BUTTON)
            return
        await super().on_event(event)

    async def _mouse_back_or_forward(self, *, forward: bool) -> None:
        """Like `back` and `forward`, but never quit, as a browser doesn't."""
        screen = self.screen
        if not isinstance(screen, VimScreen):
            return  # a dialog with text fields, like the login
        modal = isinstance(screen, ModalScreen)
        if forward and not modal:
            await screen.run_vim_action("forward", None)
        elif not forward and (modal or len(self.screen_stack) > 2):
            await screen.run_vim_action("back", None)

    async def action_back(self) -> None:
        if len(self.screen_stack) <= 2:
            self.exit()
            return
        screen = self.screen
        if isinstance(screen, VimScreen) and not isinstance(screen, ModalScreen):
            # An installed screen is not removed when it is popped. So `forward`
            # brings it back as it was, with the same cursor and folds.
            self.install_screen(screen, f"forward-{id(screen)}")
            self._forward.append((self.screen_stack[-2], screen))
        self.pop_screen()

    def action_forward(self) -> None:
        if not self._forward or self._forward[-1][0] is not self.screen:
            # Nothing kept, or the screen it went back to was closed since.
            self.forget_forward()
            self.show_message("Nothing to go forward to")
            return
        screen = self._forward.pop()[1]
        self.uninstall_screen(screen)
        self.push_screen(screen)

    def forget_forward(self) -> None:
        """Drop the screens kept for `forward`, like a browser does on a new page."""
        for _, screen in self._forward:
            self.uninstall_screen(screen)
            screen.remove()
        self._forward.clear()

    def action_help(self) -> None:
        if not isinstance(self.screen, HelpScreen):
            self.push_screen(HelpScreen())

    def action_goto_home(self) -> None:
        self.forget_forward()
        while len(self.screen_stack) > 2:
            self.pop_screen()

    def action_search_hn(self) -> None:
        self.open_search("")

    @work(group="submit")
    async def action_submit(self) -> None:
        if not await self.ensure_login():
            return
        location: str | None = await self.push_screen_wait(SubmitScreen())
        if location:
            self.show_message(f"Submitted: {location}")

    def action_login(self) -> None:
        self.login("")

    @work(group="login", exclusive=True)
    async def login(self, username: str) -> None:
        logged_in: bool = await self.push_screen_wait(LoginScreen(username))
        if logged_in:
            self.show_message(f"Logged in as {self.user}")

    @work(group="login", exclusive=True)
    async def logout(self) -> None:
        if not self.services.web.logged_in:
            self.show_message("Not logged in")
            return
        await self.services.web.logout()
        self.user = None
        self.state.votes.clear()
        self.state.favorites.clear()
        self.show_message("Logged out")

    async def ensure_login(self) -> bool:
        """Ask the user to log in if needed. Call this from a worker."""
        if self.services.web.logged_in:
            return True
        reason = "That needs a Hacker News account."
        logged_in: bool = await self.push_screen_wait(LoginScreen(reason=reason))
        return logged_in

    def open_feed(self, feed: Feed) -> None:
        self.action_goto_home()
        root = self.screen_stack[1]
        if isinstance(root, FeedScreen):
            root.switch_feed(feed)

    @work(group="open-item", exclusive=True)
    async def open_item(self, item_id: int) -> None:
        """Open any item. Stories open directly, comments open in their thread."""
        client = self.services.client
        try:
            item = await client.item(item_id)
            if item is None:
                raise HNError(f"There is no item {item_id}")
            story = item
            if item.type in {ItemType.COMMENT, ItemType.POLLOPT}:
                story = await client.root_story(item)
        except HNError as error:
            self.show_message(str(error), "error")
            return
        self.open_thread(story, focus=item.id if story.id != item.id else None)

    def open_thread(self, story: Item, *, focus: int | None = None) -> None:
        self.push_screen(ThreadScreen(story, focus=focus))

    def open_reader(self, story: Item) -> None:
        self.push_screen(ReaderScreen(story))

    def pick_link(self, links: list[str]) -> None:
        """Let the user pick one of `links` and open it."""

        def chosen(url: str | None) -> None:
            if url:
                self.open_url(url)

        self.push_screen(LinkPicker(links), chosen)

    def open_user(self, username: str) -> None:
        self.push_screen(UserScreen(username))

    def open_search(self, query: str) -> None:
        if isinstance(self.screen, SearchScreen) and not query:
            self.screen.action_edit_query()
        else:
            self.push_screen(SearchScreen(query))

    def open_url(self, url: str, *, new_tab: bool = True) -> None:
        """Open `url` in the browser from the config, or in the default browser."""
        try:
            if self.config.browser:
                argv = browser_command(self.config.browser, url)
                if self.config.browser_in_terminal:
                    self._run_in_terminal(partial(subprocess.run, argv, check=False))
                else:
                    spawn_detached(argv)
                return
            browser = webbrowser.get()
        except (OSError, webbrowser.Error) as error:
            message = f"Couldn't open a browser ({error}). Set 'browser' in the config."
            self.show_message(message, "error")
            return
        if is_console_browser(browser):
            self._run_in_terminal(partial(browser.open, url))
        else:
            self.run_worker(partial(browser.open, url), thread=True, group="browser")
        self.show_message(f"Opened {url}")

    def _run_in_terminal(self, function: Callable[[], object]) -> None:
        try:
            with self.suspend():
                function()
        except SuspendNotSupported:
            self.show_message("Can't run another program in this terminal", "error")

    def edit_text(self, text: str) -> str | None:
        """Edit `text` in the user's editor. Returns None if that failed."""
        argv = editor_command(self.config.editor)
        try:
            with self.suspend():
                edited = run_editor(argv, text)
        except SuspendNotSupported:
            self.show_message("Can't run an external editor in this environment", "error")
            return None
        except OSError as error:
            self.show_message(f"Couldn't run {argv[0]}: {error}", "error")
            return None
        if edited is None:
            self.show_message(f"{argv[0]} exited with an error. The text is unchanged.", "warning")
        return edited
