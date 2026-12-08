# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Parse pages from news.ycombinator.com.

We only take what the official API does not give us: the `auth` tokens
in vote, favorite and hide links, the `hmac` in reply forms, the id of
the submit form, and favorites lists. We only look at links, forms and
row ids, which have not changed on HN in years.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urljoin, urlsplit

from hnless.models import HN_URL

_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class Form:
    action: str
    method: str
    fields: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Page:
    links: tuple[str, ...]
    """Absolute URLs of all links, in page order."""
    forms: tuple[Form, ...]
    row_ids: tuple[int, ...]
    """Ids of the stories or comments listed on the page (`tr.athing` rows)."""
    more_link: str | None
    text: str
    """Visible text without the navigation bar, with whitespace collapsed."""
    lead: str = ""
    """Visible text before the first form. HN puts error messages there."""

    def form(self, action: str) -> Form | None:
        return next((f for f in self.forms if f.action == action), None)


class _PageParser(HTMLParser):
    _INVISIBLE = frozenset({"script", "style", "head", "title"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []
        self.forms: list[Form] = []
        self.row_ids: list[int] = []
        self.more_link: str | None = None
        self.text: list[str] = []
        self.lead: list[str] = []
        self._lead_done = False
        self._form: Form | None = None
        self._textarea: str | None = None
        self._invisible = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {name: value or "" for name, value in attrs}
        if tag in self._INVISIBLE or (self._invisible and tag == "span"):
            self._invisible += 1
        elif tag == "span" and "pagetop" in attributes.get("class", "").split():
            self._invisible += 1  # skip the navigation bar
        elif tag == "a" and (href := attributes.get("href")):
            url = urljoin(HN_URL + "/", href)
            self.links.append(url)
            if "morelink" in attributes.get("class", "").split():
                self.more_link = url
        elif tag == "tr" and "athing" in attributes.get("class", "").split():
            if attributes.get("id", "").isdigit():
                self.row_ids.append(int(attributes["id"]))
        elif tag == "form":
            self._lead_done = True
            action = attributes.get("action", "").lstrip("/")
            self._form = Form(action, attributes.get("method", "get").lower())
        elif tag == "br" and "".join(self.lead).strip():
            self._lead_done = True  # the error is on the first line
        elif self._form is not None and tag == "input" and (name := attributes.get("name")):
            if attributes.get("type", "text").lower() not in {"submit", "button"}:
                self._form.fields[name] = attributes.get("value", "")
        elif self._form is not None and tag == "textarea" and (name := attributes.get("name")):
            self._textarea = name
            self._form.fields[name] = ""

    def handle_endtag(self, tag: str) -> None:
        if tag in self._INVISIBLE or (self._invisible and tag == "span"):
            self._invisible = max(0, self._invisible - 1)
        elif tag == "form" and self._form is not None:
            self.forms.append(self._form)
            self._form = None
        elif tag == "textarea":
            self._textarea = None

    def handle_data(self, data: str) -> None:
        if self._textarea is not None and self._form is not None:
            self._form.fields[self._textarea] += data
        elif not self._invisible:
            self.text.append(data)
            if not self._lead_done:
                self.lead.append(data)


def parse_page(html: str) -> Page:
    parser = _PageParser()
    parser.feed(html)
    parser.close()
    if parser._form is not None:  # form without a closing tag
        parser.forms.append(parser._form)
    text = _WHITESPACE.sub(" ", " ".join(parser.text)).strip()
    lead = _WHITESPACE.sub(" ", " ".join(parser.lead)).strip()
    return Page(
        tuple(parser.links),
        tuple(parser.forms),
        tuple(parser.row_ids),
        parser.more_link,
        text,
        lead,
    )


def _split(url: str) -> tuple[str, dict[str, str]]:
    parts = urlsplit(url)
    return parts.path.rsplit("/", 1)[-1], dict(parse_qsl(parts.query))


@dataclass(frozen=True, slots=True)
class ItemControls:
    """The actions HN offers the logged-in user on one item."""

    item_id: int
    upvote: str | None = None
    downvote: str | None = None
    unvote: str | None = None
    fave: str | None = None
    unfave: str | None = None
    hide: str | None = None
    unhide: str | None = None
    flag: str | None = None
    unflag: str | None = None
    reply: Form | None = None

    @property
    def voted(self) -> bool:
        return self.unvote is not None

    @property
    def favorited(self) -> bool:
        return self.unfave is not None


def item_controls(page: Page, item_id: int) -> ItemControls:
    found: dict[str, str] = {}
    for url in page.links:
        path, query = _split(url)
        if query.get("id") != str(item_id) or "auth" not in query:
            continue
        undo = query.get("un") == "t"
        key = None
        if path == "vote":
            key = {"up": "upvote", "down": "downvote", "un": "unvote"}.get(query.get("how", ""))
        elif path in {"fave", "hide", "flag"}:
            key = f"un{path}" if undo else path
        if key is not None:
            found.setdefault(key, url)
    reply = next(
        (
            form
            for form in page.forms
            if form.action == "comment" and form.fields.get("parent") == str(item_id)
        ),
        None,
    )
    return ItemControls(item_id=item_id, reply=reply, **found)


def logout_link(page: Page) -> str | None:
    return next((url for url in page.links if _split(url)[0] == "logout"), None)


def is_login_page(page: Page) -> bool:
    form = page.form("login")
    return form is not None and "pw" in form.fields


def error_message(page: Page, *, limit: int = 200) -> str:
    """Get a readable reason from an HN error page."""
    text = page.lead or page.text or "Hacker News rejected the request"
    return text if len(text) <= limit else text[: limit - 1] + "…"
