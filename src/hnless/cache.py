# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""A small LRU cache where entries expire."""

from __future__ import annotations

import enum
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Generic, TypeVar

K = TypeVar("K", bound=Hashable)
V = TypeVar("V")


class Missing(enum.Enum):
    MISSING = enum.auto()


MISSING = Missing.MISSING


class TTLCache(Generic[K, V]):
    """LRU cache whose entries expire after `ttl` seconds.

    None is a valid value (a deleted item, for example), so `get` returns
    MISSING when the key is not in the cache.
    """

    def __init__(
        self, maxsize: int, ttl: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        if maxsize <= 0:
            raise ValueError("maxsize must be positive")
        self._maxsize = maxsize
        self._ttl = ttl
        self._clock = clock
        self._data: OrderedDict[K, tuple[float, V]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._data)

    def get(self, key: K) -> V | Missing:
        entry = self._data.get(key)
        if entry is None:
            return MISSING
        expires, value = entry
        if self._clock() >= expires:
            del self._data[key]
            return MISSING
        self._data.move_to_end(key)
        return value

    def set(self, key: K, value: V) -> None:
        self._data[key] = (self._clock() + self._ttl, value)
        self._data.move_to_end(key)
        while len(self._data) > self._maxsize:
            self._data.popitem(last=False)

    def discard(self, key: K) -> None:
        self._data.pop(key, None)

    def clear(self) -> None:
        self._data.clear()
