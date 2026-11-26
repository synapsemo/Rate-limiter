"""RateLimiter: chooses between global, per-user, or both limits."""
from __future__ import annotations

import threading
import time
from enum import Enum
from typing import Callable, Dict, Optional

from .token_bucket import Decision, TokenBucket


class Scope(str, Enum):
    GLOBAL = "global"  # one shared bucket for everybody
    USER = "user"      # one bucket per user_id
    BOTH = "both"      # must pass the user bucket AND the global bucket


class RateLimiter:
    """Default: 100 tokens per 60 seconds.

    Parameters
    ----------
    scope:        Scope.GLOBAL, Scope.USER or Scope.BOTH
    user_limit:   tokens per period for each user (USER / BOTH)
    global_limit: tokens per period shared by everyone (GLOBAL / BOTH)
    period:       window length in seconds
    clock:        injectable time source (makes tests deterministic)
    """

    def __init__(
        self,
        scope: Scope = Scope.USER,
        user_limit: int = 100,
        global_limit: int = 100,
        period: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.scope = Scope(scope)
        self.user_limit = user_limit
        self.global_limit = global_limit
        self.period = period
        self._clock = clock

        self._global = TokenBucket(global_limit, period, clock)
        self._users: Dict[str, TokenBucket] = {}
        self._users_lock = threading.Lock()
        self._last_sweep = clock()

    # ---- public API -------------------------------------------------------
    def allow(self, user_id: Optional[str] = None, cost: float = 1) -> Decision:
        if self.scope is Scope.GLOBAL:
            return self._global.try_consume(cost, "global")

        if user_id is None:
            raise ValueError("user_id is required for USER / BOTH scope")

        user_bucket = self._get_user_bucket(user_id)
        user_decision = user_bucket.try_consume(cost, "user")
        if self.scope is Scope.USER or not user_decision.allowed:
            return user_decision

        # BOTH: user passed, now check global; refund user token if global denies.
        global_decision = self._global.try_consume(cost, "global")
        if not global_decision.allowed:
            user_bucket.refund(cost)
        return global_decision

    # ---- internals --------------------------------------------------------
    def _get_user_bucket(self, user_id: str) -> TokenBucket:
        with self._users_lock:
            self._sweep_locked()
            bucket = self._users.get(user_id)
            if bucket is None:
                bucket = TokenBucket(self.user_limit, self.period, self._clock)
                self._users[user_id] = bucket
            return bucket

    def _sweep_locked(self) -> None:
        """Evict buckets idle for >= one period. After that long a bucket is
        completely full again, so dropping it changes nothing for the user
        but keeps memory bounded."""
        now = self._clock()
        if now - self._last_sweep < self.period:
            return
        self._last_sweep = now
        stale = [u for u, b in self._users.items() if now - b.last_used >= self.period]
        for u in stale:
            del self._users[u]

    @property
    def tracked_users(self) -> int:
        with self._users_lock:
            return len(self._users)
