# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Text helpers: HN's HTML to Rich text, relative times, plurals."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin

from rich.style import Style
from rich.text import Text

from hnless.models import HN_URL

_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class TextStyles:
    """Styles used when converting comment HTML."""

    link: Style = field(default_factory=lambda: Style(underline=True))
    code: Style = field(default_factory=lambda: Style(dim=True))
    quote: Style = field(default_factory=lambda: Style(italic=True, dim=True))


@dataclass(frozen=True, slots=True)
class RichBody:
    text: Text
    links: tuple[str, ...]

    @property
    def plain(self) -> str:
        return self.text.plain


class _HNHTMLParser(HTMLParser):
    """Convert the HTML that HN uses (p, i, a, pre, code) to Rich text."""

    _INLINE_STYLES = {
        "i": Style(italic=True),
        "em": Style(italic=True),
        "b": Style(bold=True),
        "strong": Style(bold=True),
        "u": Style(underline=True),
    }

    def __init__(self, styles: TextStyles) -> None:
        super().__init__(convert_charrefs=True)
        self.styles = styles
        self.text = Text()
        self.links: list[str] = []
        self._stack: list[tuple[str, Style]] = []
        self._pre_depth = 0

    def _current_style(self) -> Style | None:
        if not self._stack:
            return None
        return Style.combine(style for _, style in self._stack)

    def _paragraph_break(self) -> None:
        plain = self.text.plain
        if not plain:
            return
        missing = 2 - (len(plain) - len(plain.rstrip("\n")))
        if missing > 0:
            self.text.append("\n" * missing)

    def _push(self, tag: str, style: Style) -> None:
        self._stack.append((tag, style))

    def _pop(self, tag: str) -> None:
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                del self._stack[index]
                return

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "p":
            self._paragraph_break()
        elif tag == "br":
            self.text.append("\n")
        elif tag == "pre":
            self._paragraph_break()
            self._pre_depth += 1
            self._push(tag, self.styles.code)
        elif tag == "code":
            self._push(tag, self.styles.code)
        elif tag == "a":
            href = urljoin(HN_URL + "/", dict(attrs).get("href") or "")
            style = self.styles.link
            if href.startswith(("http://", "https://")):
                style = style + Style(link=href)
                if href not in self.links:
                    self.links.append(href)
            self._push(tag, style)
        elif tag in self._INLINE_STYLES:
            self._push(tag, self._INLINE_STYLES[tag])

    def handle_endtag(self, tag: str) -> None:
        if tag == "pre":
            self._pre_depth = max(0, self._pre_depth - 1)
            self._pop(tag)
            self._paragraph_break()
        else:
            self._pop(tag)

    def handle_data(self, data: str) -> None:
        if not self._pre_depth:
            data = _WHITESPACE.sub(" ", data)
            plain = self.text.plain
            if not plain or plain.endswith("\n"):
                data = data.lstrip()
        if data:
            self.text.append(data, style=self._current_style())

    def result(self) -> RichBody:
        self.close()
        text = self.text
        text.rstrip()
        offset = 0
        for line in text.plain.split("\n"):
            if line.lstrip().startswith(">"):
                text.stylize(self.styles.quote, offset, offset + len(line))
            offset += len(line) + 1
        return RichBody(text, tuple(self.links))


_DEFAULT_STYLES = TextStyles()


def html_to_rich(html: str | None, styles: TextStyles = _DEFAULT_STYLES) -> RichBody:
    """Convert comment HTML to styled Rich text, plus the links in it."""
    parser = _HNHTMLParser(styles)
    parser.feed(html or "")
    return parser.result()


def html_to_plain(html: str | None) -> str:
    """Convert comment HTML to plain text. Paragraphs are separated by blank lines."""
    return html_to_rich(html).plain


_UNITS = (
    ("year", 365 * 86400),
    ("month", 30 * 86400),
    ("day", 86400),
    ("hour", 3600),
    ("minute", 60),
)


def plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def time_ago(timestamp: int, now: float | None = None) -> str:
    """Format a UNIX time like HN does, for example `3 hours ago`."""
    delta = max(0, int((time.time() if now is None else now) - timestamp))
    for unit, seconds in _UNITS:
        if delta >= seconds:
            return f"{plural(delta // seconds, unit)} ago"
    return "just now"


def truncate(text: str, limit: int) -> str:
    """Cut `text` to at most `limit` characters, ending with an ellipsis."""
    text = _WHITESPACE.sub(" ", text).strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"
