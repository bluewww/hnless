# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Comment threads: folds, visible comments, and moving around the tree.

There is no UI code here, so the vim motions (`J`, `K`, `[[`, `]]`, `zM`,
`zR` and so on) can be tested without a terminal.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from hnless.models import CommentNode, Item


class Thread:
    """A story and its comments."""

    def __init__(self, story: Item, roots: Iterable[CommentNode] = ()) -> None:
        self.story = story
        self.roots: list[CommentNode] = []
        self._by_id: dict[int, CommentNode] = {}
        self.set_roots(roots)

    def set_roots(self, roots: Iterable[CommentNode]) -> None:
        self.roots = list(roots)
        self._by_id = {node.id: node for node in self.nodes()}

    def __len__(self) -> int:
        return len(self._by_id)

    def nodes(self) -> Iterator[CommentNode]:
        """All comments in display order, including folded ones."""
        for root in self.roots:
            yield from root.walk()

    def visible(self) -> list[CommentNode]:
        """The comments that are shown. Replies inside a fold are hidden."""
        result: list[CommentNode] = []
        stack = list(reversed(self.roots))
        while stack:
            node = stack.pop()
            result.append(node)
            if not node.collapsed:
                stack.extend(reversed(node.children))
        return result

    def find(self, item_id: int) -> CommentNode | None:
        return self._by_id.get(item_id)

    def reveal(self, node: CommentNode) -> None:
        """Open every fold above `node`, so it is visible."""
        for ancestor in node.ancestors():
            ancestor.collapsed = False

    def set_all_collapsed(self, collapsed: bool) -> None:
        for node in self.nodes():
            node.collapsed = collapsed and bool(node.children)

    def folded_ids(self) -> set[int]:
        return {node.id for node in self.nodes() if node.collapsed}

    def apply_folds(self, pending: set[int]) -> None:
        """Fold the nodes in `pending` that have replies, and take them out of `pending`.

        This keeps folds across a reload. Comments arrive one level at a time,
        so each fold is applied as soon as its replies are there, and only once.
        Folds the user changes in the meantime are not touched.
        """
        for node in self.nodes():
            if node.id in pending and node.children:
                node.collapsed = True
                pending.discard(node.id)

    def siblings(self, node: CommentNode) -> list[CommentNode]:
        return node.parent.children if node.parent else self.roots

    def sibling(self, node: CommentNode, step: int) -> CommentNode | None:
        """The sibling `step` places away. Stops at the first or last one."""
        siblings = self.siblings(node)
        index = siblings.index(node)
        target = max(0, min(len(siblings) - 1, index + step))
        return siblings[target] if target != index else None

    def root_of(self, node: CommentNode) -> CommentNode:
        while node.parent is not None:
            node = node.parent
        return node

    def root(self, node: CommentNode | None, step: int) -> CommentNode | None:
        """The top-level comment `step` places away from the one above `node`.

        With no node, a positive `step` gives the first top-level comment.
        """
        if not self.roots:
            return None
        if node is None:
            return self.roots[0] if step > 0 else None
        root = self.root_of(node)
        index = self.roots.index(root)
        if step < 0 and root is not node:
            # Like vim's [[: inside a section, go to its start first.
            step += 1
        target = max(0, min(len(self.roots) - 1, index + step))
        candidate = self.roots[target]
        return None if candidate is node else candidate
