# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

from __future__ import annotations

from hnless.models import CommentNode, Feed, Item, ItemType, User
from hnless.thread import Thread


def test_item_from_firebase() -> None:
    item = Item.from_firebase(
        {
            "id": 8863,
            "type": "story",
            "by": "dhouston",
            "time": 1175714200,
            "title": "My YC app: Dropbox",
            "url": "http://www.getdropbox.com/u/2/screencast.html",
            "score": 111,
            "descendants": 71,
            "kids": [9224, 8917],
        }
    )
    assert item.type is ItemType.STORY
    assert item.kids == (9224, 8917)
    assert item.domain == "getdropbox.com"
    assert item.link == item.url
    assert item.hn_url == "https://news.ycombinator.com/item?id=8863"


def test_item_unknown_type_and_text_post() -> None:
    item = Item.from_firebase({"id": 1, "type": "spaceship", "title": "Ask HN: x"})
    assert item.type is ItemType.STORY
    assert item.domain is None
    assert item.link == item.hn_url


def test_item_from_algolia_comment() -> None:
    item = Item.from_algolia(
        {
            "objectID": "42",
            "_tags": ["comment", "author_pg", "story_7"],
            "author": "pg",
            "comment_text": "hi",
            "created_at_i": 100,
            "story_id": 7,
            "story_title": "Parent story",
            "parent_id": 7,
            "points": None,
        }
    )
    assert item.is_comment
    assert (item.story_id, item.parent, item.score) == (7, 7, 0)
    assert item.display_title == "Parent story"


def test_user_and_feed() -> None:
    user = User.from_firebase({"id": "pg", "created": 1, "karma": 10, "submitted": [1, 2]})
    assert user.submitted == (1, 2)
    assert Feed.JOBS.endpoint == "jobstories"
    assert Feed.TOP.endpoint == "topstories"
    assert Feed.ASK.label == "Ask"


def comment(item_id: int) -> Item:
    return Item(id=item_id, type=ItemType.COMMENT, by=f"user{item_id}")


def build() -> Thread:
    """1 ─ 2 ─ 3
      └ 4
    5
    6 ─ 7"""
    nodes = {i: CommentNode(comment(i), 0) for i in range(1, 8)}

    def link(parent: int, *children: int) -> None:
        for child in children:
            node = nodes[child]
            node.parent = nodes[parent]
            node.depth = nodes[parent].depth + 1
            nodes[parent].children.append(node)

    link(1, 2, 4)
    link(2, 3)
    link(6, 7)
    return Thread(Item(id=0, type=ItemType.STORY), [nodes[1], nodes[5], nodes[6]])


def ids(nodes: list[CommentNode]) -> list[int]:
    return [n.id for n in nodes]


def test_visible_respects_folds() -> None:
    thread = build()
    assert ids(thread.visible()) == [1, 2, 3, 4, 5, 6, 7]
    node = thread.find(2)
    assert node is not None
    node.collapsed = True
    assert ids(thread.visible()) == [1, 2, 4, 5, 6, 7]
    assert thread.find(1) is not None
    assert thread.find(1).descendant_count() == 3  # type: ignore[union-attr]


def test_fold_all_and_reveal() -> None:
    thread = build()
    thread.set_all_collapsed(True)
    assert ids(thread.visible()) == [1, 5, 6]
    assert thread.folded_ids() == {1, 2, 6}  # comments without replies are never folded
    three = thread.find(3)
    assert three is not None
    thread.reveal(three)
    assert ids(thread.visible()) == [1, 2, 3, 4, 5, 6]
    pending = {6, 3}
    thread.apply_folds(pending)
    assert ids(thread.visible()) == [1, 2, 3, 4, 5, 6]
    assert pending == {3}  # 3 has no replies yet, so its fold waits


def test_sibling_and_root_navigation() -> None:
    thread = build()
    two, three, four, five = (thread.find(i) for i in (2, 3, 4, 5))
    assert two is not None
    assert three is not None
    assert four is not None
    assert five is not None
    assert thread.sibling(two, 1) is four
    assert thread.sibling(four, 1) is None  # already the last one
    assert thread.sibling(four, -5) is two
    assert thread.root(three, 1) is five
    assert thread.root(three, -1) is thread.find(1)  # [[ first goes to the start
    assert thread.root(thread.find(1), -1) is None
    assert thread.root(None, 1) is thread.find(1)
    assert thread.root(five, 99) is thread.find(6)
