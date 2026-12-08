# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from fakehn import FakeHN
from hnless.api import ActionUnavailable, AuthError, HNClient, HNError, HNWeb
from hnless.api.scrape import error_message, item_controls, logout_link, parse_page
from hnless.cache import MISSING, TTLCache
from hnless.models import Feed, ItemType
from hnless.search import SearchQuery
from hnless.session import SessionStore


def test_item_controls_on_story(fixture_html: dict[str, str]) -> None:
    page = parse_page(fixture_html["item_logged_in"])
    controls = item_controls(page, 41000000)
    assert controls.upvote is not None
    assert "auth=aaa111" in controls.upvote
    assert controls.unvote is None
    assert not controls.voted
    assert controls.hide
    assert controls.fave
    assert not controls.favorited
    assert controls.reply is not None
    assert controls.reply.fields == {
        "parent": "41000000",
        "goto": "item?id=41000000",
        "hmac": "deadbeef",
        "text": "",
    }
    assert (
        logout_link(page)
        == "https://news.ycombinator.com/logout?auth=f00dfeed&goto=item%3Fid%3D41000000"
    )


def test_item_controls_on_voted_comment(fixture_html: dict[str, str]) -> None:
    page = parse_page(fixture_html["item_logged_in"])
    controls = item_controls(page, 41000001)
    assert controls.voted
    assert controls.downvote is not None
    assert controls.reply is None  # replies to comments go through reply?id=
    assert page.row_ids == (41000000, 41000001, 41000002)


def test_error_message_skips_nav_and_forms(fixture_html: dict[str, str]) -> None:
    assert error_message(parse_page(fixture_html["bad_login"])) == "Bad login."
    nav_only = parse_page('<span class="pagetop"><a href="news">Hacker News</a></span>Oops.')
    assert error_message(nav_only) == "Oops."


def test_favorites_page(fixture_html: dict[str, str]) -> None:
    page = parse_page(fixture_html["favorites"])
    assert page.row_ids == (363, 8863)
    assert page.more_link == "https://news.ycombinator.com/favorites?id=pg&p=2"


def test_ttl_cache_expiry_and_lru() -> None:
    now = [0.0]
    cache: TTLCache[int, str | None] = TTLCache(2, ttl=10, clock=lambda: now[0])
    cache.set(1, None)
    assert cache.get(1) is None  # None is a value, not a miss
    cache.set(2, "b")
    cache.get(1)
    cache.set(3, "c")  # removes 2, the least recently used
    assert cache.get(2) is MISSING
    now[0] = 11
    assert cache.get(1) is MISSING


async def test_feed_and_items(hn: FakeHN, http: httpx.AsyncClient) -> None:
    client = HNClient(http)
    ids = await client.feed_ids(Feed.TOP)
    items = await client.items(ids[:3])
    assert [item.type for item in items] == [ItemType.STORY, ItemType.STORY, ItemType.JOB]
    assert items[0].title == "Rust 2.0 released"
    assert await client.item(999_999) is None


async def test_item_requests_are_cached_and_coalesced(hn: FakeHN, http: httpx.AsyncClient) -> None:
    client = HNClient(http)
    story_id = hn.ids["rust"]
    await asyncio.gather(*(client.item(story_id) for _ in range(5)))
    await client.item(story_id)
    item_requests = [r for r in hn.requests if r.url.path == f"/v0/item/{story_id}.json"]
    assert len(item_requests) == 1
    await client.item(story_id, fresh=True)
    item_requests = [r for r in hn.requests if r.url.path == f"/v0/item/{story_id}.json"]
    assert len(item_requests) == 2


async def test_cancelled_caller_does_not_break_other_waiters(
    hn: FakeHN, http: httpx.AsyncClient
) -> None:
    client = HNClient(http)
    first = asyncio.create_task(client.item(hn.ids["rust"]))
    second = asyncio.create_task(client.item(hn.ids["rust"]))
    await asyncio.sleep(0)
    first.cancel()
    item = await second
    assert item is not None
    assert item.id == hn.ids["rust"]


async def test_comment_tree_levels_and_order(hn: FakeHN, http: httpx.AsyncClient) -> None:
    client = HNClient(http)
    story = await client.item(hn.ids["rust"])
    assert story is not None
    snapshots = [p async for p in client.comment_tree(story)]
    assert [s.done for s in snapshots] == [False, False, True]
    roots = snapshots[-1].roots
    # Like on HN, a deleted comment without replies is hidden.
    assert [r.item.by for r in roots] == ["carol", "erin"]
    first = roots[0]
    assert [c.item.by for c in first.walk()] == ["carol", "steve", "dave"]
    assert [c.depth for c in first.walk()] == [0, 1, 2]
    assert snapshots[-1].loaded == 5


