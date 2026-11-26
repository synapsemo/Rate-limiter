"""Thread-safe token buckets for global and per-user request limits."""

from dataclasses import dataclass
from threading import Lock
from time import monotonic_ns
from typing import Callable, Dict, Optional, Tuple


_MINUTE_NS = 60_000_000_000


@dataclass(frozen=True)
class Decision:
    """Result of one attempt; retry_after is an estimate in seconds."""

    allowed: bool
    remaining: int
    retry_after: float
    blocked_by: Tuple[str, ...] = ()


@dataclass
class _Bucket:
    credit: int
    updated_ns: int


class RateLimiter:
    """Share one instance among threads to enforce the selected scopes.

    Defaults to a global bucket with 100 tokens, refilling at 100/minute.
    The clock injection is for tests and must return monotonic nanoseconds.
    """

    def __init__(
        self,
        *,
        global_limit: bool = True,
        per_user_limit: bool = False,
        tokens_per_minute: int = 100,
        capacity: int = 100,
        clock: Callable[[], int] = monotonic_ns,
    ) -> None:
        for name, value in (("tokens_per_minute", tokens_per_minute),
                            ("capacity", capacity)):
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if type(global_limit) is not bool or type(per_user_limit) is not bool:
            raise ValueError("limit switches must be booleans")
        if not (global_limit or per_user_limit):
            raise ValueError("enable at least one limit")

        self._rate = tokens_per_minute
        self._capacity = capacity
        self._max_credit = capacity * _MINUTE_NS
        self._clock = clock
        self._lock = Lock()
        self._per_user = per_user_limit
        self._global = (
            _Bucket(self._max_credit, clock()) if global_limit else None
        )
        self._users: Dict[str, _Bucket] = {}

    def _refill(self, bucket: _Bucket, now: int) -> None:
        # Integer credit preserves fractional tokens without floating-point drift.
        elapsed = max(0, now - bucket.updated_ns)
        bucket.credit = min(self._max_credit, bucket.credit + elapsed * self._rate)
        bucket.updated_ns = max(now, bucket.updated_ns)

    def acquire(self, user_id: Optional[str] = None, *, cost: int = 1) -> Decision:
        """Try immediately. Rejection consumes no tokens from either scope.

        A per-user limiter requires a nonempty, stable user ID. Costs must be
        whole tokens from 1 through capacity. Invalid input raises ValueError.
        """
        if type(cost) is not int or not 1 <= cost <= self._capacity:
            raise ValueError("cost must be an integer from 1 through capacity")
        if self._per_user and (not isinstance(user_id, str) or not user_id.strip()):
            raise ValueError("per-user limiting requires a nonempty string user_id")

        with self._lock:
            now = self._clock()
            buckets = []
            if self._global is not None:
                buckets.append(("global", self._global))
            if self._per_user:
                if user_id not in self._users:
                    self._users[user_id] = _Bucket(self._max_credit, now)
                buckets.append(("user", self._users[user_id]))

            required = cost * _MINUTE_NS
            for _, bucket in buckets:
                self._refill(bucket, now)
            blocked = tuple(name for name, bucket in buckets if bucket.credit < required)
            if blocked:
                wait_ns = max(
                    (max(0, required - bucket.credit) + self._rate - 1) // self._rate
                    for _, bucket in buckets
                )
                return Decision(
                    False,
                    min(bucket.credit // _MINUTE_NS for _, bucket in buckets),
                    wait_ns / 1_000_000_000,
                    blocked,
                )

            # Check and debit all scopes under the same lock: all or nothing.
            for _, bucket in buckets:
                bucket.credit -= required
            return Decision(
                True,
                min(bucket.credit // _MINUTE_NS for _, bucket in buckets),
                0.0,
            )

    def prune_idle_users(self) -> int:
        """Remove fully refilled user buckets; return the number removed.

        Recreating a full bucket preserves its allowance. Call periodically
        when many distinct users visit; this scan is O(number of tracked users).
        """
        with self._lock:
            now = self._clock()
            removable = []
            for user_id, bucket in self._users.items():
                self._refill(bucket, now)
                if bucket.credit == self._max_credit:
                    removable.append(user_id)
            for user_id in removable:
                del self._users[user_id]
            return len(removable)
