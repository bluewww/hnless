# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

from __future__ import annotations

import pytest

from hnless.search import SearchQuery, SearchSyntaxError, SortOrder
from hnless.text import html_to_plain, html_to_rich, plural, time_ago, truncate

COMMENT_HTML = (
    "First paragraph with <i>emphasis</i> and a "
    '<a href="https:&#x2F;&#x2F;example.com&#x2F;a?b=1&amp;c=2" rel="nofollow">link</a>.'
    "<p>&gt; quoted line"
    "<p>Code:<p><pre><code>  def f():\n      return 1\n</code></pre>"
    "Tail &quot;text&quot; it&#x27;s"
)


def test_html_to_rich_paragraphs_and_entities() -> None:
    body = html_to_rich(COMMENT_HTML)
    assert body.plain.split("\n\n") == [
        "First paragraph with emphasis and a link.",
        "> quoted line",
        "Code:",
        "  def f():\n      return 1",
        'Tail "text" it\'s',
    ]
    assert body.links == ("https://example.com/a?b=1&c=2",)


def test_html_to_rich_styles() -> None:
    body = html_to_rich(COMMENT_HTML)
    text = body.text
    emphasis = text.plain.index("emphasis")
    styles = [span for span in text.spans if span.start <= emphasis < span.end]
    assert any("italic" in str(span.style) for span in styles)
    link_start = text.plain.index("link.")
    link_spans = [span for span in text.spans if span.start == link_start]
    assert any("example.com" in str(span.style) for span in link_spans)


def test_relative_links_are_resolved_against_hn() -> None:
    body = html_to_rich('see <a href="item?id=1">this</a>')
    assert body.links == ("https://news.ycombinator.com/item?id=1",)


def test_html_to_plain_handles_none_and_whitespace() -> None:
    assert html_to_plain(None) == ""
    assert html_to_plain("  a\n  b  ") == "a b"


@pytest.mark.parametrize(
    ("delta", "expected"),
    [
        (5, "just now"),
        (60, "1 minute ago"),
        (3 * 3600 + 10, "3 hours ago"),
        (86400 * 2, "2 days ago"),
        (86400 * 400, "1 year ago"),
    ],
)
def test_time_ago(delta: int, expected: str) -> None:
    assert time_ago(1_000_000 - delta, now=1_000_000) == expected


def test_plural_and_truncate() -> None:
    assert plural(1, "point") == "1 point"
    assert plural(2, "point") == "2 points"
    assert truncate("hello   world", 20) == "hello world"
    assert truncate("abcdefghij", 5) == "abcd…"


NOW = 1_700_000_000


def test_search_plain_text_defaults_to_stories() -> None:
    query = SearchQuery.parse("rust async")
    assert query.to_params() == {
        "query": "rust async",
        "page": "0",
        "hitsPerPage": "30",
        "tags": "story",
    }
    assert query.sort is SortOrder.RELEVANCE


def test_search_filters() -> None:
    query = SearchQuery.parse(
        "llvm author:pg type:comment sort:date points>=10 comments<5 after:7d", now=NOW
    )
    params = query.to_params(page=2)
    assert params["query"] == "llvm"
    assert params["tags"] == "comment,author_pg"
    assert params["numericFilters"] == (f"points>=10,num_comments<5,created_at_i>{NOW - 7 * 86400}")
    assert params["page"] == "2"
    assert query.sort.endpoint == "search_by_date"


def test_search_story_filter_implies_comments_and_keeps_urls() -> None:
    query = SearchQuery.parse("story:123 https://example.com")
    assert query.tags == ("comment", "story_123")
    assert query.text == "https://example.com"


def test_search_type_all_and_absolute_dates() -> None:
    query = SearchQuery.parse("type:all before:2020-01-01")
    assert query.tags == ()
    assert query.numeric_filters == ("created_at_i<1577836800",)


@pytest.mark.parametrize("raw", ["type:nope", "sort:sideways", "after:yesterday", "story:abc"])
def test_search_syntax_errors(raw: str) -> None:
    with pytest.raises(SearchSyntaxError):
        SearchQuery.parse(raw)
