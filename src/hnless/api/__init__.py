# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Access to Hacker News: the official API, Algolia search and the website."""

from hnless.api.client import CommentProgress, HNClient
from hnless.api.errors import ActionUnavailable, AuthError, HNError
from hnless.api.http import make_http_client
from hnless.api.web import HNWeb

__all__ = [
    "ActionUnavailable",
    "AuthError",
    "CommentProgress",
    "HNClient",
    "HNError",
    "HNWeb",
    "make_http_client",
]
