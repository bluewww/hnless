# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""State shared by screens: votes, drafts and command history."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Vote = Literal["up", "down"]


@dataclass
class UIState:
    votes: dict[int, Vote] = field(default_factory=dict)
    """Votes made in this session. HN only tells us about a vote when we ask per item."""
    favorites: set[int] = field(default_factory=set)
    drafts: dict[int, str] = field(default_factory=dict)
    """Unsent replies by parent id. Kept when posting fails or is cancelled."""
    command_history: list[str] = field(default_factory=list)
    search_history: list[str] = field(default_factory=list)
