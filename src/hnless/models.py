# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Data types for Hacker News.

Items are read-only copies of what the API returned. Comment trees use
CommentNode objects, which also hold the fold state of the thread view.
"""

from __future__ import annotations

import enum
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

HN_URL = "https://news.ycombinator.com"


class ItemType(enum.StrEnum):
    STORY = "story"
    COMMENT = "comment"
    JOB = "job"
    POLL = "poll"
    POLLOPT = "pollopt"


class Feed(enum.StrEnum):
    """The story lists of the official API."""

    TOP = "top"
    NEW = "new"
    BEST = "best"
    ASK = "ask"
    SHOW = "show"
    JOBS = "jobs"

    @property
    def endpoint(self) -> str:
        return {Feed.JOBS: "jobstories"}.get(self, f"{self.value}stories")

    @property
    def label(self) -> str:
        return self.value.capitalize()


def _int_tuple(values: object) -> tuple[int, ...]:
    if not isinstance(values, list):
        return ()
    return tuple(int(v) for v in values)


@dataclass(frozen=True, slots=True)
class Item:
    """A story, comment, job, poll or poll option."""

    id: int
    type: ItemType
    by: str | None = None
    time: int = 0
    title: str | None = None
    url: str | None = None
    text: str | None = None
    """The body in HN's HTML (comments, Ask HN posts, jobs)."""
    score: int = 0
    descendants: int | None = None
    kids: tuple[int, ...] = ()
    parent: int | None = None
    poll: int | None = None
    parts: tuple[int, ...] = ()
    deleted: bool = False
    dead: bool = False
    story_id: int | None = None
    """The story this item belongs to, if known. Search results have it."""
    story_title: str | None = None

    @classmethod
    def from_firebase(cls, data: Mapping[str, Any]) -> Item:
        """Build an item from the official API."""
        try:
            kind = ItemType(data.get("type", "story"))
        except ValueError:
            kind = ItemType.STORY
        return cls(
            id=int(data["id"]),
            type=kind,
            by=data.get("by"),
            time=int(data.get("time", 0)),
            title=data.get("title"),
            url=data.get("url") or None,
            text=data.get("text") or None,
            score=int(data.get("score", 0)),
            descendants=data.get("descendants"),
            kids=_int_tuple(data.get("kids")),
            parent=data.get("parent"),
            poll=data.get("poll"),
            parts=_int_tuple(data.get("parts")),
            deleted=bool(data.get("deleted", False)),
            dead=bool(data.get("dead", False)),
        )

    @classmethod
    def from_algolia(cls, hit: Mapping[str, Any]) -> Item:
        """Build an item from an Algolia search result.

        Search results have no `kids`. Load the item from the official API before
        showing its comments.
        """
        tags = set(hit.get("_tags") or ())
        is_comment = "comment" in tags or hit.get("comment_text") is not None
        if is_comment:
            kind = ItemType.COMMENT
        elif "job" in tags:
            kind = ItemType.JOB
        elif "poll" in tags:
            kind = ItemType.POLL
        else:
            kind = ItemType.STORY
        story_id = hit.get("story_id")
        return cls(
            id=int(hit["objectID"]),
            type=kind,
            by=hit.get("author"),
            time=int(hit.get("created_at_i") or 0),
            title=hit.get("title"),
            url=hit.get("url") or None,
            text=hit.get("comment_text") or hit.get("story_text") or None,
            score=int(hit.get("points") or 0),
            descendants=hit.get("num_comments"),
            parent=hit.get("parent_id"),
            story_id=int(story_id) if story_id is not None else None,
            story_title=hit.get("story_title"),
        )

    @property
    def hn_url(self) -> str:
        return f"{HN_URL}/item?id={self.id}"

    @property
    def link(self) -> str:
        """The item's URL, or its HN page for text posts."""
        return self.url or self.hn_url

    @property
    def domain(self) -> str | None:
        if not self.url:
            return None
        host = urlsplit(self.url).hostname or ""
        return host.removeprefix("www.") or None

    @property
    def created(self) -> datetime:
        return datetime.fromtimestamp(self.time, tz=UTC)

    @property
    def is_comment(self) -> bool:
        return self.type is ItemType.COMMENT

    @property
    def comment_count(self) -> int:
        return self.descendants or 0

    @property
    def display_title(self) -> str:
        if self.title:
            return self.title
        if self.deleted:
            return "[deleted]"
        return self.story_title or f"Item {self.id}"


@dataclass(frozen=True, slots=True)
class User:
    id: str
    created: int
    karma: int
    about: str | None = None
    submitted: tuple[int, ...] = ()

    @classmethod
    def from_firebase(cls, data: Mapping[str, Any]) -> User:
        return cls(
            id=str(data["id"]),
            created=int(data.get("created", 0)),
            karma=int(data.get("karma", 0)),
            about=data.get("about") or None,
            submitted=_int_tuple(data.get("submitted")),
        )

    @property
    def hn_url(self) -> str:
        return f"{HN_URL}/user?id={self.id}"


@dataclass(eq=False, slots=True)
class CommentNode:
    """A comment in a thread, with its replies and fold state."""

    item: Item
    depth: int
    parent: CommentNode | None = None
    children: list[CommentNode] = field(default_factory=list)
    collapsed: bool = False

    @property
    def id(self) -> int:
        return self.item.id

    def walk(self) -> Iterator[CommentNode]:
        """Yield this node and all nodes below it, in display order."""
        stack = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children))

    def descendant_count(self) -> int:
        return sum(1 for _ in self.walk()) - 1

    def ancestors(self) -> Iterator[CommentNode]:
        node = self.parent
        while node is not None:
            yield node
            node = node.parent


@dataclass(frozen=True, slots=True)
class SearchPage:
    items: tuple[Item, ...]
    page: int
    pages: int
    total: int

    @property
    def has_more(self) -> bool:
        return self.page + 1 < self.pages
