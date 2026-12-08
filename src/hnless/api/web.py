# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Logged-in actions on news.ycombinator.com: login, votes, replies, submissions.

HN has no write API, so we use the website like a browser without
JavaScript: load the item page, then follow the action link (it holds an
`auth` token for the user) or post the form. HN answers with a redirect
on success. Anything else is an error page, and we show its text.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urljoin

import httpx

from hnless.api.errors import ActionUnavailable, AuthError, HNError
from hnless.api.scrape import (
    ItemControls,
    Page,
    error_message,
    is_login_page,
    item_controls,
    logout_link,
    parse_page,
)
from hnless.models import HN_URL
from hnless.session import SessionStore

log = logging.getLogger(__name__)

_COOKIE = "user"
_COOKIE_DOMAIN = "news.ycombinator.com"
_RATE_LIMITED = "not able to serve your requests this quickly"


class HNWeb:
    def __init__(self, http: httpx.AsyncClient, store: SessionStore | None = None) -> None:
        self._http = http
        self._store = store

    def restore(self) -> None:
        """Load the session saved by an earlier login."""
        if self._store is not None and (cookie := self._store.load()):
            self._http.cookies.set(_COOKIE, cookie, domain=_COOKIE_DOMAIN, path="/")

    def _session_cookie(self) -> str | None:
        for cookie in self._http.cookies.jar:
            if cookie.name == _COOKIE and cookie.domain.lstrip(".") == _COOKIE_DOMAIN:
                return cookie.value
        return None

    def _forget_session(self) -> None:
        for cookie in list(self._http.cookies.jar):
            if cookie.name == _COOKIE:
                self._http.cookies.jar.clear(cookie.domain, cookie.path, cookie.name)
        if self._store is not None:
            self._store.clear()

    @property
    def username(self) -> str | None:
        """The logged-in user. HN's session cookie looks like `username&token`."""
        cookie = self._session_cookie()
        return cookie.split("&", 1)[0] if cookie else None

    @property
    def logged_in(self) -> bool:
        return self.username is not None

    def _require_login(self) -> None:
        if not self.logged_in:
            raise AuthError("You need to log in first (:login)")

    async def login(self, username: str, password: str) -> None:
        self._forget_session()
        response = await self._request(
            "POST", "login", data={"acct": username, "pw": password, "goto": "news"}
        )
        cookie = self._session_cookie()
        if cookie is None:
            page = parse_page(response.text)
            if any(word in page.text.lower() for word in ("recaptcha", "validation required")):
                raise AuthError(
                    "HN wants a CAPTCHA for this login. Log in once in a browser, then retry."
                )
            raise AuthError(error_message(page) if page.text else "Login failed")
        if self._store is not None:
            self._store.save(cookie)

    async def logout(self) -> None:
        """End the session on HN if possible, and forget it here."""
        try:
            if self.logged_in:
                page = await self._page("news")
                if link := logout_link(page):
                    await self._request("GET", link)
        except HNError as error:
            log.info("Server-side logout failed: %s", error)
        finally:
            self._forget_session()

    async def controls(self, item_id: int) -> ItemControls:
        """Get the actions HN offers the current user on an item."""
        self._require_login()
        page = await self._page("item", params={"id": item_id})
        self._check_session(page)
        return item_controls(page, item_id)

    async def toggle_upvote(self, item_id: int) -> bool:
        """Upvote, or remove the vote if there is one. Returns True if the item is now voted."""
        controls = await self.controls(item_id)
        if controls.unvote:
            await self._follow(controls.unvote)
            return False
        if controls.upvote is None:
            raise ActionUnavailable("You can't vote on this (your own item, or it is too old)")
        await self._follow(controls.upvote)
        return True

    async def toggle_downvote(self, item_id: int) -> bool:
        controls = await self.controls(item_id)
        if controls.unvote:
            await self._follow(controls.unvote)
            return False
        if controls.downvote is None:
            raise ActionUnavailable("Downvoting needs more karma and only works on comments")
        await self._follow(controls.downvote)
        return True

    async def toggle_favorite(self, item_id: int) -> bool:
        controls = await self.controls(item_id)
        if controls.unfave:
            await self._follow(controls.unfave)
            return False
        if controls.fave is None:
            raise ActionUnavailable("You can't favorite this item")
        await self._follow(controls.fave)
        return True

    async def hide(self, item_id: int) -> None:
        controls = await self.controls(item_id)
        if controls.hide is None:
            raise ActionUnavailable("Only stories can be hidden")
        await self._follow(controls.hide)

    async def reply(self, parent_id: int, text: str) -> None:
        controls = await self.controls(parent_id)
        form = controls.reply
        if form is None:  # some comment pages only allow replies through reply?id=
            page = await self._page("reply", params={"id": parent_id})
            form = item_controls(page, parent_id).reply
        if form is None:
            raise ActionUnavailable("You can't reply to this (too old, dead or locked)")
        response = await self._request("POST", form.action, data={**form.fields, "text": text})
        if not response.is_redirect:
            raise HNError(error_message(parse_page(response.text)))

    async def submit(self, title: str, url: str = "", text: str = "") -> str:
        """Submit a story. Returns the URL HN redirected to, usually /newest."""
        self._require_login()
        page = await self._page("submit")
        self._check_session(page)
        form = next((f for f in page.forms if "fnid" in f.fields), None)
        if form is None:
            raise HNError("Couldn't find HN's submission form")
        data = {**form.fields, "title": title, "url": url, "text": text}
        response = await self._request("POST", form.action or "r", data=data)
        if not response.is_redirect:
            raise HNError(error_message(parse_page(response.text)))
        return urljoin(HN_URL + "/", str(response.headers.get("location", "newest")))

    async def favorites(
        self, username: str, *, comments: bool = False, page: int = 1
    ) -> tuple[list[int], bool]:
        """Get one page of a user's favorites: the ids, and whether there are more."""
        params: dict[str, Any] = {"id": username, "p": page}
        if comments:
            params["comments"] = "t"
        result = await self._page("favorites", params=params)
        return list(result.row_ids), result.more_link is not None

    def _check_session(self, page: Page) -> None:
        if logout_link(page) is None or is_login_page(page):
            self._forget_session()
            raise AuthError("Your HN session has expired. Use :login to log in again.")

    async def _follow(self, url: str) -> None:
        response = await self._request("GET", url)
        if not response.is_redirect:
            raise HNError(error_message(parse_page(response.text)))

    async def _page(self, path: str, *, params: dict[str, Any] | None = None) -> Page:
        response = await self._request("GET", path, params=params)
        return parse_page(response.text)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, str] | None = None,
    ) -> httpx.Response:
        url = urljoin(HN_URL + "/", path)
        try:
            response = await self._http.request(method, url, params=params, data=data)
        except httpx.TimeoutException as error:
            raise HNError("Timed out talking to news.ycombinator.com") from error
        except httpx.HTTPError as error:
            raise HNError(f"Network error talking to news.ycombinator.com: {error}") from error
        if response.status_code == 503 or _RATE_LIMITED in response.text:
            raise HNError("HN is limiting requests. Wait a bit and try again.")
        if response.status_code >= 400:
            raise HNError(f"news.ycombinator.com answered HTTP {response.status_code}")
        return response
