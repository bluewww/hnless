# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""A story and its comments, with vim folds and motions."""

from __future__ import annotations

import re

from textual import on, work
from textual.app import ComposeResult

from hnless.api import HNError
from hnless.models import CommentNode, Item, ItemType
from hnless.thread import Thread
from hnless.ui.navigation import Matcher
from hnless.ui.screens.base import ItemScreen
from hnless.ui.screens.dialogs import ComposeScreen
from hnless.ui.widgets.bars import TitleBar
from hnless.ui.widgets.comment_view import CommentView, StoryHeader
from hnless.ui.widgets.virtual_list import VirtualList


class ThreadScreen(ItemScreen[None]):
    KEY_CONTEXTS = ("thread", "item", "navigation", "global")
    MODE = "THREAD"

    def __init__(self, story: Item, *, focus: int | None = None) -> None:
        super().__init__()
        self.thread = Thread(story)
        self._focus = focus
        self._pending_folds: set[int] = set()

    def make_title_bar(self) -> TitleBar:
        return TitleBar(title=self.thread.story.display_title)

    def compose_body(self) -> ComposeResult:
        yield CommentView(self.thread, self.hn_app.state, id="comments")

    @property
    def view(self) -> CommentView:
        return self.query_one(CommentView)

    def on_mount(self) -> None:
        visit = self.hn_app.services.history.get(self.thread.story.id)
        self.view.new_since = visit.visited_at if visit else None
        self.view.rebuild()
        self.load()

    @work(exclusive=True, group="thread")
    async def load(self) -> None:
        """Load the story and all comments.

        This always skips the item cache. Replies change all the time, and a
        cached parent would hide new comments.
        """
        client = self.hn_app.services.client
        config = self.hn_app.config
        view = self.view
        self._pending_folds |= self.thread.folded_ids()
        with self.working("Loading comments…") as activity:
            story = await client.item(self.thread.story.id, fresh=True)
            if story is None:
                raise HNError("This item no longer exists")
            self.thread.story = story
            poll = tuple(await client.items(story.parts)) if story.parts else ()
            view.set_header(StoryHeader(story, poll))
            self.query_one(TitleBar).set_title(story.display_title)
            async for progress in client.comment_tree(
                story, fresh=True, show_dead=config.show_dead
            ):
                self.thread.set_roots(progress.roots)
                self.thread.apply_folds(self._pending_folds)
                view.rebuild()
                self._focus_requested()
                activity.update(f"Loading comments… {progress.loaded}/{story.comment_count}")
            self._pending_folds.clear()
            self.hn_app.services.history.mark(story.id, story.comment_count)
            self._report_loaded()
        self.update_position()

    def _focus_requested(self) -> None:
        if self._focus is None or (node := self.thread.find(self._focus)) is None:
            return
        self._focus = None
        self.thread.reveal(node)
        self.view.rebuild(focus=node)
        self.view.nav_align("top")

    def _report_loaded(self) -> None:
        story = self.thread.story
        if not self.thread.roots:
            if story.type is not ItemType.JOB:
                key = self.hn_app.keys.keymap.first_key("reply", self.KEY_CONTEXTS) or ":reply"
                self.message(f"No comments yet. Press {key} to write one.")
            return
        if self.view.new_since is not None:
            new = sum(1 for node in self.thread.nodes() if self.view.is_new(node))
            if new:
                key = self.hn_app.keys.keymap.first_key("next_new", self.KEY_CONTEXTS) or "]n"
                self.message(f"{new} new since your last visit. Press {key} to jump to them.")

    def action_refresh(self) -> None:
        self.load()

    @property
    def node(self) -> CommentNode | None:
        current = self.view.current
        return current if isinstance(current, CommentNode) else None

    def current_item(self) -> Item | None:
        node = self.node
        return node.item if node else self.thread.story

    def link_item(self) -> Item | None:
        return self.thread.story

    def refresh_item(self, item_id: int) -> None:
        for index, entry in enumerate(self.view.entries):
            entry_id = entry.story.id if isinstance(entry, StoryHeader) else entry.id
            if entry_id == item_id:
                self.view.invalidate(index)

    def item_links(self) -> list[str]:
        node = self.node
        if node is None:
            return super().item_links()
        return list(self.view.body(node.item).links)

    def _go(self, node: CommentNode | None) -> None:
        if node is not None:
            self.thread.reveal(node)
            self.view.rebuild(focus=node)

    @on(VirtualList.Selected)
    def _double_clicked(self) -> None:
        self.action_toggle_fold()

    def action_toggle_fold(self) -> None:
        node = self.node
        if node is None:
            self.action_open_link()
        elif not node.children:
            self.message("No replies to fold")
        else:
            node.collapsed = not node.collapsed
            self.view.rebuild(focus=node)

    def action_open_fold(self) -> None:
        node = self.node
        if node is None or not node.children:
            return
        if node.collapsed:
            node.collapsed = False
            self.view.rebuild(focus=node)
        else:
            self._go(node.children[0])

    def action_close_fold(self) -> None:
        node = self.node
        if node is None:
            return
        if node.children and not node.collapsed:
            node.collapsed = True
            self.view.rebuild(focus=node)
        elif node.parent is not None:
            node.parent.collapsed = True
            self.view.rebuild(focus=node.parent)

    def action_fold_or_parent(self) -> None:
        node = self.node
        if node is not None and node.children and not node.collapsed:
            node.collapsed = True
            self.view.rebuild(focus=node)
        else:
            self.action_goto_parent()

    def action_open_all_folds(self) -> None:
        self.thread.set_all_collapsed(False)
        self.view.rebuild()

    def action_close_all_folds(self) -> None:
        node = self.node
        self.thread.set_all_collapsed(True)
        self.view.rebuild(focus=self.thread.root_of(node) if node else None)

    def action_next_sibling(self, count: int | None = None) -> None:
        node = self.node
        if node is None:
            self._go(self.thread.roots[0] if self.thread.roots else None)
        else:
            self._go(self.thread.sibling(node, count or 1))

    def action_prev_sibling(self, count: int | None = None) -> None:
        if (node := self.node) is not None:
            self._go(self.thread.sibling(node, -(count or 1)))

    def action_next_root(self, count: int | None = None) -> None:
        self._go(self.thread.root(self.node, count or 1))

    def action_prev_root(self, count: int | None = None) -> None:
        if (node := self.node) is not None:
            self._go(self.thread.root(node, -(count or 1)))

    def action_goto_parent(self, count: int | None = None) -> None:
        node = self.node
        for _ in range(count or 1):
            if node is None or node.parent is None:
                break
            node = node.parent
        if node is not self.node:
            self._go(node)
        elif node is not None:
            self.view.jump_to(0)

    def _jump_new(self, forward: bool) -> None:
        nodes = list(self.thread.nodes())
        current = self.node
        start = nodes.index(current) if current in nodes else -1
        candidates = nodes[start + 1 :] if forward else reversed(nodes[: max(start, 0)])
        target = next((node for node in candidates if self.view.is_new(node)), None)
        if target is None:
            self.message(
                "No more new comments"
                if self.view.new_since
                else "No new comments on a first visit"
            )
        else:
            self._go(target)

    def action_next_new(self) -> None:
        self._jump_new(forward=True)

    def action_prev_new(self) -> None:
        self._jump_new(forward=False)

    def action_search_author(self) -> None:
        item = self.current_item()
        if item is None or not item.by:
            return
        author = item.by
        matcher = Matcher(
            description=f"comments by {author}",
            pattern=re.compile(rf"(?<![\w-]){re.escape(author)}(?![\w-])"),
            predicate=lambda text: text.split("\n", 1)[0] == author,
        )
        self.apply_search(matcher, forward=True)

    def action_yank_text(self) -> None:
        node = self.node
        text = self.view.body(node.item).plain if node else self.thread.story.display_title
        self._yank(text)

    @work(group="item-action")
    async def action_downvote(self) -> None:
        node = self.node
        if node is None:
            self.message("Stories can't be downvoted", "warning")
            return
        if not await self.hn_app.ensure_login():
            return
        with self.working("Voting…"):
            voted = await self.hn_app.services.web.toggle_downvote(node.id)
            self._set_vote(node.id, "down" if voted else None)
            self.message("Downvoted" if voted else "Vote removed")

    @work(group="compose")
    async def action_reply(self) -> None:
        item = self.current_item()
        if item is None or not await self.hn_app.ensure_login():
            return
        if item.deleted or item.dead:
            self.message("Can't reply to a deleted or dead item", "warning")
            return
        state = self.hn_app.state
        web = self.hn_app.services.web
        if item.is_comment:
            title = f"Reply to {item.by}"
            context = self.view.body(item).plain
        else:
            title = f"Comment on “{item.display_title}”"
            context = None

        async def send(text: str) -> None:
            await web.reply(item.id, text)

        result = await self.app.push_screen_wait(
            ComposeScreen(title, send, context=context, draft=state.drafts.get(item.id, ""))
        )
        if result.sent:
            state.drafts.pop(item.id, None)
            self.message("Posted. Reloading…")
            self.load()
        elif result.text.strip():
            state.drafts[item.id] = result.text
            self.message("Draft saved. Reply again to continue it.")
