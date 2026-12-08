# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""The HTTP client used for all requests."""

from __future__ import annotations

import importlib.util

import httpx

from hnless import __version__

USER_AGENT = f"hnless/{__version__} (+https://github.com/bluewww/hnless)"


def make_http_client(*, timeout: float = 15.0) -> httpx.AsyncClient:
    """Create the HTTP client.

    Uses HTTP/2 when `h2` is installed, so the many small requests of a big
    thread share one connection. Redirects are not followed by default,
    because HN answers with a redirect on success. Callers turn it on per
    request.
    """
    http2 = importlib.util.find_spec("h2") is not None
    transport = httpx.AsyncHTTPTransport(
        retries=2,
        http2=http2,
        limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
    )
    return httpx.AsyncClient(
        transport=transport,
        timeout=httpx.Timeout(timeout, connect=10.0),
        headers={"User-Agent": USER_AGENT},
        follow_redirects=False,
    )
