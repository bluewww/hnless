# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""A fake Hacker News in memory: the official API, Algolia search and the website.

It plugs into httpx as a MockTransport, so the API layer and the whole TUI
can be tested without network access.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from html import escape
from typing import Any
from urllib.parse import parse_qsl, quote

import httpx

NOW = 1_720_000_000
FIREBASE = "hacker-news.firebaseio.com"
ALGOLIA = "hn.algolia.com"
WEB = "news.ycombinator.com"


@dataclass
class FakeHN:
    items: dict[int, dict[str, Any]] = field(default_factory=dict)
    users: dict[str, dict[str, Any]] = field(default_factory=dict)
    feeds: dict[str, list[int]] = field(default_factory=dict)
    passwords: dict[str, str] = field(default_factory=lambda: {"bluewww": "hunter2"})
    votes: dict[int, str] = field(default_factory=dict)
    faves: set[int] = field(default_factory=set)
    hidden: set[int] = field(default_factory=set)
    replies: list[tuple[int, str]] = field(default_factory=list)
    submissions: list[dict[str, str]] = field(default_factory=list)
    favorites: dict[str, list[int]] = field(default_factory=dict)
    articles: dict[str, tuple[str, str]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    offline: bool = False
    ids: dict[str, int] = field(default_factory=dict)
    _next_id: int = 1000

    def add(self, **fields: Any) -> int:
        item_id = fields.pop("id", None) or self._next_id
        self._next_id = max(self._next_id, item_id) + 1
        fields.setdefault("type", "story")
        fields.setdefault("by", "alice")
        fields.setdefault("time", NOW - 3600)
        self.items[item_id] = {"id": item_id, **fields}
        parent = fields.get("parent")
        if parent is not None:
            self.items[parent].setdefault("kids", []).append(item_id)
        return item_id

    def story(self, title: str, **fields: Any) -> int:
        fields.setdefault("score", 10)
        fields.setdefault("descendants", 0)
        return self.add(title=title, **fields)

    def comment(self, parent: int, text: str, **fields: Any) -> int:
        item_id = self.add(type="comment", parent=parent, text=text, **fields)
        root = parent
        while self.items[root].get("parent") is not None:
            root = self.items[root]["parent"]
        self.items[root]["descendants"] = self.items[root].get("descendants", 0) + 1
        return item_id

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport(), follow_redirects=False)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.offline:
            raise httpx.ConnectError("offline", request=request)
        host = request.url.host
        if host == FIREBASE:
            return self._firebase(request)
        if host == ALGOLIA:
            return self._algolia(request)
        if host == WEB:
            return self._web(request)
        if (article := self.articles.get(str(request.url))) is not None:
            content_type, body = article
            return httpx.Response(200, headers={"content-type": content_type}, text=body)
        return httpx.Response(404)

    def _firebase(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v0/").removesuffix(".json")
        kind, _, key = path.partition("/")
        if kind == "item":
            return _json(self.items.get(int(key)))
        if kind == "user":
            return _json(self.users.get(key))
        if kind.endswith("stories"):
            return _json(self.feeds.get(kind.removesuffix("stories"), []))
        return httpx.Response(404)

    def _algolia(self, request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        tags = [t for t in params.get("tags", "").split(",") if t]
        query = params.get("query", "").lower()
        hits = []
        for item in self.items.values():
            kind = item["type"]
            text = (item.get("title") or "") + " " + (item.get("text") or "")
            item_tags = {kind, f"author_{item.get('by')}"}
            if "Ask HN" in (item.get("title") or ""):
                item_tags.add("ask_hn")
            if any(tag not in item_tags for tag in tags) or query not in text.lower():
                continue
            hits.append(self._hit(item))
        if request.url.path.endswith("search_by_date"):
            hits.sort(key=lambda hit: -hit["created_at_i"])
        per_page = int(params.get("hitsPerPage", 30))
        page = int(params.get("page", 0))
        pages = max(1, -(-len(hits) // per_page))
        chunk = hits[page * per_page : (page + 1) * per_page]
        body = {"hits": chunk, "page": page, "nbPages": pages, "nbHits": len(hits)}
        return httpx.Response(200, json=body)

    def _hit(self, item: dict[str, Any]) -> dict[str, Any]:
        root = item
        while root.get("parent") is not None:
            root = self.items[root["parent"]]
        is_comment = item["type"] == "comment"
        return {
            "objectID": str(item["id"]),
            "_tags": [item["type"], f"author_{item.get('by')}", f"story_{root['id']}"],
            "author": item.get("by"),
            "title": None if is_comment else item.get("title"),
            "url": item.get("url"),
            "points": None if is_comment else item.get("score"),
            "num_comments": None if is_comment else item.get("descendants"),
            "created_at_i": item.get("time"),
            "comment_text": item.get("text") if is_comment else None,
            "story_text": None if is_comment else item.get("text"),
            "story_id": root["id"],
            "story_title": root.get("title"),
            "parent_id": item.get("parent"),
        }

    def _user(self, request: httpx.Request) -> str | None:
        cookie = str(request.headers.get("cookie", ""))
        for part in cookie.split(";"):
            name, _, value = part.strip().partition("=")
            if name == "user" and value.endswith("&tok"):
                return value.removesuffix("&tok")
        return None

    def _web(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.strip("/")
        params = dict(request.url.params)
        form = dict(parse_qsl(request.content.decode())) if request.method == "POST" else {}
        user = self._user(request)
        if path == "login":
            if self.passwords.get(form.get("acct", "")) == form.get("pw"):
                return httpx.Response(
                    302,
                    headers={
                        "location": "news",
                        "set-cookie": f"user={form['acct']}&tok; Path=/; Secure",
                    },
                )
            return httpx.Response(200, text="Bad login.<br><form action='login'><input name='pw'>")
        if path in {"item", "reply"}:
            return self._page(self._item_html(int(params["id"]), user), user)
        if path == "news":
            return self._page("", user)
        if path == "favorites":
            ids = self.favorites.get(params["id"], [])
            rows = "".join(f'<tr class="athing submission" id="{i}"></tr>' for i in ids)
            return self._page(f"<table>{rows}</table>", user)
        if user is None:
            return self._page("<form action='login'><input name='pw'></form>", None)
        if path in {"vote", "fave", "hide"}:
            item_id = int(params["id"])
            if params.get("auth") != f"auth{item_id}":
                return httpx.Response(200, text="Bad request.")
            undo = params.get("un") == "t"
            if path == "vote":
                if params["how"] == "un":
                    self.votes.pop(item_id, None)
                else:
                    self.votes[item_id] = params["how"]
            elif path == "fave":
                (self.faves.discard if undo else self.faves.add)(item_id)
            else:
                self.hidden.add(item_id)
            return httpx.Response(302, headers={"location": params.get("goto", "news")})
        if path == "comment":
            if form.get("hmac") != f"hmac{form.get('parent')}":
                return httpx.Response(200, text="Unknown or expired link.")
            if form["text"] == "too fast":
                return httpx.Response(200, text="You're posting too fast. Please slow down.")
            self.replies.append((int(form["parent"]), form["text"]))
            return httpx.Response(302, headers={"location": form.get("goto", "news")})
        if path == "submit":
            fields = (
                '<input type="hidden" name="fnid" value="fn42">'
                '<input type="hidden" name="fnop" value="submit-page">'
                '<input type="text" name="title"><input type="url" name="url">'
                '<textarea name="text"></textarea><input type="submit" value="submit">'
            )
            return self._page(f'<form action="/r" method="post">{fields}</form>', user)
        if path == "r":
            if not form.get("title"):
                return httpx.Response(200, text="Please try to keep the title under 80 characters.")
            self.submissions.append(form)
            return httpx.Response(302, headers={"location": "newest"})
        if path == "logout":
            return httpx.Response(
                302, headers={"location": "news", "set-cookie": "user=; Max-Age=0; Path=/"}
            )
        return httpx.Response(404)

    def _page(self, body: str, user: str | None) -> httpx.Response:
        if user:
            top = (
                f'<span class="pagetop"><a id="me" href="user?id={user}">{user}</a> | '
                '<a id="logout" href="logout?auth=out&amp;goto=news">logout</a></span>'
            )
        else:
            top = '<span class="pagetop"><a href="login?goto=news">login</a></span>'
        return httpx.Response(200, text=f"<html><body>{top}{body}</body></html>")

    def _item_html(self, item_id: int, user: str | None) -> str:
        item = self.items.get(item_id)
        if item is None or user is None:
            return "No such item."
        auth = f"auth={'auth'}{item_id}"
        goto = quote(f"item?id={item_id}", safe="")
        links = [f'<a href="vote?id={item_id}&amp;how=up&amp;{auth}&amp;goto={goto}">up</a>']
        if item_id in self.votes:
            links.append(f'<a href="vote?id={item_id}&amp;how=un&amp;{auth}">unvote</a>')
        if item["type"] == "comment" and self.users.get(user, {}).get("karma", 0) > 500:
            links.append(f'<a href="vote?id={item_id}&amp;how=down&amp;{auth}">down</a>')
        if item["type"] == "story":
            links.append(f'<a href="hide?id={item_id}&amp;{auth}&amp;goto={goto}">hide</a>')
        un = "&amp;un=t" if item_id in self.faves else ""
        links.append(f'<a href="fave?id={item_id}{un}&amp;{auth}">favorite</a>')
        reply = (
            '<form action="comment" method="post">'
            f'<input type="hidden" name="parent" value="{item_id}">'
            f'<input type="hidden" name="goto" value="item?id={item_id}">'
            f'<input type="hidden" name="hmac" value="hmac{item_id}">'
            '<textarea name="text"></textarea><input type="submit" value="reply"></form>'
        )
        return f"<p>{escape(str(item.get('title')))}</p>{' | '.join(links)}{reply}"


def _json(value: Any) -> httpx.Response:
    """Like the real API, send `null` instead of an empty body for missing data."""
    return httpx.Response(
        200, content=json.dumps(value).encode(), headers={"content-type": "application/json"}
    )


def populate(hn: FakeHN) -> dict[str, int]:
    """A small front page with a bit of everything, for the UI tests."""
    ids: dict[str, int] = {}
    ids["rust"] = hn.story(
        "Rust 2.0 released", url="https://blog.example.com/rust-2", score=512, by="steve"
    )
    first = hn.comment(ids["rust"], "Finally! <i>Great</i> news.", by="carol", time=NOW - 3000)
    ids["first_comment"] = first
    reply = hn.comment(first, 'Agreed, see <a href="https://example.org/x">this</a>.', by="steve")
    ids["reply"] = reply
    hn.comment(reply, "&gt; Agreed\nMe too.", by="dave", time=NOW - 60)
    ids["second_root"] = hn.comment(ids["rust"], "Second top-level comment.", by="erin")
    hn.comment(ids["second_root"], "A reply to the second.", by="frank")
    hn.comment(ids["rust"], "[gone]", deleted=True)
    ids["ask"] = hn.story(
        "Ask HN: How do you read HN in a terminal?",
        text="Asking for a friend.<p>Second paragraph with <code>code</code>.",
        by="bluewww",
        score=42,
    )
    ids["job"] = hn.add(
        type="job", title="Acme (YC S24) is hiring", url="https://acme.example/jobs"
    )
    ids["poll"] = hn.add(type="poll", title="Poll: vim or emacs?", score=77, descendants=0)
    for text, score in (("vim", 60), ("emacs", 17)):
        option = hn.add(type="pollopt", poll=ids["poll"], text=text, score=score)
        hn.items[ids["poll"]].setdefault("parts", []).append(option)
    for n in range(40):
        hn.story(f"Filler story number {n}", url=f"https://filler{n}.example.com/", score=n)
    fillers = [i for i in range(ids["job"] + 1, hn._next_id) if hn.items[i]["type"] == "story"]
    hn.feeds["top"] = [ids["rust"], ids["ask"], ids["job"], *fillers]
    hn.feeds["new"] = list(reversed(hn.feeds["top"]))
    hn.feeds["job"] = [ids["job"]]
    hn.users["steve"] = {
        "id": "steve",
        "created": NOW - 86400 * 900,
        "karma": 9001,
        "about": "I write <i>Rust</i>.",
        "submitted": [ids["rust"]],
    }
    hn.users["bluewww"] = {"id": "bluewww", "created": NOW - 86400 * 2000, "karma": 1234}
    hn.favorites["steve"] = [ids["ask"]]
    hn.articles["https://blog.example.com/rust-2"] = (
        "text/html; charset=utf-8",
        "<html><head><title>Rust 2.0</title></head><body><nav>menu</nav><article>"
        "<h1>Rust 2.0 is here</h1><p>"
        + "It is a big release with many features. " * 20
        + "</p><ul><li>Faster builds</li><li>Better errors</li></ul></article></body></html>",
    )
    hn.ids = ids
    return ids
