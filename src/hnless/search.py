# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Turn search strings into parameters for the Algolia HN Search API.

A search is plain text plus optional `key:value` filters:

    rust async author:pg type:comment sort:date points>100 after:30d

SYNTAX_HELP lists the filters.
"""

from __future__ import annotations

import enum
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime

_TYPE_TAGS = {
    "story": "story",
    "stories": "story",
    "comment": "comment",
    "comments": "comment",
    "ask": "ask_hn",
    "show": "show_hn",
    "job": "job",
    "jobs": "job",
    "poll": "poll",
    "front": "front_page",
    "all": None,
}
_NUMERIC_FIELDS = {"points": "points", "comments": "num_comments"}
_NUMERIC = re.compile(r"^(?P<field>points|comments)(?P<op>>=|<=|>|<|=)(?P<value>\d+)$")
_RELATIVE = re.compile(r"^(?P<amount>\d+)(?P<unit>[hdwmy])$")
_UNIT_SECONDS = {"h": 3600, "d": 86400, "w": 7 * 86400, "m": 30 * 86400, "y": 365 * 86400}


SYNTAX_HELP: tuple[tuple[str, str], ...] = (
    ("words", "Plain text search, for example: rust async"),
    ("type:", "story, comment, ask, show, job, poll, front or all (default: story)"),
    ("author: by:", "Restrict to one user"),
    ("story:<id>", "Comments on one story"),
    ("sort:", "relevance (default) or date"),
    ("points comments", "Compare with > >= < <= =, for example: points>100"),
    ("after: before:", "YYYY-MM-DD or a relative age: 12h 7d 2w 3m 1y"),
)


class SearchSyntaxError(ValueError):
    """Raised for a bad filter. The message is meant for the user."""


class SortOrder(enum.StrEnum):
    RELEVANCE = "relevance"
    DATE = "date"

    @property
    def endpoint(self) -> str:
        return "search_by_date" if self is SortOrder.DATE else "search"


@dataclass(frozen=True, slots=True)
class SearchQuery:
    text: str = ""
    type_tag: str | None = "story"
    author: str | None = None
    story_id: int | None = None
    numeric_filters: tuple[str, ...] = ()
    sort: SortOrder = SortOrder.RELEVANCE

    @classmethod
    def parse(cls, raw: str, *, now: float | None = None) -> SearchQuery:
        words: list[str] = []
        type_tag: str | None = "story"
        author: str | None = None
        story_id: int | None = None
        numeric: list[str] = []
        sort = SortOrder.RELEVANCE
        for token in raw.split():
            key, sep, value = token.partition(":")
            key = key.lower()
            if match := _NUMERIC.match(token.lower()):
                field = _NUMERIC_FIELDS[match["field"]]
                numeric.append(f"{field}{match['op']}{match['value']}")
            elif not sep or not value:
                words.append(token)
            elif key == "type":
                if value.lower() not in _TYPE_TAGS:
                    choices = ", ".join(sorted(_TYPE_TAGS))
                    raise SearchSyntaxError(f"Unknown type {value!r} (expected one of {choices})")
                type_tag = _TYPE_TAGS[value.lower()]
            elif key in {"author", "by"}:
                author = value
            elif key == "story":
                if not value.isdigit():
                    raise SearchSyntaxError(f"story: expects a numeric id, got {value!r}")
                story_id = int(value)
            elif key == "sort":
                sort = _parse_sort(value)
            elif key in {"after", "before"}:
                op = ">" if key == "after" else "<"
                numeric.append(f"created_at_i{op}{_parse_time(value, now)}")
            else:
                words.append(token)  # URLs and other text with a colon
        if story_id is not None and type_tag == "story":
            type_tag = "comment"
        return cls(" ".join(words), type_tag, author, story_id, tuple(numeric), sort)

    @property
    def tags(self) -> tuple[str, ...]:
        tags = []
        if self.type_tag:
            tags.append(self.type_tag)
        if self.author:
            tags.append(f"author_{self.author}")
        if self.story_id is not None:
            tags.append(f"story_{self.story_id}")
        return tuple(tags)

    def to_params(self, *, page: int = 0, hits_per_page: int = 30) -> dict[str, str]:
        params = {"query": self.text, "page": str(page), "hitsPerPage": str(hits_per_page)}
        if self.tags:
            params["tags"] = ",".join(self.tags)
        if self.numeric_filters:
            params["numericFilters"] = ",".join(self.numeric_filters)
        return params

    def describe(self) -> str:
        parts = [repr(self.text) if self.text else "everything"]
        if self.type_tag:
            parts.append(f"type:{self.type_tag}")
        if self.author:
            parts.append(f"by {self.author}")
        parts.extend(self.numeric_filters)
        parts.append(f"sorted by {self.sort.value}")
        return " · ".join(parts)


def _parse_sort(value: str) -> SortOrder:
    value = value.lower()
    if value in {"date", "new", "newest", "recent"}:
        return SortOrder.DATE
    if value in {"relevance", "popular", "popularity", "top"}:
        return SortOrder.RELEVANCE
    raise SearchSyntaxError(f"Unknown sort order {value!r} (expected date or relevance)")


def _parse_time(value: str, now: float | None) -> int:
    if match := _RELATIVE.match(value.lower()):
        seconds = int(match["amount"]) * _UNIT_SECONDS[match["unit"]]
        return int((time.time() if now is None else now) - seconds)
    try:
        return int(datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC).timestamp())
    except ValueError:
        raise SearchSyntaxError(
            f"Bad date {value!r}: use YYYY-MM-DD or a relative age like 7d"
        ) from None
