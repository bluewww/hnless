# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Remember which stories you read, and how many comments they had then.

This is used to dim read stories, to show `+N new` in lists and to mark
new comments in threads. The data is kept in SQLite. Entries older than
`retention_days` are removed at startup.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS visits (
    story_id      INTEGER PRIMARY KEY,
    visited_at    REAL    NOT NULL,
    comment_count INTEGER NOT NULL
)
"""


@dataclass(frozen=True, slots=True)
class Visit:
    story_id: int
    visited_at: float
    comment_count: int


class History:
    def __init__(self, path: Path | None = None, *, retention_days: int = 180) -> None:
        """Open the history database. With `path=None` it is kept in memory.

        If the database cannot be opened, history is only kept for this session
        and `warning` says why.
        """
        self.warning: str | None = None
        self._visits: dict[int, Visit] = {}
        self._db = self._connect(path)
        cutoff = time.time() - retention_days * 86400
        with self._db:
            self._db.execute("DELETE FROM visits WHERE visited_at < ?", (cutoff,))
        for row in self._db.execute("SELECT story_id, visited_at, comment_count FROM visits"):
            self._visits[row[0]] = Visit(*row)

    def _connect(self, path: Path | None) -> sqlite3.Connection:
        if path is not None:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                db = sqlite3.connect(path, timeout=2.0)
                db.execute(_SCHEMA)
                return db
            except (OSError, sqlite3.Error) as error:
                self.warning = f"Read history disabled ({path}: {error})"
                log.warning(self.warning)
        db = sqlite3.connect(":memory:")
        db.execute(_SCHEMA)
        return db

    def get(self, story_id: int) -> Visit | None:
        return self._visits.get(story_id)

    def __contains__(self, story_id: object) -> bool:
        return story_id in self._visits

    def get_many(self, story_ids: Iterable[int]) -> dict[int, Visit]:
        return {i: self._visits[i] for i in story_ids if i in self._visits}

    def mark(self, story_id: int, comment_count: int) -> Visit | None:
        """Record a visit now. Returns the previous visit, if any."""
        previous = self._visits.get(story_id)
        visit = Visit(story_id, time.time(), comment_count)
        self._visits[story_id] = visit
        try:
            with self._db:
                self._db.execute(
                    "INSERT OR REPLACE INTO visits VALUES (?, ?, ?)",
                    (visit.story_id, visit.visited_at, visit.comment_count),
                )
        except sqlite3.Error as error:
            log.warning("Could not record visit: %s", error)
        return previous

    def close(self) -> None:
        self._db.close()
