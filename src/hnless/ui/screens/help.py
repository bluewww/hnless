# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""The help screen, built from the current keymap."""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass

from rich.console import RenderableType
from rich.table import Table
from rich.text import Text
from textual.app import ComposeResult

from hnless.keymap import ACTIONS, CONTEXTS, format_keys
from hnless.search import SYNTAX_HELP
from hnless.ui.commands import COMMANDS
from hnless.ui.screens.base import VimScreen
from hnless.ui.widgets.bars import TitleBar
from hnless.ui.widgets.virtual_list import VirtualList


@dataclass(frozen=True, slots=True)
class HelpRow:
    keys: str
    text: str = ""
    heading: bool = False


class HelpView(VirtualList[HelpRow]):
    PAGER = True
    MAX_KEY_WIDTH = 28

    @property
    def key_width(self) -> int:
        widest = max((len(row.keys) for row in self.entries if not row.heading), default=0)
        return min(widest, self.MAX_KEY_WIDTH)

    def entry_key(self, entry: HelpRow, index: int) -> Hashable:
        return (entry, self.key_width, index == self.cursor and self.highlight is not None)

    def entry_text(self, entry: HelpRow) -> str:
        return f"{entry.keys} {entry.text}"

    def render_entry(self, entry: HelpRow, index: int) -> RenderableType:
        if entry.heading:
            return self.mark_matches(Text(f"\n{entry.keys}", style=self.palette.accent))
        if not entry.keys:
            return self.mark_matches(Text(entry.text, style="italic"))
        grid = Table.grid(padding=(0, 2))
        grid.add_column(width=self.key_width, overflow="fold")
        grid.add_column(ratio=1)
        keys = self.mark_matches(Text(entry.keys, style="bold"))
        grid.add_row(keys, self.mark_matches(Text(entry.text)))
        return grid


class HelpScreen(VimScreen[None]):
    MODE = "HELP"

    def make_title_bar(self) -> TitleBar:
        return TitleBar(title="Help (q closes, / searches)")

    def compose_body(self) -> ComposeResult:
        yield HelpView()

    def on_mount(self) -> None:
        self.query_one(HelpView).set_entries(self._rows())
        self.update_position()

    def _rows(self) -> list[HelpRow]:
        keymap = self.hn_app.keys.keymap
        rows = [
            HelpRow(
                "",
                "Counts work like in vim: 5j moves down 5, 3gt opens tab 3, 10G goes to "
                "entry 10. You can change any key. Run hnless --dump-config to see how.",
            ),
            HelpRow(
                "",
                "With a mouse, click a tab to open it, double-click an entry to open or "
                "fold it, and use the side buttons to go back and forward like in a browser.",
            ),
        ]
        for context, description in CONTEXTS.items():
            bindings = keymap.keys_for(context)
            if not bindings:
                continue
            rows.append(HelpRow(description, heading=True))
            for action, keys in bindings.items():
                rows.append(HelpRow("  ".join(format_keys(k) for k in keys), ACTIONS[action]))
        rows.append(HelpRow("Commands (type : first)", heading=True))
        rows += [HelpRow(usage, text) for usage, text in COMMANDS.values()]
        rows.append(HelpRow(":<action>", "Run any action by name, like :close_all_folds"))
        rows.append(HelpRow("Search syntax (s)", heading=True))
        rows += [HelpRow(syntax, text) for syntax, text in SYNTAX_HELP]
        return rows

    def action_help(self) -> None:
        self.message("You are reading it")
