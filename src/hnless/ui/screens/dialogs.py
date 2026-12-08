# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Dialogs: login, writing replies, submitting stories, picking a link."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Hashable
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, TypeVar, cast

from rich.console import RenderableType
from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, Static, TextArea

from hnless.api import HNError
from hnless.text import truncate
from hnless.ui.screens.base import VimModal
from hnless.ui.widgets.virtual_list import VirtualList

if TYPE_CHECKING:
    from hnless.ui.app import HackerNewsApp

ResultT = TypeVar("ResultT")


class Dialog(ModalScreen[ResultT]):
    """Base class for the centered dialogs. They are styled in `app.tcss`."""

    @property
    def hn_app(self) -> HackerNewsApp:
        return cast("HackerNewsApp", self.app)


class LoginScreen(Dialog[bool]):
    """Ask for the username and password and log in. Returns True on success."""

    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, username: str = "", reason: str = "") -> None:
        super().__init__()
        self._username = username
        self._reason = reason

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Log in to Hacker News", classes="title")
            if self._reason:
                yield Label(self._reason, classes="context")
            yield Input(self._username, placeholder="username", id="username")
            yield Input(placeholder="password", password=True, id="password")
            yield Label("", id="error", classes="error")
            yield Label(
                "Enter: log in · Esc: cancel · Only a session cookie is saved",
                classes="hint",
            )

    def on_mount(self) -> None:
        self.query_one("#password" if self._username else "#username", Input).focus()

    @on(Input.Submitted, "#username")
    def _next_field(self) -> None:
        self.query_one("#password", Input).focus()

    @on(Input.Submitted, "#password")
    def _submit(self) -> None:
        username = self.query_one("#username", Input).value.strip()
        password = self.query_one("#password", Input).value
        if not username:
            self.query_one("#username", Input).focus()
        elif password:
            self.login(username, password)

    @work(exclusive=True)
    async def login(self, username: str, password: str) -> None:
        error = self.query_one("#error", Label)
        error.update("Logging in…")
        for field in self.query(Input):
            field.disabled = True
        try:
            await self.hn_app.services.web.login(username, password)
        except HNError as failure:
            error.update(str(failure))
            for field in self.query(Input):
                field.disabled = False
            self.query_one("#password", Input).focus()
            return
        self.hn_app.user = self.hn_app.services.web.username
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


@dataclass(frozen=True, slots=True)
class Composed:
    sent: bool
    text: str


class ComposeScreen(Dialog[Composed]):
    """Write a comment. Ctrl+S sends, Ctrl+O opens $EDITOR, Esc keeps a draft."""

    DEFAULT_CSS = "ComposeScreen TextArea { height: 12; }"
    BINDINGS: ClassVar = [
        Binding("ctrl+s", "send", "Send", priority=True),
        Binding("ctrl+o", "external_editor", "Editor", priority=True),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(
        self,
        title: str,
        send: Callable[[str], Awaitable[None]],
        *,
        context: str | None = None,
        draft: str = "",
    ) -> None:
        super().__init__()
        self._title = title
        self._send = send
        self._quote = context
        self._draft = draft

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self._title, classes="title")
            if self._quote:
                yield Static(truncate(self._quote, 400), classes="context")
            yield TextArea(self._draft, soft_wrap=True, show_line_numbers=False, id="editor")
            yield Label("", id="error", classes="error")
            yield Label(
                "Ctrl+S send · Ctrl+O edit in $EDITOR · Esc close (keeps a draft) · "
                "HN formatting: blank line = paragraph, *italic*, 2-space indent = code",
                classes="hint",
            )

    @property
    def text(self) -> str:
        return self.query_one(TextArea).text

    def on_mount(self) -> None:
        editor = self.query_one(TextArea)
        editor.focus()
        editor.move_cursor(editor.document.end)

    @work(exclusive=True)
    async def action_send(self) -> None:
        text = self.text.strip()
        error = self.query_one("#error", Label)
        if not text:
            error.update("Nothing to send yet.")
            return
        error.update("Posting…")
        try:
            await self._send(text)
        except HNError as failure:
            error.update(str(failure))
            return
        self.dismiss(Composed(sent=True, text=text))

    def action_external_editor(self) -> None:
        edited = self.hn_app.edit_text(self.text)
        if edited is not None:
            self.query_one(TextArea).text = edited.rstrip("\n")

    def action_cancel(self) -> None:
        self.dismiss(Composed(sent=False, text=self.text))


class SubmitScreen(Dialog[str | None]):
    """Submit a link or a text post. Returns the URL HN redirected to."""

    DEFAULT_CSS = "SubmitScreen TextArea { height: 8; }"
    BINDINGS: ClassVar = [
        Binding("ctrl+s", "submit", "Submit", priority=True),
        Binding("escape", "cancel", "Cancel"),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Submit to Hacker News", classes="title")
            yield Input(placeholder="title", id="title", max_length=80)
            yield Input(placeholder="url (leave empty for a text post)", id="url")
            yield TextArea(soft_wrap=True, id="text")
            yield Label("", id="error", classes="error")
            yield Label(
                "Ctrl+S submit · Esc cancel · leave url blank to ask a question", classes="hint"
            )

    def on_mount(self) -> None:
        self.query_one("#title", Input).focus()

    @on(Input.Submitted)
    def _next(self, event: Input.Submitted) -> None:
        self.focus_next()

    @work(exclusive=True)
    async def action_submit(self) -> None:
        title = self.query_one("#title", Input).value.strip()
        url = self.query_one("#url", Input).value.strip()
        text = self.query_one("#text", TextArea).text.strip()
        error = self.query_one("#error", Label)
        if not title:
            error.update("A title is required.")
            return
        error.update("Submitting…")
        try:
            location = await self.hn_app.services.web.submit(title, url=url, text=text)
        except HNError as failure:
            error.update(str(failure))
            return
        self.dismiss(location)

    def action_cancel(self) -> None:
        self.dismiss(None)


class LinkList(VirtualList[str]):
    def entry_key(self, entry: str, index: int) -> Hashable:
        return (entry, index)

    def render_entry(self, entry: str, index: int) -> RenderableType:
        text = Text(f"{index + 1:>2}. ", style=self.palette.meta)
        text.append(entry, style=self.palette.link)
        return self.mark_matches(text)


class LinkPicker(VimModal[str | None]):
    """Pick one of the links in an item (`gx`)."""

    KEY_CONTEXTS = ("picker", "navigation", "global")
    DEFAULT_CSS = "LinkPicker LinkList { height: auto; max-height: 20; background: $surface; }"

    def __init__(self, links: list[str]) -> None:
        super().__init__()
        self._links = links

    def compose_body(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Open which link?", classes="title")
            yield LinkList()
            yield Label("j/k move · Enter open · yy copy · q/Esc cancel", classes="hint")

    def on_mount(self) -> None:
        self.query_one(LinkList).set_entries(self._links)

    @property
    def current(self) -> str | None:
        return self.query_one(LinkList).current

    def action_choose(self) -> None:
        self.dismiss(self.current)

    def action_yank_link(self) -> None:
        if (url := self.current) is not None:
            self.app.copy_to_clipboard(url)
            self.dismiss(None)
            self.hn_app.show_message(f"Copied {truncate(url, 60)}")

    def action_back(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)
