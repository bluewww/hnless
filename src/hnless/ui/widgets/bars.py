# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Title bar, status line, and the command line for `:` and `/`."""

from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar, Literal

from rich.console import RenderableType
from rich.table import Table
from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.message import Message
from textual.reactive import reactive
from textual.suggester import Suggester
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Input, Label

Severity = Literal["information", "warning", "error"]
_SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


class Tab(Label):
    """A tab in the title bar. A click on it selects it."""

    def __init__(self, label: str, index: int, *, active: bool = False) -> None:
        super().__init__(label, classes="tab -active" if active else "tab")
        self.index = index

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.post_message(TitleBar.TabClicked(self.index))


class TitleBar(Horizontal):
    """The top bar: logo, tabs or a title, and the logged-in user."""

    DEFAULT_CSS = """
    TitleBar {
        dock: top;
        height: 1;
        background: $primary;
        color: $text;
        & > Label { padding: 0 1; text-style: bold; }
        & > #logo { background: $primary-darken-2; }
        & > .tab { text-style: none; }
        & > .tab:hover { background: $primary-lighten-1; }
        & > .tab.-active { background: $background; color: $text-primary; text-style: bold; }
        & > #title { width: 1fr; text-overflow: ellipsis; text-wrap: nowrap; }
        & > #user { dock: right; }
    }
    """

    active_tab: reactive[int] = reactive(0)
    user: reactive[str | None] = reactive(None)

    class TabClicked(Message):
        """A tab was clicked. The screen decides what selecting it means."""

        def __init__(self, index: int) -> None:
            super().__init__()
            self.index = index

    def __init__(self, title: str = "", tabs: Sequence[str] = ()) -> None:
        super().__init__()
        self._title = title
        self._tabs = tuple(tabs)

    def compose(self) -> ComposeResult:
        yield Label("Y", id="logo")
        yield Label("Hacker News", id="brand")
        for index, tab in enumerate(self._tabs):
            yield Tab(tab, index, active=index == self.active_tab)
        yield Label(f"› {self._title}" if self._title and not self._tabs else "", id="title")
        yield Label("", id="user")

    def watch_active_tab(self, active: int) -> None:
        for tab in self.query(Tab):
            tab.set_class(tab.index == active, "-active")

    def watch_user(self, user: str | None) -> None:
        self.query_one("#user", Label).update(user or "not logged in")

    def set_title(self, title: str) -> None:
        self._title = title
        if not self._tabs:
            self.query_one("#title", Label).update(f"› {title}")


class StatusLine(Widget):
    """Mode, messages and a spinner on the left. Pending keys and position on the right.

    It is drawn as one line, not as child widgets. So frequent updates, like
    the position after each key, only redraw this line and do not lay out the
    whole screen again.
    """

    DEFAULT_CSS = """
    StatusLine {
        height: 1;
        background: $panel;
        & > .status--mode { background: $primary; color: $text; text-style: bold; }
        & > .status--busy { color: $text-primary; }
        & > .status--error { color: $text-error; text-style: bold; }
        & > .status--warning { color: $text-warning; }
        & > .status--pending { text-style: bold; }
        & > .status--position { color: $text-muted; }
    }
    """
    COMPONENT_CLASSES: ClassVar[set[str]] = {
        "status--mode",
        "status--busy",
        "status--error",
        "status--warning",
        "status--pending",
        "status--position",
    }

    mode: reactive[str] = reactive("")
    message: reactive[str] = reactive("")
    severity: reactive[Severity] = reactive("information")
    pending: reactive[str] = reactive("")
    position: reactive[str] = reactive("")
    busy: reactive[str] = reactive("")

    def __init__(self, mode: str = "") -> None:
        super().__init__()
        self.set_reactive(StatusLine.mode, mode)
        self._frame = 0
        self._spinner: Timer | None = None

    def show(self, message: str, severity: Severity = "information") -> None:
        self.message = message
        self.severity = severity

    def watch_busy(self, busy: str) -> None:
        if busy and self._spinner is None:
            self._spinner = self.set_interval(0.08, self._tick)
        elif not busy and self._spinner is not None:
            self._spinner.stop()
            self._spinner = None

    def _tick(self) -> None:
        self._frame = (self._frame + 1) % len(_SPINNER)
        self.refresh()

    def render(self) -> RenderableType:
        style = self.get_component_rich_style
        left = Text(no_wrap=True, overflow="ellipsis")
        if self.mode:
            left.append(f" {self.mode} ", style("status--mode"))
            left.append(" ")
        if self.busy:
            left.append(f"{_SPINNER[self._frame]} {self.busy}  ", style("status--busy"))
        if self.message:
            severity_class = {"error": "status--error", "warning": "status--warning"}
            component = severity_class.get(self.severity)
            left.append(self.message, style(component) if component else "")
        right = Text(no_wrap=True)
        if self.pending:
            right.append(f"{self.pending}  ", style("status--pending"))
        right.append(f"{self.position} ", style("status--position"))
        grid = Table.grid(expand=True)
        grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
        grid.add_column(justify="right", no_wrap=True)
        grid.add_row(left, right)
        return grid


