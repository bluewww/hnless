# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Commands typed after `:`."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from textual.suggester import Suggester

from hnless import __version__
from hnless.keymap import ACTIONS
from hnless.models import Feed

if TYPE_CHECKING:
    from hnless.ui.screens.base import VimScreen

COMMANDS: dict[str, tuple[str, str]] = {
    "quit": (":q[uit]", "Quit hnless"),
    "top": (":top :new :best :ask :show :jobs", "Switch to a feed"),
    "item": (":item <id|url>", "Open an item (story or comment) by id or HN URL"),
    "user": (":user <name>", "Open a user profile"),
    "search": (":s[earch] [query]", "Search Hacker News"),
    "refresh": (":e[dit]  :refresh", "Reload the current view"),
    "login": (":login [user]", "Log in"),
    "logout": (":logout", "Log out and forget the session"),
    "submit": (":submit", "Submit a story"),
    "colorscheme": (":colo[rscheme] [name]", "Change the theme (Tab completes names)"),
    "nohlsearch": (":noh[lsearch]", "Clear search highlighting"),
    "help": (":h[elp]", "Show this help"),
    "version": (":version", "Show the version"),
    "<n>": (":<n>", "Go to entry <n>"),
}

ALIASES = {
    "q": "quit",
    "qa": "quit",
    "qall": "quit",
    "quitall": "quit",
    "x": "quit",
    "xa": "quit",
    "wq": "quit",
    "exit": "quit",
    "e": "refresh",
    "edit": "refresh",
    "reload": "refresh",
    "s": "search",
    "h": "help",
    "colo": "colorscheme",
    "noh": "nohlsearch",
    "open": "item",
}

FEEDS = {feed.value: feed for feed in Feed} | {"front": Feed.TOP, "job": Feed.JOBS}


def parse_item_reference(text: str) -> int | None:
    """Read an item id from `12345` or from a URL with `?id=12345`."""
    text = text.strip()
    if text.isdigit():
        return int(text)
    values = parse_qs(urlsplit(text).query).get("id", [])
    return int(values[0]) if values and values[0].isdigit() else None


def parse_user_reference(text: str) -> str | None:
    text = text.strip()
    if "://" in text or "?" in text:
        values = parse_qs(urlsplit(text).query).get("id", [])
        return values[0] if values else None
    return text or None


async def run_command(screen: VimScreen[Any], line: str) -> None:
    app = screen.hn_app
    name, _, argument = line.strip().partition(" ")
    argument = argument.strip()
    name = name.rstrip("!")
    if name.isdigit():
        screen.nav.nav_goto(int(name) - 1)
        return
    command = ALIASES.get(name, name)
    if command == "quit":
        app.exit()
    elif command == "help":
        app.action_help()
    elif command == "refresh":
        await screen.run_vim_action("refresh", None)
    elif command in FEEDS or command == "feed":
        feed = FEEDS.get(argument if command == "feed" else command)
        if feed is None:
            screen.message(f"Unknown feed {argument!r}", "error")
        else:
            app.open_feed(feed)
    elif command == "item":
        if (item_id := parse_item_reference(argument)) is None:
            screen.message("E471: :item needs an item id or HN URL", "error")
        else:
            app.open_item(item_id)
    elif command == "user":
        if (username := parse_user_reference(argument)) is None:
            screen.message("E471: :user needs a username", "error")
        else:
            app.open_user(username)
    elif command == "search":
        app.open_search(argument)
    elif command == "login":
        app.login(argument)
    elif command == "logout":
        app.logout()
    elif command == "submit":
        app.action_submit()
    elif command == "colorscheme":
        if not argument:
            screen.message(app.theme)
        elif argument in app.available_themes:
            app.theme = argument
        else:
            screen.message(f"E185: Cannot find color scheme '{argument}'", "error")
    elif command == "nohlsearch":
        screen.nav.set_highlight(None)
    elif command == "version":
        screen.message(f"hnless {__version__}")
    elif command in ACTIONS:
        await screen.run_vim_action(command, int(argument) if argument.isdigit() else None)
    else:
        screen.message(f"E492: Not an editor command: {line.strip()}", "error")


class CommandSuggester(Suggester):
    """Inline completion for commands, feeds and color schemes."""

    def __init__(self, screen: VimScreen[Any]) -> None:
        super().__init__(use_cache=False, case_sensitive=True)
        self._screen = screen

    async def get_suggestion(self, value: str) -> str | None:
        name, space, argument = value.partition(" ")
        if not space:
            names = [*COMMANDS, *FEEDS, *ALIASES, *ACTIONS]
            candidates = [n for n in names if n.startswith(name) and n != "<n>"]
        elif ALIASES.get(name, name) == "colorscheme":
            themes = sorted(self._screen.app.available_themes)
            candidates = [f"{name} {theme}" for theme in themes if theme.startswith(argument)]
        elif name == "feed":
            candidates = [f"feed {feed}" for feed in FEEDS if feed.startswith(argument)]
        else:
            return None
        return next((c for c in candidates if c != value), None) if value else None
