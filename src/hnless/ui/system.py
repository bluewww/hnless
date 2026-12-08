# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Start the web browser and the user's editor."""

from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import webbrowser
from pathlib import Path


def browser_command(template: str, url: str) -> list[str]:
    """Build the command line for the browser from the config.

    `{url}` is replaced with the URL. Without `{url}`, the URL is added at
    the end.
    """
    parts = shlex.split(template)
    if any("{url}" in part for part in parts):
        return [part.replace("{url}", url) for part in parts]
    return [*parts, url]


def spawn_detached(argv: list[str]) -> None:
    """Start a GUI program that is not tied to our terminal."""
    subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def is_console_browser(browser: webbrowser.BaseBrowser) -> bool:
    """True if `webbrowser` would run a text browser like lynx or w3m in our terminal.

    Text browsers are registered as `webbrowser.GenericBrowser`. Graphical
    browsers use background or platform specific classes.
    """
    return isinstance(browser, webbrowser.GenericBrowser) and not isinstance(
        browser, webbrowser.BackgroundBrowser
    )


def editor_command(configured: str | None) -> list[str]:
    editor = configured or os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
    return shlex.split(editor)


def run_editor(argv: list[str], text: str) -> str | None:
    """Edit `text` in a temporary file. Returns None if the editor failed.

    The caller must suspend the TUI first, so the editor gets the terminal.
    """
    fd, name = tempfile.mkstemp(prefix="hnless-", suffix=".md")
    path = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        if subprocess.run([*argv, str(path)], check=False).returncode != 0:
            return None
        return path.read_text(encoding="utf-8")
    finally:
        path.unlink(missing_ok=True)
