# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Errors raised by the API layer.

The UI shows the message of any HNError to the user, so messages are
written for users.
"""

from __future__ import annotations


class HNError(Exception):
    """Something went wrong talking to Hacker News (network, HTTP status, bad data)."""


class AuthError(HNError):
    """Login failed, the session expired, or the action needs a login."""


class ActionUnavailable(HNError):
    """HN does not offer this action here, for example a downvote without enough karma."""
