# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Vim style key bindings: key notation, contexts, counts and key sequences.

Keys use vim notation (`j`, `gg`, `<C-d>`, `<S-Tab>`, `<CR>`, `<Space>`)
and are bound per context. Each screen uses a list of contexts, most
specific first. So `<CR>` can fold a comment in a thread and open a story
in a list.

KeySequencer turns key presses into (action, count) pairs. It handles
counts (`5j`, `3gt`) and keys that start longer sequences, with a timeout
like vim's `timeoutlen`.

This module does not use Textual, so it is easy to test.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum, auto

KeySeq = tuple[str, ...]

NOP = "<Nop>"
"""Bind a key to this to turn it off in a context."""


class KeyNotationError(ValueError):
    pass


_SPECIAL = {
    "cr": "CR",
    "enter": "CR",
    "return": "CR",
    "esc": "Esc",
    "escape": "Esc",
    "tab": "Tab",
    "bs": "BS",
    "backspace": "BS",
    "space": "Space",
    "lt": "lt",
    "bar": "Bar",
    "bslash": "Bslash",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "home": "Home",
    "end": "End",
    "pageup": "PageUp",
    "pagedown": "PageDown",
    "del": "Del",
    "delete": "Del",
    "insert": "Insert",
    **{f"f{n}": f"F{n}" for n in range(1, 13)},
}
_MODIFIER_ORDER = "CAS"
_LITERALS = {"<": "<lt>", " ": "<Space>", "|": "<Bar>", "\\": "<Bslash>"}


def _compose(mods: set[str], name: str, *, special: bool) -> str:
    """Build a key token from modifier letters and a key name.

    Special names like `CR` and `Tab` are always written in brackets. A
    shifted letter becomes upper case (`<S-x>` is `X`). Ctrl with a letter
    uses lower case, because terminals send the same thing for `<C-D>` and
    `<C-d>`.
    """
    mods = set(mods)
    if not special and name.isalpha():
        if "S" in mods:
            mods.discard("S")
            name = name.upper()
        elif "C" in mods:
            name = name.lower()
    if not mods:
        return f"<{name}>" if special else _LITERALS.get(name, name)
    prefix = "-".join(m for m in _MODIFIER_ORDER if m in mods)
    return f"<{prefix}-{name}>"


def _canonical_special(inner: str) -> str | None:
    """Normalize the text between `<` and `>`. Returns None if it is not a key name."""
    if inner.endswith("--"):  # <C--> is ctrl+minus
        raw_mods, base = inner[:-2].split("-"), "-"
    else:
        *raw_mods, base = inner.split("-")
    if not base:
        return None
    mods = set()
    for mod in filter(None, raw_mods):
        letter = {"M": "A", "D": "A"}.get(mod.upper(), mod.upper())
        if letter not in _MODIFIER_ORDER:
            return None
        mods.add(letter)
    if (name := _SPECIAL.get(base.lower())) is not None:
        return _compose(mods, name, special=True)
    if len(base) == 1:
        return _compose(mods, base, special=False)
    return None


def parse_keys(notation: str) -> KeySeq:
    """Parse vim key notation into key tokens.

    >>> parse_keys("gg")
    ('g', 'g')
    >>> parse_keys("<c-D>za<cr>")
    ('<C-d>', 'z', 'a', '<CR>')
    """
    tokens: list[str] = []
    index = 0
    while index < len(notation):
        char = notation[index]
        if char == "<":
            end = notation.find(">", index + 2)
            if end != -1:
                token = _canonical_special(notation[index + 1 : end])
                if token is not None:
                    tokens.append(token)
                    index = end + 1
                    continue
        tokens.append(_LITERALS.get(char, char))
        index += 1
    if not tokens:
        raise KeyNotationError("empty key sequence")
    return tuple(tokens)


def format_keys(keys: KeySeq) -> str:
    return "".join(keys)


_TEXTUAL_NAMES = {
    "enter": "CR",
    "escape": "Esc",
    "tab": "Tab",
    "backspace": "BS",
    "space": "Space",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "home": "Home",
    "end": "End",
    "pageup": "PageUp",
    "pagedown": "PageDown",
    "delete": "Del",
    "insert": "Insert",
    **{f"f{n}": f"F{n}" for n in range(1, 13)},
}
_TEXTUAL_MODIFIERS = {"ctrl": "C", "alt": "A", "meta": "A", "shift": "S"}


