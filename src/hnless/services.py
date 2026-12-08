# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""The objects the UI needs, created and closed together."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import httpx

from hnless.api import HNClient, HNWeb, make_http_client
from hnless.history import History
from hnless.session import SessionStore


@dataclass
class Services:
    http: httpx.AsyncClient
    client: HNClient
    web: HNWeb
    history: History

    @classmethod
    def create(cls, *, state_dir: Path | None, http: httpx.AsyncClient | None = None) -> Services:
        """Create all services. With `state_dir=None` nothing is saved to disk."""
        http = http or make_http_client()
        store = SessionStore(state_dir / "session") if state_dir else None
        history = History(state_dir / "history.sqlite" if state_dir else None)
        return cls(http, HNClient(http), HNWeb(http, store), history)

    async def aclose(self) -> None:
        self.client.close()
        await self.http.aclose()
        self.history.close()
