"""Run:  python -m unittest discover -s tests -v   (from the project root)"""
import math
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ratelimiter import RateLimiter, Scope, TokenBucket  # noqa: E402


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


class TokenBucketTests(unittest.TestCase):
    def test_allows_100_then_blocks(self):
        b = TokenBucket(100, 60, FakeClock())
        self.assertTrue(all(b.try_consume().allowed for _ in range(100)))
        d = b.try_consume()
        self.assertFalse(d.allowed)
        self.assertAlmostEqual(d.retry_after, 0.6, places=3)

    def test_refills_over_time(self):
        c = FakeClock()
        b = TokenBucket(100, 60, c)
        b.try_consume(100)
        c.advance(30)  # 50 tokens back
        self.assertAlmostEqual(b.tokens, 50, places=3)

    def test_never_exceeds_capacity(self):
        c = FakeClock()
        b = TokenBucket(100, 60, c)
        c.advance(10_000)
        self.assertEqual(b.tokens, 100)

    def test_cost_larger_than_capacity(self):
        d = TokenBucket(100, 60, FakeClock()).try_consume(101)
        self.assertFalse(d.allowed)
        self.assertTrue(math.isinf(d.retry_after))

    def test_thread_safety(self):
        b = TokenBucket(100, 60)  # real clock, refill negligible in test
        allowed = []

        def work():
            for _ in range(50):
                allowed.append(b.try_consume().allowed)

        ts = [threading.Thread(target=work) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertLessEqual(sum(allowed), 102)  # 100 + tiny refill


class LimiterTests(unittest.TestCase):
    def test_global_shared(self):
        r = RateLimiter(Scope.GLOBAL, clock=FakeClock())
        for _ in range(100):
            r.allow("alice")
        self.assertFalse(r.allow("bob").allowed)

    def test_per_user_isolated(self):
        r = RateLimiter(Scope.USER, clock=FakeClock())
        for _ in range(100):
            r.allow("alice")
        self.assertFalse(r.allow("alice").allowed)
        self.assertTrue(r.allow("bob").allowed)

    def test_both_refunds_user_on_global_denial(self):
        c = FakeClock()
        r = RateLimiter(Scope.BOTH, user_limit=100, global_limit=10, period=60, clock=c)
        for _ in range(10):
            self.assertTrue(r.allow("alice").allowed)
        d = r.allow("alice")
        self.assertFalse(d.allowed)
        self.assertEqual(d.scope, "global")
        # alice's own bucket should have only lost 10 tokens, not 11
        self.assertAlmostEqual(r._users["alice"].tokens, 90, places=3)

    def test_idle_users_evicted(self):
        c = FakeClock()
        r = RateLimiter(Scope.USER, clock=c)
        r.allow("alice")
        c.advance(61)
        r.allow("bob")  # triggers sweep
        self.assertEqual(r.tracked_users, 1)

    def test_user_required(self):
        with self.assertRaises(ValueError):
            RateLimiter(Scope.USER).allow()


if __name__ == "__main__":
    unittest.main()