def key_from_textual(key: str, character: str | None) -> str | None:
    """Turn a Textual key event (`event.key`, `event.character`) into a token.

    Printable characters come from `character`, so shifted symbols and non-US
    keyboard layouts work. Other keys are mapped from the key name.
    """
    *mod_names, base = key.split("+")
    mods: set[str] = set()
    for mod_name in mod_names:
        if (mod := _TEXTUAL_MODIFIERS.get(mod_name)) is None:
            return None
        mods.add(mod)
    if not mods & {"C", "A"} and character and len(character) == 1 and character.isprintable():
        return _LITERALS.get(character, character)
    if (name := _TEXTUAL_NAMES.get(base)) is not None:
        return _compose(mods, name, special=True)
    if len(base) == 1:
        return _compose(mods, base, special=False)
    return None


ACTIONS: dict[str, str] = {
    # global
    "command_line": "Open the command line",
    "help": "Show key bindings",
    "back": "Go back (quit on the first screen)",
    "forward": "Go forward again after going back",
    "quit": "Quit",
    "cancel": "Cancel pending keys and clear search highlighting",
    "search_forward": "Search forward in this view",
    "search_backward": "Search backward in this view",
    "search_next": "Repeat the last search",
    "search_prev": "Repeat the last search in the opposite direction",
    "search_hn": "Search Hacker News",
    "refresh": "Reload",
    "goto_home": "Go to the front page",
    "goto_user": "Open a user profile",
    "goto_item": "Open an item by id or URL",
    "submit": "Submit a story",
    "login": "Log in",
    # navigation
    "cursor_down": "Move down",
    "cursor_up": "Move up",
    "goto_top": "Go to the first entry (or entry [count])",
    "goto_bottom": "Go to the last entry (or entry [count])",
    "half_page_down": "Scroll half a page down",
    "half_page_up": "Scroll half a page up",
    "page_down": "Scroll a page down",
    "page_up": "Scroll a page up",
    "scroll_down": "Scroll the view one line down",
    "scroll_up": "Scroll the view one line up",
    "scroll_cursor_top": "Scroll so the cursor is at the top",
    "scroll_cursor_center": "Scroll so the cursor is in the middle",
    "scroll_cursor_bottom": "Scroll so the cursor is at the bottom",
    "cursor_screen_top": "Move to the top of the screen",
    "cursor_screen_middle": "Move to the middle of the screen",
    "cursor_screen_bottom": "Move to the bottom of the screen",
    # item under the cursor
    "open_link": "Open link in the browser",
    "open_hn": "Open on news.ycombinator.com in the browser",
    "open_links": "Pick a link from this item to open",
    "read_article": "Read the article in the reader",
    "view_author": "Show the author's profile",
    "yank_link": "Copy the link",
    "yank_hn_link": "Copy the HN link",
    "upvote": "Upvote / remove vote",
    "favorite": "Favorite / unfavorite",
    # lists
    "open": "Open the comments",
    "hide": "Hide the story on HN",
    # tabs
    "next_tab": "Next tab ([count]gt goes to tab [count])",
    "prev_tab": "Previous tab",
    # threads
    "toggle_fold": "Fold / unfold replies",
    "open_fold": "Unfold replies",
    "close_fold": "Fold replies",
    "fold_or_parent": "Fold, or go to the parent comment",
    "open_all_folds": "Unfold everything",
    "close_all_folds": "Fold everything",
    "next_sibling": "Next sibling comment",
    "prev_sibling": "Previous sibling comment",
    "next_root": "Next top-level comment",
    "prev_root": "Previous top-level comment",
    "goto_parent": "Go to the parent comment",
    "next_new": "Next comment that is new since your last visit",
    "prev_new": "Previous new comment",
    "search_author": "Find comments by the author under the cursor",
    "reply": "Reply",
    "downvote": "Downvote (needs enough karma)",
    "yank_text": "Copy the comment text",
    # search screen
    "edit_query": "Edit the search query",
    # reader
    "open_thread": "Open the comments",
    # link picker
    "choose": "Open the highlighted link",
}

