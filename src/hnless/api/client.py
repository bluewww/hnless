# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Read-only access to Hacker News.

Uses the official API (https://github.com/HackerNews/API) and Algolia
search (https://hn.algolia.com/api).
"""

from __future__ import annotations

import asyncio
import functools
import logging
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from hnless.api.errors import HNError
from hnless.cache import MISSING, TTLCache
from hnless.models import CommentNode, Feed, Item, ItemType, SearchPage, User
from hnless.search import SearchQuery

log = logging.getLogger(__name__)

FIREBASE_URL = "https://hacker-news.firebaseio.com/v0"
ALGOLIA_URL = "https://hn.algolia.com/api/v1"


@dataclass(slots=True)
class CommentProgress:
    """The comment tree so far. One is yielded per level of the tree."""

    roots: list[CommentNode]
    loaded: int
    done: bool


async def get_json(http: httpx.AsyncClient, url: str, **kwargs: Any) -> Any:
    """GET `url` and decode the JSON. Raises HNError on any failure."""
    host = urlsplit(url).hostname
    try:
        response = await http.get(url, **kwargs)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as error:
        raise HNError(f"{host} answered HTTP {error.response.status_code}") from error
    except httpx.TimeoutException as error:
        raise HNError(f"Timed out talking to {host}") from error
    except httpx.HTTPError as error:
        raise HNError(f"Network error talking to {host}: {error}") from error
    except ValueError as error:
        raise HNError(f"{host} sent an invalid response") from error


class HNClient:
    """Fetch and cache items, users, feeds and search results.

    At most `max_concurrency` item requests run at once. Requests for an item
    that is already being fetched share one request.
    """

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        max_concurrency: int = 24,
        cache_ttl: float = 120.0,
        cache_size: int = 20_000,
    ) -> None:
        self._http = http
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._items: TTLCache[int, Item | None] = TTLCache(cache_size, cache_ttl)
        self._in_flight: dict[int, asyncio.Task[Item | None]] = {}

    def close(self) -> None:
        """Cancel requests that are still running. Call this before closing the HTTP client."""
        for task in self._in_flight.values():
            task.cancel()

    async def item(self, item_id: int, *, fresh: bool = False) -> Item | None:
        """Fetch one item. Returns None if it does not exist."""
        if not fresh and (cached := self._items.get(item_id)) is not MISSING:
            return cached
        task = self._in_flight.get(item_id)
        if task is None:
            # Run the fetch in its own task. If one caller is cancelled (for example
            # because its screen was closed), the others still get the result.
            task = asyncio.create_task(self._fetch_item(item_id), name=f"hn-item-{item_id}")
            self._in_flight[item_id] = task
            task.add_done_callback(functools.partial(self._fetch_done, item_id))
        return await asyncio.shield(task)

    async def _fetch_item(self, item_id: int) -> Item | None:
        async with self._semaphore:
            data = await get_json(self._http, f"{FIREBASE_URL}/item/{item_id}.json")
        item = Item.from_firebase(data) if data else None
        self._items.set(item_id, item)
        return item

    def _fetch_done(self, item_id: int, task: asyncio.Task[Item | None]) -> None:
        if self._in_flight.get(item_id) is task:
            del self._in_flight[item_id]
        if not task.cancelled():
            task.exception()  # mark the error as seen; each waiter raises it

    async def items(self, ids: Iterable[int], *, fresh: bool = False) -> list[Item]:
        """Fetch several items at once. Keeps the order and drops missing items."""
        results = await asyncio.gather(*(self.item(i, fresh=fresh) for i in ids))
        return [item for item in results if item is not None]

    async def feed_ids(self, feed: Feed) -> list[int]:
        data = await get_json(self._http, f"{FIREBASE_URL}/{feed.endpoint}.json")
        return [int(item_id) for item_id in data or ()]

    async def user(self, username: str) -> User | None:
        data = await get_json(self._http, f"{FIREBASE_URL}/user/{username}.json")
        return User.from_firebase(data) if data else None

    async def root_story(self, item: Item) -> Item:
        """Follow the parents of a comment or poll option up to its story."""
        current = item
        for _ in range(1000):  # stop on broken data that loops
            parent_id = current.poll if current.type is ItemType.POLLOPT else current.parent
            if current.type not in {ItemType.COMMENT, ItemType.POLLOPT} or parent_id is None:
                return current
            parent = await self.item(parent_id)
            if parent is None:
                raise HNError(f"Item {current.id} has a missing parent ({parent_id})")
            current = parent
        raise HNError(f"Could not find the story for item {item.id}")

    async def comment_tree(
        self, story: Item, *, fresh: bool = False, show_dead: bool = False
    ) -> AsyncIterator[CommentProgress]:
        """Load the comments of a story, one level at a time.

        Yields after each level, so top-level comments can be shown before the
        rest is loaded. Replies keep the order of each item's `kids` list, which
        is the order HN ranks them in.
        """
        roots: list[CommentNode] = []
        frontier: list[tuple[CommentNode | None, tuple[int, ...]]] = [(None, story.kids)]
        loaded = 0
        depth = 0
        while frontier:
            ids = [kid for _, kids in frontier for kid in kids]
            fetched = iter(await asyncio.gather(*(self.item(i, fresh=fresh) for i in ids)))
            next_frontier: list[tuple[CommentNode | None, tuple[int, ...]]] = []
            for parent, kids in frontier:
                for _ in kids:
                    item = next(fetched)
                    if item is None or not _should_show(item, show_dead=show_dead):
                        continue
                    node = CommentNode(item, depth, parent)
                    (parent.children if parent else roots).append(node)
                    loaded += 1
                    if item.kids:
                        next_frontier.append((node, item.kids))
            frontier = next_frontier
            depth += 1
            yield CommentProgress(roots, loaded, done=not frontier)

    async def search(
        self, query: SearchQuery, *, page: int = 0, hits_per_page: int = 30
    ) -> SearchPage:
        params = query.to_params(page=page, hits_per_page=hits_per_page)
        data = await get_json(self._http, f"{ALGOLIA_URL}/{query.sort.endpoint}", params=params)
        try:
            hits = tuple(Item.from_algolia(hit) for hit in data["hits"])
            return SearchPage(hits, int(data["page"]), int(data["nbPages"]), int(data["nbHits"]))
        except (KeyError, TypeError, ValueError) as error:
            raise HNError("Unexpected search response from Algolia") from error


def _should_show(item: Item, *, show_dead: bool) -> bool:
    """Like HN, hide deleted and dead comments unless they have replies."""
    if item.deleted or (item.dead and not show_dead):
        return bool(item.kids)
    return True
