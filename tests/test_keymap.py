# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

from __future__ import annotations

import pytest

from hnless.keymap import (
    ACTIONS,
    DEFAULT_BINDINGS,
    NOP,
    Keymap,
    KeyNotationError,
    KeySequencer,
    Status,
    key_from_textual,
    parse_keys,
)


@pytest.mark.parametrize(
    ("notation", "expected"),
    [
        ("j", ("j",)),
        ("gg", ("g", "g")),
        ("<C-d>", ("<C-d>",)),
        ("<c-D>", ("<C-d>",)),
        ("<S-Tab>", ("<S-Tab>",)),
        ("<s-tab>", ("<S-Tab>",)),
        ("<cr>", ("<CR>",)),
        ("<Enter>", ("<CR>",)),
        ("<Space>", ("<Space>",)),
        (" ", ("<Space>",)),
        ("<S-x>", ("X",)),
        ("<C-S-x>", ("<C-X>",)),
        ("<M-j>", ("<A-j>",)),
        ("<lt>", ("<lt>",)),
        ("<", ("<lt>",)),
        ("<foo>", ("<lt>", "f", "o", "o", ">")),
        ("]]", ("]", "]")),
        ("za<CR>", ("z", "a", "<CR>")),
        ("<C-->", ("<C-->",)),
        ("<F1>", ("<F1>",)),
    ],
)
def test_parse_keys(notation: str, expected: tuple[str, ...]) -> None:
    assert parse_keys(notation) == expected


def test_parse_keys_rejects_empty() -> None:
    with pytest.raises(KeyNotationError):
        parse_keys("")


@pytest.mark.parametrize(
    ("key", "character", "expected"),
    [
        ("j", "j", "j"),
        ("J", "J", "J"),
        ("shift+j", "J", "J"),
        ("colon", ":", ":"),
        ("ctrl+d", None, "<C-d>"),
        ("ctrl+shift+x", None, "<C-X>"),
        ("enter", None, "<CR>"),
        ("escape", "\x1b", "<Esc>"),
        ("tab", "\t", "<Tab>"),
        ("shift+tab", None, "<S-Tab>"),
        ("space", " ", "<Space>"),
        ("less_than_sign", "<", "<lt>"),
        ("pagedown", None, "<PageDown>"),
        ("alt+j", "j", "<A-j>"),
        ("hyper+j", "j", None),
        ("f1", None, "<F1>"),
    ],
)
def test_key_from_textual(key: str, character: str | None, expected: str | None) -> None:
    assert key_from_textual(key, character) == expected


def test_textual_and_notation_agree_for_every_default_binding() -> None:
    """Every default key must be typeable, so every token must be in normal form."""
    for table in DEFAULT_BINDINGS.values():
        for notation in table:
            for token in parse_keys(notation):
                assert parse_keys(token) == (token,)


def test_default_bindings_reference_known_actions() -> None:
    for table in DEFAULT_BINDINGS.values():
        for action in table.values():
            assert action in ACTIONS


def test_no_default_binding_is_both_action_and_prefix() -> None:
    """A default key that is also the start of another would make users wait for timeoutlen."""
    keymap = Keymap.default()
    screen_contexts = [
        ("tabs", "list", "item", "navigation", "global"),
        ("search", "list", "item", "navigation", "global"),
        ("thread", "item", "navigation", "global"),
        ("reader", "navigation", "global"),
        ("picker", "navigation", "global"),
    ]
    for contexts in screen_contexts:
        for context in contexts:
            for keys in keymap.bindings[context]:
                lookup = keymap.lookup(keys, contexts)
                assert not (lookup.action and lookup.is_prefix), (contexts, keys)


CTX = ("thread", "item", "navigation", "global")


def feed(seq: KeySequencer, keys: str, contexts: tuple[str, ...] = CTX) -> list[Status]:
    return [seq.feed(token, contexts).status for token in parse_keys(keys)]


def test_single_key_matches() -> None:
    seq = KeySequencer(Keymap.default())
    result = seq.feed("j", CTX)
    assert (result.status, result.action, result.count) == (Status.MATCHED, "cursor_down", None)


def test_count_prefix() -> None:
    seq = KeySequencer(Keymap.default())
    assert feed(seq, "12")[-1] is Status.PENDING
    assert seq.pending == "12"
    result = seq.feed("j", CTX)
    assert (result.action, result.count) == ("cursor_down", 12)
    assert seq.pending == ""


def test_zero_is_not_a_count_start() -> None:
    seq = KeySequencer(Keymap.default())
    assert seq.feed("0", CTX).status is Status.UNMATCHED
    feed(seq, "10")
    assert seq.pending == "10"


def test_multi_key_sequence_with_count() -> None:
    seq = KeySequencer(Keymap.default())
    feed(seq, "3g")
    assert seq.pending == "3g"
    result = seq.feed("g", CTX)
    assert (result.action, result.count) == ("goto_top", 3)


def test_context_priority() -> None:
    seq = KeySequencer(Keymap.default())
    assert seq.feed("<CR>", CTX).action == "toggle_fold"
    assert seq.feed("<CR>", ("list", "item", "navigation", "global")).action == "open"


def test_unknown_sequence_is_consumed_only_if_pending() -> None:
    seq = KeySequencer(Keymap.default())
    alone = seq.feed("<Right>", CTX)
    assert alone.status is Status.UNMATCHED
    assert not alone.consumed
    seq.feed("g", CTX)
    after_prefix = seq.feed("q", CTX)
    assert after_prefix.status is Status.UNMATCHED
    assert after_prefix.consumed
    assert seq.pending == ""


def test_escape_cancels_pending() -> None:
    seq = KeySequencer(Keymap.default())
    feed(seq, "5z")
    assert seq.feed("<Esc>", CTX).status is Status.CANCELLED
    assert not seq.is_pending
    # With nothing pending, <Esc> is a normal key.
    assert seq.feed("<Esc>", CTX).action == "cancel"


def test_timeout_resolves_ambiguous_prefix() -> None:
    keymap, warnings = Keymap.default().merged({"global": {"g": "goto_home"}})
    assert warnings == []
    seq = KeySequencer(keymap)
    assert seq.feed("g", CTX).status is Status.PENDING
    result = seq.timeout(CTX)
    assert (result.status, result.action) == (Status.MATCHED, "goto_home")


def test_timeout_drops_incomplete_prefix() -> None:
    seq = KeySequencer(Keymap.default())
    seq.feed("z", CTX)
    assert seq.timeout(CTX).status is Status.CANCELLED
    assert not seq.is_pending


def test_overrides_and_nop() -> None:
    keymap, warnings = Keymap.default().merged(
        {
            "navigation": {"<C-j>": "cursor_down", "j": NOP},
            "nonsense": {"x": "quit"},
            "global": {"Q": "not_an_action", "": "quit"},
        }
    )
    assert len(warnings) == 3
    seq = KeySequencer(keymap)
    assert seq.feed("<C-j>", CTX).action == "cursor_down"
    assert seq.feed("j", CTX).action == NOP


def test_keys_for_lists_bindings_per_action() -> None:
    keys = Keymap.default().keys_for("navigation")
    assert ("j",) in keys["cursor_down"]
    assert ("<Down>",) in keys["cursor_down"]
    assert Keymap.default().first_key("command_line", ["global"]) == ":"