CONTEXTS: dict[str, str] = {
    "global": "Everywhere",
    "navigation": "Moving around",
    "item": "Item under the cursor",
    "list": "Story lists",
    "tabs": "Tabs (feeds, profile sections)",
    "thread": "Comment threads",
    "search": "Search",
    "reader": "Article reader",
    "picker": "Link picker",
}

DEFAULT_BINDINGS: dict[str, dict[str, str]] = {
    "global": {
        ":": "command_line",
        "?": "help",
        "<F1>": "help",
        "q": "back",
        "<C-o>": "back",
        "ZZ": "quit",
        "ZQ": "quit",
        "<C-c>": "quit",
        "<Esc>": "cancel",
        "/": "search_forward",
        "n": "search_next",
        "N": "search_prev",
        "s": "search_hn",
        "R": "refresh",
        "gh": "goto_home",
        "gu": "goto_user",
        "gi": "goto_item",
        "S": "submit",
    },
    "navigation": {
        "j": "cursor_down",
        "<Down>": "cursor_down",
        "<C-n>": "cursor_down",
        "k": "cursor_up",
        "<Up>": "cursor_up",
        "<C-p>": "cursor_up",
        "gg": "goto_top",
        "<Home>": "goto_top",
        "G": "goto_bottom",
        "<End>": "goto_bottom",
        "<C-d>": "half_page_down",
        "<C-u>": "half_page_up",
        "<C-f>": "page_down",
        "<PageDown>": "page_down",
        "<Space>": "page_down",
        "<C-b>": "page_up",
        "<PageUp>": "page_up",
        "<C-e>": "scroll_down",
        "<C-y>": "scroll_up",
        "zt": "scroll_cursor_top",
        "zz": "scroll_cursor_center",
        "zb": "scroll_cursor_bottom",
        "H": "cursor_screen_top",
        "M": "cursor_screen_middle",
        "L": "cursor_screen_bottom",
    },
    "item": {
        "o": "open_link",
        "O": "open_hn",
        "gx": "open_links",
        "v": "read_article",
        "u": "view_author",
        "yy": "yank_link",
        "yh": "yank_hn_link",
        "+": "upvote",
        "f": "favorite",
    },
    "list": {
        "<CR>": "open",
        "l": "open",
        "c": "open",
        "x": "hide",
    },
    "tabs": {
        "gt": "next_tab",
        "<Tab>": "next_tab",
        "gT": "prev_tab",
        "<S-Tab>": "prev_tab",
    },
    "thread": {
        "<CR>": "toggle_fold",
        "za": "toggle_fold",
        "zo": "open_fold",
        "l": "open_fold",
        "zc": "close_fold",
        "h": "fold_or_parent",
        "zR": "open_all_folds",
        "zM": "close_all_folds",
        "J": "next_sibling",
        "K": "prev_sibling",
        "]]": "next_root",
        "[[": "prev_root",
        "gp": "goto_parent",
        "]n": "next_new",
        "[n": "prev_new",
        "*": "search_author",
        "r": "reply",
        "-": "downvote",
        "yc": "yank_text",
    },
    "search": {
        "i": "edit_query",
        "a": "edit_query",
    },
    "reader": {
        "c": "open_thread",
    },
    "picker": {
        "<CR>": "choose",
        "l": "choose",
    },
}


@dataclass(frozen=True, slots=True)
class Lookup:
    action: str | None
    """The bound action (NOP for disabled keys), or None if nothing matched."""
    is_prefix: bool
    """True if longer sequences start with these keys."""