async def test_comment_tree_without_comments(hn: FakeHN, http: httpx.AsyncClient) -> None:
    client = HNClient(http)
    job = await client.item(hn.ids["job"])
    assert job is not None
    snapshots = [p async for p in client.comment_tree(job)]
    assert len(snapshots) == 1
    assert snapshots[0].done
    assert snapshots[0].roots == []


async def test_root_story(hn: FakeHN, http: httpx.AsyncClient) -> None:
    client = HNClient(http)
    deep = await client.item(hn.ids["reply"])
    assert deep is not None
    story = await client.root_story(deep)
    assert story.id == hn.ids["rust"]


async def test_user_and_search(hn: FakeHN, http: httpx.AsyncClient) -> None:
    client = HNClient(http)
    user = await client.user("steve")
    assert user is not None
    assert user.karma == 9001
    assert await client.user("nobody") is None
    page = await client.search(SearchQuery.parse("rust"))
    assert [item.title for item in page.items] == ["Rust 2.0 released"]
    comments = await client.search(SearchQuery.parse("type:comment author:steve"))
    assert comments.items[0].is_comment
    assert comments.items[0].story_title == "Rust 2.0 released"
    paged = await client.search(SearchQuery.parse("filler"), page=1, hits_per_page=15)
    assert (paged.page, paged.pages, paged.total, paged.has_more) == (1, 3, 40, True)


async def test_network_errors_become_hnerror(hn: FakeHN, http: httpx.AsyncClient) -> None:
    hn.offline = True
    with pytest.raises(HNError, match="Network error"):
        await HNClient(http).feed_ids(Feed.TOP)


async def test_http_status_errors_become_hnerror() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(500))
    async with httpx.AsyncClient(transport=transport) as http:
        with pytest.raises(HNError, match="HTTP 500"):
            await HNClient(http).item(1)


async def test_login_vote_reply_and_logout(
    hn: FakeHN, http: httpx.AsyncClient, tmp_path: Path
) -> None:
    store = SessionStore(tmp_path / "state" / "session")
    web = HNWeb(http, store)
    assert not web.logged_in
    with pytest.raises(AuthError):
        await web.toggle_upvote(hn.ids["rust"])
    with pytest.raises(AuthError, match="Bad login"):
        await web.login("bluewww", "wrong")
    await web.login("bluewww", "hunter2")
    assert web.username == "bluewww"
    assert store.load() == "bluewww&tok"
    assert (store.path.stat().st_mode & 0o777) == 0o600

    story = hn.ids["rust"]
    assert await web.toggle_upvote(story) is True
    assert hn.votes == {story: "up"}
    assert await web.toggle_upvote(story) is False
    assert hn.votes == {}

    assert await web.toggle_favorite(story) is True
    assert await web.toggle_favorite(story) is False
    await web.hide(story)
    assert hn.hidden == {story}

    await web.reply(hn.ids["first_comment"], "Hello there")
    assert hn.replies == [(hn.ids["first_comment"], "Hello there")]
    with pytest.raises(HNError, match="posting too fast"):
        await web.reply(story, "too fast")

    assert await web.toggle_downvote(hn.ids["first_comment"]) is True  # needs more than 500 karma
    assert hn.votes == {hn.ids["first_comment"]: "down"}
    assert await web.toggle_downvote(hn.ids["first_comment"]) is False
    with pytest.raises(ActionUnavailable, match="karma"):
        await web.toggle_downvote(story)  # stories can't be downvoted
    with pytest.raises(ActionUnavailable):
        await web.hide(hn.ids["first_comment"])

    await web.logout()
    assert not web.logged_in
    assert store.load() is None


async def test_session_is_restored(hn: FakeHN, http: httpx.AsyncClient, tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "session")
    store.save("bluewww&tok")
    web = HNWeb(http, store)
    web.restore()
    assert web.username == "bluewww"
    assert await web.toggle_upvote(hn.ids["ask"]) is True


async def test_expired_session_is_detected(hn: FakeHN, http: httpx.AsyncClient) -> None:
    web = HNWeb(http)
    http.cookies.set("user", "bluewww&expired", domain="news.ycombinator.com", path="/")
    with pytest.raises(AuthError, match="expired"):
        await web.toggle_upvote(hn.ids["ask"])
    assert not web.logged_in


async def test_submit_and_favorites(hn: FakeHN, http: httpx.AsyncClient) -> None:
    web = HNWeb(http)
    await web.login("bluewww", "hunter2")
    location = await web.submit("Show HN: hnless", url="https://example.com")
    assert location == "https://news.ycombinator.com/newest"
    assert hn.submissions[0]["fnid"] == "fn42"
    assert hn.submissions[0]["title"] == "Show HN: hnless"
    with pytest.raises(HNError, match="under 80 characters"):
        await web.submit("")
    ids, more = await web.favorites("steve")
    assert (ids, more) == ([hn.ids["ask"]], False)