class TrackingInput(Input):
    """An Input that remembers the last key event it got.

    The screen uses this to find keys that were sent to another widget before
    the focus moved here (see VimScreen.on_key).
    """

    last_key: events.Key | None = None

    def on_key(self, event: events.Key) -> None:
        self.last_key = event


class CommandInput(TrackingInput):
    """An Input that works like vim's command line.

    `<Esc>`, or `<BS>` on an empty line, cancels. `<Up>` and `<Down>` go
    through the history entries that start with the typed text. `<Tab>`
    accepts the completion.
    """

    BINDINGS: ClassVar = [("tab", "complete", "Complete")]

    class Cancelled(Message):
        pass

    def __init__(self) -> None:
        super().__init__(id="command-input", compact=True)
        self.history: list[str] = []
        self._history_index: int | None = None
        self._typed = ""

    def prepare(self, value: str, history: list[str], suggester: Suggester | None) -> None:
        self.history = history
        self.suggester = suggester
        self._history_index = None
        self.value = value
        self.cursor_position = len(value)

    def key_escape(self) -> None:
        self.post_message(self.Cancelled())

    def key_backspace(self) -> None:
        # Input's own binding deletes. It still runs after this.
        if not self.value:
            self.post_message(self.Cancelled())

    def key_up(self) -> None:
        self._walk_history(-1)

    def key_down(self) -> None:
        self._walk_history(1)

    def action_complete(self) -> None:
        # Moving right at the end of the line accepts the suggestion.
        self.cursor_position = len(self.value)
        self.action_cursor_right()

    def _walk_history(self, step: int) -> None:
        if self._history_index is None:
            self._typed = self.value
            self._history_index = len(self.history)
        index = self._history_index + step
        while 0 <= index < len(self.history) and not self.history[index].startswith(self._typed):
            index += step
        if index < 0:
            return
        self._history_index = min(index, len(self.history))
        if self._history_index == len(self.history):
            self.value = self._typed
        else:
            self.value = self.history[self._history_index]
        self.cursor_position = len(self.value)


class CommandLine(Horizontal):
    """The bottom line where `:` commands and `/` searches are typed."""

    DEFAULT_CSS = """
    CommandLine {
        height: 1;
        display: none;
        background: $surface;
        &.-active { display: block; }
        & > Label { width: auto; }
        & > CommandInput { width: 1fr; background: $surface; }
    }
    """

    class Submitted(Message):
        def __init__(self, prompt: str, value: str) -> None:
            super().__init__()
            self.prompt = prompt
            self.value = value

    class Cancelled(Message):
        def __init__(self, prompt: str) -> None:
            super().__init__()
            self.prompt = prompt

    def compose(self) -> ComposeResult:
        yield Label(":", id="command-prompt")
        yield CommandInput()

    @property
    def prompt(self) -> str:
        return str(self.query_one("#command-prompt", Label).content)

    @property
    def is_open(self) -> bool:
        return self.has_class("-active")

    def open(
        self,
        prompt: str,
        value: str = "",
        *,
        history: list[str] | None = None,
        suggester: Suggester | None = None,
    ) -> None:
        self.query_one("#command-prompt", Label).update(prompt)
        command_input = self.query_one(CommandInput)
        command_input.prepare(value, history if history is not None else [], suggester)
        self.add_class("-active")
        # Set the focus now. Widget.focus() waits, and keys typed right after
        # ":" must go to the command line, like a fast ":q<CR>".
        self.screen.set_focus(command_input)

    def close(self) -> None:
        self.remove_class("-active")
        self.query_one(CommandInput).value = ""

    @on(Input.Submitted)
    def _submitted(self, event: Input.Submitted) -> None:
        event.stop()
        prompt = self.prompt
        self.close()
        self.post_message(self.Submitted(prompt, event.value))

    @on(CommandInput.Cancelled)
    def _cancelled(self, event: CommandInput.Cancelled) -> None:
        event.stop()
        prompt = self.prompt
        self.close()
        self.post_message(self.Cancelled(prompt))
