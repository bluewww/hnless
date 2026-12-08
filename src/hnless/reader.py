# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Download a web page and turn its main text into Markdown for the reader.

With `trafilatura` installed (`pip install hnless[reader]`) the result is
best. Without it, a small built-in extractor keeps headings, paragraphs,
lists, quotes and code, and prefers the page's `<article>` or `<main>`.
"""

from __future__ import annotations

import asyncio
import importlib.util
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin

import httpx

from hnless.api.errors import HNError

MAX_BYTES = 5 * 1024 * 1024
_ACCEPT = "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"
_META_CHARSET = re.compile(rb"""<meta[^>]+charset=["']?([\w-]+)""", re.IGNORECASE)
_WHITESPACE = re.compile(r"\s+")
_MARKDOWN_SPECIAL = re.compile(r"([\\`*_\[\]<])")


@dataclass(frozen=True, slots=True)
class Article:
    url: str
    title: str | None
    markdown: str


async def fetch_article(http: httpx.AsyncClient, url: str) -> Article:
    """Download `url` (at most MAX_BYTES) and extract its main text."""
    try:
        async with http.stream(
            "GET", url, follow_redirects=True, headers={"Accept": _ACCEPT}
        ) as response:
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").split(";")[0].strip()
            if content_type and "html" not in content_type and "xml" not in content_type:
                raise HNError(
                    f"Not a web page ({content_type}). Press o to open it in your browser."
                )
            chunks: list[bytes] = []
            size = 0
            async for chunk in response.aiter_bytes():
                chunks.append(chunk)
                size += len(chunk)
                if size >= MAX_BYTES:
                    break
            final_url = str(response.url)
            encoding = response.charset_encoding
    except httpx.HTTPStatusError as error:
        raise HNError(f"The site answered HTTP {error.response.status_code}") from error
    except httpx.HTTPError as error:
        raise HNError(f"Couldn't fetch the article: {error}") from error
    raw = b"".join(chunks)
    if encoding is None and (match := _META_CHARSET.search(raw[:4096])):
        encoding = match.group(1).decode("ascii", "replace")
    try:
        html = raw.decode(encoding or "utf-8", errors="replace")
    except LookupError:
        html = raw.decode("utf-8", errors="replace")
    return await asyncio.to_thread(extract_article, html, final_url)


def extract_article(html: str, url: str) -> Article:
    if importlib.util.find_spec("trafilatura") is not None:
        article = _extract_with_trafilatura(html, url)
        if article is not None:
            return article
    return _extract_builtin(html, url)


def _extract_with_trafilatura(html: str, url: str) -> Article | None:
    import trafilatura

    markdown = trafilatura.extract(
        html,
        url=url,
        output_format="markdown",
        include_formatting=True,
        include_links=True,
        include_tables=True,
        include_images=False,
        favor_recall=True,
    )
    if not markdown:
        return None
    metadata = trafilatura.extract_metadata(html, default_url=url)
    title = metadata.title if metadata is not None else None
    return Article(url, title, markdown)


class _ArticleParser(HTMLParser):
    _SKIP = frozenset(
        {"script", "style", "noscript", "nav", "header", "footer", "aside", "form",
         "svg", "iframe", "button", "select", "template", "figure"}
    )  # fmt: skip
    _BLOCKS = frozenset(
        {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "pre", "blockquote", "dt", "dd"}
    )
    _BOUNDARIES = frozenset(
        {"div", "section", "table", "tr", "td", "ul", "ol", "dl", "body", "br", "hr"}
    )
    _MAIN = frozenset({"article", "main"})
    _INLINE = {"em": "*", "i": "*", "strong": "**", "b": "**"}

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.blocks: list[tuple[bool, str]] = []
        self.title: list[str] = []
        self._buffer: list[str] = []
        self._block: str | None = None
        self._skip = 0
        self._main = 0
        self._pre = 0
        self._in_title = False
        self._hrefs: list[str | None] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag in self._SKIP:
            self._skip += 1
        if self._skip:
            return
        if tag in self._MAIN or attributes.get("role") == "main":
            self._main += 1
        if tag == "title":
            self._in_title = True
        elif tag in self._BLOCKS:
            self._flush()
            self._block = tag
            self._pre += tag == "pre"
        elif tag in self._BOUNDARIES:
            self._flush()
        elif tag in self._INLINE:
            self._buffer.append(self._INLINE[tag])
        elif tag == "code" and not self._pre:
            self._buffer.append("`")
        elif tag == "a":
            href = attributes.get("href")
            self._hrefs.append(urljoin(self.base_url, href) if href else None)
            self._buffer.append("[")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag == "title":
            self._in_title = False
        elif tag in self._INLINE:
            self._buffer.append(self._INLINE[tag])
        elif tag == "code" and not self._pre:
            self._buffer.append("`")
        elif tag == "a" and self._hrefs:
            href = self._hrefs.pop()
            self._buffer.append(f"]({href})" if href else "]")
        elif tag in self._BLOCKS or tag in self._BOUNDARIES:
            self._flush()
            if tag == "pre":
                self._pre = max(0, self._pre - 1)
        if tag in self._MAIN:
            self._main = max(0, self._main - 1)

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._in_title:
            self.title.append(data)
        elif self._pre:
            self._buffer.append(data)
        else:
            self._buffer.append(_MARKDOWN_SPECIAL.sub(r"\\\1", _WHITESPACE.sub(" ", data)))

    def _flush(self) -> None:
        raw = "".join(self._buffer)
        self._buffer.clear()
        block, self._block = self._block, None
        if block == "pre":
            code = raw.strip("\n")
            if code.strip():
                self.blocks.append((self._main > 0, f"```\n{code}\n```"))
            return
        text = raw.strip()
        if not text or text in {"[]", "**", "*"}:
            return
        if block and block[0] == "h" and block[1:].isdigit():
            text = "#" * int(block[1:]) + " " + text
        elif block == "li":
            text = f"- {text}"
        elif block == "blockquote":
            text = f"> {text}"
        self.blocks.append((self._main > 0, text))


def _extract_builtin(html: str, url: str) -> Article:
    parser = _ArticleParser(url)
    parser.feed(html)
    parser.close()
    parser._flush()
    main = [text for in_main, text in parser.blocks if in_main]
    if sum(map(len, main)) < 400:  # no useful <article> or <main>, so use the whole page
        main = [text for _, text in parser.blocks]
    title = _WHITESPACE.sub(" ", "".join(parser.title)).strip() or None
    markdown = "\n\n".join(main) or "*No readable text found on this page.*"
    return Article(url, title, markdown)
