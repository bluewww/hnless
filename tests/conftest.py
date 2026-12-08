# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fakehn import FakeHN, populate

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixture_html() -> dict[str, str]:
    return {path.stem: path.read_text() for path in FIXTURES.glob("*.html")}


@pytest.fixture
def hn() -> FakeHN:
    fake = FakeHN()
    populate(fake)
    return fake


@pytest.fixture
async def http(hn: FakeHN) -> AsyncIterator[httpx.AsyncClient]:
    async with hn.client() as client:
        yield client
