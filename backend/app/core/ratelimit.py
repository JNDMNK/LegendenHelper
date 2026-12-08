"""Einfacher In-Memory-Ratelimiter (Sliding Window).

Für eine Einzelinstanz auf Unraid ausreichend. Bei mehreren Worker-Prozessen gilt das
Limit je Prozess – der Container startet deshalb standardmäßig mit einem Worker.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self, limit: int, window_s: int) -> None:
        self.limit = limit
        self.window_s = window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        q = self._hits[key]
        while q and q[0] <= now - self.window_s:
            q.popleft()
        return q

    def is_blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._prune(key, time.monotonic())) >= self.limit

    def hit(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()
            self._prune(key, now).append(now)

    def retry_after(self, key: str) -> int:
        with self._lock:
            q = self._prune(key, time.monotonic())
            if not q:
                return 0
            return max(1, int(q[0] + self.window_s - time.monotonic()))

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._hits.clear()
            else:
                self._hits.pop(key, None)
