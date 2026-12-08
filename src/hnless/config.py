# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""User configuration, read from `config.toml` in the config directory.

Run `hnless --dump-config` to print a file with all options, default keys
and actions.
"""

from __future__ import annotations

import json
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import platformdirs

from hnless.keymap import ACTIONS, CONTEXTS, Keymap, format_keys

APP_NAME = "hnless"


def config_path() -> Path:
    if override := os.environ.get("HNLESS_CONFIG"):
        return Path(override).expanduser()
    return platformdirs.user_config_path(APP_NAME) / "config.toml"


def state_dir() -> Path:
    """Directory for the session and history (`$XDG_STATE_HOME/hnless` on Linux)."""
    return platformdirs.user_state_path(APP_NAME)


@dataclass(frozen=True, slots=True)
class Option:
    type: type
    help: str
    minimum: int | None = None
    maximum: int | None = None


OPTIONS: dict[str, Option] = {
    "theme": Option(str, "Textual theme name. :colorscheme lists them"),
    "browser": Option(
        str, 'Command to open links, like "firefox" or "w3m {url}". Default: system browser'
    ),
    "browser_in_terminal": Option(
        bool, "The browser runs in the terminal, so hnless pauses while it runs"
    ),
    "editor": Option(str, "Editor for replies. Default: $VISUAL, then $EDITOR, then vi"),
    "show_dead": Option(bool, "Show dead comments, like the showdead setting on HN"),
    "timeoutlen": Option(int, "Milliseconds to wait for the next key of a sequence", 0, 10_000),
    "page_size": Option(int, "Stories loaded per page", 5, 100),
    "mouse": Option(bool, "Enable mouse support"),
}


@dataclass(frozen=True, slots=True)
class Config:
    theme: str = "hacker-news"
    browser: str | None = None
    browser_in_terminal: bool = False
    editor: str | None = None
    show_dead: bool = False
    timeoutlen: int = 1000
    page_size: int = 30
    mouse: bool = True
    keymap: Keymap = field(default_factory=Keymap.default)


def _check(name: str, value: Any) -> str | None:
    option = OPTIONS[name]
    if option.type is int:
        if not isinstance(value, int) or isinstance(value, bool):
            return f"{name} must be an integer"
        if option.minimum is not None and value < option.minimum:
            return f"{name} must be at least {option.minimum}"
        if option.maximum is not None and value > option.maximum:
            return f"{name} must be at most {option.maximum}"
    elif not isinstance(value, option.type):
        return f"{name} must be a {option.type.__name__}"
    return None


def parse_config(data: Mapping[str, Any]) -> tuple[Config, list[str]]:
    """Build a Config from parsed TOML. Bad entries are skipped and returned as warnings."""
    warnings: list[str] = []
    values: dict[str, Any] = {}
    for name, value in data.items():
        if name == "keys":
            continue
        if name not in OPTIONS:
            warnings.append(f"Unknown option {name!r}")
        elif (problem := _check(name, value)) is not None:
            warnings.append(problem)
        else:
            values[name] = value
    config = replace(Config(), **values)
    keys = data.get("keys", {})
    if not isinstance(keys, Mapping) or not all(
        isinstance(table, Mapping) and all(isinstance(v, str) for v in table.values())
        for table in keys.values()
    ):
        warnings.append('[keys] must contain tables like [keys.navigation] with "key" = "action"')
        return config, warnings
    keymap, key_warnings = config.keymap.merged(keys)
    return replace(config, keymap=keymap), warnings + key_warnings


def load_config(path: Path | None = None) -> tuple[Config, list[str]]:
    path = path or config_path()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Config(), []
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        return Config(), [f"{path}: {error}"]
    config, warnings = parse_config(data)
    return config, [f"{path}: {warning}" for warning in warnings]


def _toml(value: object) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    return json.dumps(value, ensure_ascii=False)


def dump_default_config() -> str:
    """Return a commented config file with all options, keys and actions."""
    defaults = Config()
    lines = [
        "# hnless configuration",
        f"# Location: {config_path()}  (override with $HNLESS_CONFIG or --config)",
        "#",
        "# All values below are the defaults. Uncomment what you want to change.",
        "",
    ]
    for name, option in OPTIONS.items():
        default = getattr(defaults, name)
        value = _toml(default if default is not None else "")
        lines.append(f"# {option.help}")
        lines.append(f"# {name} = {value}")
        lines.append("")
    lines += [
        "# Key bindings use vim notation: j, gg, <C-d>, <S-Tab>, <CR>, <Space>, <lt>.",
        '# Bind a key to "<Nop>" to disable it. Counts work as in vim (5j, 3gt, 10G).',
        "# The more specific context wins: [keys.thread] wins over [keys.item],",
        "# which wins over [keys.navigation] and [keys.global].",
        "",
    ]
    for context, description in CONTEXTS.items():
        lines.append(f"# [keys.{context}]  # {description}")
        for keys, action in defaults.keymap.bindings.get(context, {}).items():
            entry = f"{_toml(format_keys(keys))} = {_toml(action)}"
            lines.append(f"# {entry:<38} # {ACTIONS[action]}")
        lines.append("")
    lines.append("# All actions:")
    lines += [f"#   {name:<22} {description}" for name, description in ACTIONS.items()]
    return "\n".join(lines) + "\n"
