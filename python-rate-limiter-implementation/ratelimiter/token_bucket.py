"""Core token bucket algorithm (single bucket, thread-safe)."""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Decision:
    """Result of a rate limit check."""

    allowed: bool
    remaining: float      # tokens left after this call
    retry_after: float    # seconds until the request could succeed (0 if allowed)
    limit: int            # bucket capacity
    scope: str = ""       # "global" / "user" - which bucket made the decision


class TokenBucket:
    """A bucket holding up to `capacity` tokens, refilled continuously
    so that `capacity` tokens are added every `period` seconds.

    Refill is lazy: it is computed from elapsed time on every call,
    so no background thread is required.
    """

    def __init__(
        self,
        capacity: int = 100,
        period: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if capacity <= 0 or period <= 0:
            raise ValueError("capacity and period must be positive")
        self.capacity = float(capacity)
        self.period = float(period)
        self.refill_rate = self.capacity / self.period  # tokens per second
        self._clock = clock
        self._tokens = self.capacity
        self._last = clock()
        self._lock = threading.Lock()

    def _refill(self, now: float) -> None:
        elapsed = max(0.0, now - self._last)
        self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_rate)
        self._last = now

    def try_consume(self, cost: float = 1, scope: str = "") -> Decision:
        if cost <= 0:
            raise ValueError("cost must be positive")
        with self._lock:
            self._refill(self._clock())
            if cost > self.capacity:
                # Can never succeed, however long the caller waits.
                return Decision(False, self._tokens, math.inf, int(self.capacity), scope)
            if self._tokens >= cost:
                self._tokens -= cost
                return Decision(True, self._tokens, 0.0, int(self.capacity), scope)
            wait = (cost - self._tokens) / self.refill_rate
            return Decision(False, self._tokens, wait, int(self.capacity), scope)

    def refund(self, cost: float = 1) -> None:
        """Give tokens back (used when a second bucket rejects the request)."""
        with self._lock:
            self._tokens = min(self.capacity, self._tokens + cost)

    @property
    def tokens(self) -> float:
        with self._lock:
            self._refill(self._clock())
            return self._tokens

    @property
    def last_used(self) -> float:
        return self._last