@dataclass
class Keymap:
    bindings: dict[str, dict[KeySeq, str]] = field(default_factory=dict)
    _prefixes: dict[str, set[KeySeq]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._reindex()

    def _reindex(self) -> None:
        self._prefixes = {
            context: {keys[:n] for keys in table for n in range(1, len(keys))}
            for context, table in self.bindings.items()
        }

    @classmethod
    def from_notation(cls, tables: Mapping[str, Mapping[str, str]]) -> Keymap:
        return cls(
            {
                context: {parse_keys(keys): action for keys, action in table.items()}
                for context, table in tables.items()
            }
        )

    @classmethod
    def default(cls) -> Keymap:
        return cls.from_notation(DEFAULT_BINDINGS)

    def merged(self, overrides: Mapping[str, Mapping[str, str]]) -> tuple[Keymap, list[str]]:
        """Return a copy with the user's bindings applied, and a list of warnings."""
        bindings = {context: dict(table) for context, table in self.bindings.items()}
        warnings: list[str] = []
        for context, table in overrides.items():
            if context not in CONTEXTS:
                warnings.append(f"Unknown key context [keys.{context}]")
                continue
            for notation, action in table.items():
                try:
                    keys = parse_keys(notation)
                except KeyNotationError as error:
                    warnings.append(f"[keys.{context}] {notation!r}: {error}")
                    continue
                if action != NOP and action not in ACTIONS:
                    warnings.append(f"[keys.{context}] {notation!r}: unknown action {action!r}")
                    continue
                bindings.setdefault(context, {})[keys] = action
        return Keymap(bindings), warnings

    def lookup(self, keys: KeySeq, contexts: Sequence[str]) -> Lookup:
        action = None
        for context in contexts:
            table = self.bindings.get(context, {})
            if keys in table:
                action = table[keys]
                break
        is_prefix = any(keys in self._prefixes.get(context, ()) for context in contexts)
        return Lookup(action, is_prefix)

    def keys_for(self, context: str) -> dict[str, list[KeySeq]]:
        """Map each action bound in `context` to its keys."""
        result: dict[str, list[KeySeq]] = {}
        for keys, action in self.bindings.get(context, {}).items():
            if action != NOP:
                result.setdefault(action, []).append(keys)
        return result

    def first_key(self, action: str, contexts: Iterable[str]) -> str | None:
        """The first key bound to `action` in `contexts`. Used for hints."""
        for context in contexts:
            for keys, bound in self.bindings.get(context, {}).items():
                if bound == action:
                    return format_keys(keys)
        return None


class Status(Enum):
    PENDING = auto()
    """More keys may follow."""
    MATCHED = auto()
    """Run `action`. It may be NOP."""
    CANCELLED = auto()
    """A pending sequence was cancelled. The key was used."""
    UNMATCHED = auto()
    """Nothing matched. `consumed` tells if the key was part of a sequence."""


@dataclass(frozen=True, slots=True)
class KeyResult:
    status: Status
    action: str | None = None
    count: int | None = None
    consumed: bool = True


_MAX_COUNT = 99_999


class KeySequencer:
    """Collect key presses into vim style `[count]{keys}` commands."""

    def __init__(self, keymap: Keymap) -> None:
        self.keymap = keymap
        self._keys: list[str] = []
        self._count = ""

    @property
    def pending(self) -> str:
        """What was typed so far, like vim's `showcmd`."""
        return self._count + format_keys(tuple(self._keys))

    @property
    def is_pending(self) -> bool:
        return bool(self._keys or self._count)

    def reset(self) -> None:
        self._keys.clear()
        self._count = ""

    def _take_count(self) -> int | None:
        count = min(int(self._count), _MAX_COUNT) if self._count else None
        self.reset()
        return count

    def feed(self, key: str, contexts: Sequence[str]) -> KeyResult:
        if key == "<Esc>" and self.is_pending:
            self.reset()
            return KeyResult(Status.CANCELLED)
        if not self._keys and len(key) == 1 and key.isdigit() and (key != "0" or self._count):
            self._count += key
            return KeyResult(Status.PENDING)
        keys = (*self._keys, key)
        lookup = self.keymap.lookup(keys, contexts)
        if lookup.is_prefix:
            self._keys.append(key)
            return KeyResult(Status.PENDING)
        was_pending = self.is_pending
        count = self._take_count()
        if lookup.action is not None:
            return KeyResult(Status.MATCHED, lookup.action, count)
        return KeyResult(Status.UNMATCHED, consumed=was_pending)

    def timeout(self, contexts: Sequence[str]) -> KeyResult:
        """Finish a pending sequence after `timeoutlen`.

        If the keys typed so far are a full mapping that also starts a longer one
        (like `g` and `gg`), run it. Otherwise drop the keys.
        """
        if not self._keys:
            self.reset()
            return KeyResult(Status.CANCELLED)
        lookup = self.keymap.lookup(tuple(self._keys), contexts)
        count = self._take_count()
        if lookup.action is not None:
            return KeyResult(Status.MATCHED, lookup.action, count)
        return KeyResult(Status.CANCELLED)
