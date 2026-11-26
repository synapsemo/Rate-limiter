"""Deterministic behavior and concurrency tests using only unittest."""

from concurrent.futures import ThreadPoolExecutor
import unittest

from rate_limiter import RateLimiter


class FakeClock:
    def __init__(self):
        self.now = 0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += round(seconds * 1_000_000_000)


class RateLimiterTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()

    def limiter(self, **kwargs):
        return RateLimiter(clock=self.clock, **kwargs)

    def test_global_shares_exactly_100_initial_tokens(self):
        limiter = self.limiter()
        for i in range(100):
            self.assertTrue(limiter.acquire(str(i)).allowed)
        result = limiter.acquire("new-user")
        self.assertFalse(result.allowed)
        self.assertEqual(result.remaining, 0)
        self.assertEqual(result.blocked_by, ("global",))
        self.assertAlmostEqual(result.retry_after, 0.6)

    def test_refill_boundary_and_fractional_credit(self):
        limiter = self.limiter()
        limiter.acquire(cost=100)
        self.clock.advance(0.599999999)
        self.assertFalse(limiter.acquire().allowed)
        self.clock.advance(0.000000001)
        self.assertTrue(limiter.acquire().allowed)
        self.assertFalse(limiter.acquire().allowed)

    def test_capacity_caps_long_idle_refill(self):
        limiter = self.limiter()
        limiter.acquire(cost=100)
        self.clock.advance(600)
        self.assertTrue(limiter.acquire(cost=100).allowed)
        self.assertFalse(limiter.acquire().allowed)

    def test_per_user_allowances_are_independent(self):
        limiter = self.limiter(global_limit=False, per_user_limit=True)
        self.assertTrue(limiter.acquire("alice", cost=100).allowed)
        self.assertEqual(limiter.acquire("alice").blocked_by, ("user",))
        self.assertTrue(limiter.acquire("bob", cost=100).allowed)

    def test_combined_rejection_does_not_debit_user(self):
        limiter = self.limiter(per_user_limit=True)
        limiter.acquire("alice", cost=100)
        self.assertEqual(limiter.acquire("bob", cost=100).blocked_by, ("global",))
        self.clock.advance(0.6)
        result = limiter.acquire("bob", cost=100)
        # Bob still has 100; only the global bucket blocks the attempt.
        self.assertEqual(result.blocked_by, ("global",))
        self.assertTrue(limiter.acquire("bob").allowed)
        self.assertFalse(limiter.acquire("carol").allowed)

    def test_combined_reports_both_exhausted_scopes(self):
        limiter = self.limiter(per_user_limit=True)
        limiter.acquire("alice", cost=100)
        self.assertEqual(limiter.acquire("alice").blocked_by, ("global", "user"))

    def test_rejection_preserves_partial_credit(self):
        limiter = self.limiter()
        limiter.acquire(cost=99)
        result = limiter.acquire(cost=2)
        self.assertFalse(result.allowed)
        self.assertEqual(result.remaining, 1)
        self.assertAlmostEqual(result.retry_after, 0.6)
        self.assertTrue(limiter.acquire().allowed)

    def test_custom_rate_and_capacity(self):
        limiter = self.limiter(tokens_per_minute=60, capacity=10)
        limiter.acquire(cost=10)
        self.assertEqual(limiter.acquire(cost=2).retry_after, 2)
        self.clock.advance(2)
        self.assertTrue(limiter.acquire(cost=2).allowed)

    def test_invalid_configuration(self):
        for key in ("capacity", "tokens_per_minute"):
            for value in (0, -1, 1.5, True, float("inf"), "100", None):
                with self.subTest(key=key, value=value):
                    with self.assertRaises(ValueError):
                        self.limiter(**{key: value})
        with self.assertRaises(ValueError):
            self.limiter(global_limit=False)
        with self.assertRaises(ValueError):
            self.limiter(global_limit="yes")

    def test_invalid_cost_does_not_consume(self):
        limiter = self.limiter()
        for cost in (0, -1, 101, 1.5, True, None, float("nan")):
            with self.subTest(cost=cost):
                with self.assertRaises(ValueError):
                    limiter.acquire(cost=cost)
        self.assertTrue(limiter.acquire(cost=100).allowed)

    def test_user_id_required_only_for_per_user_mode(self):
        limiter = self.limiter(per_user_limit=True)
        for user_id in (None, "", "  ", 123, []):
            with self.subTest(user_id=user_id):
                with self.assertRaises(ValueError):
                    limiter.acquire(user_id)
        self.assertTrue(self.limiter().acquire().allowed)

    def test_pruning_never_resets_depleted_buckets(self):
        limiter = self.limiter(global_limit=False, per_user_limit=True)
        limiter.acquire("alice", cost=100)
        self.clock.advance(59)
        self.assertEqual(limiter.prune_idle_users(), 0)
        self.assertFalse(limiter.acquire("alice", cost=100).allowed)
        self.clock.advance(1)
        self.assertEqual(limiter.prune_idle_users(), 1)
        self.assertEqual(limiter.prune_idle_users(), 0)
        self.assertTrue(limiter.acquire("alice", cost=100).allowed)

    def test_global_concurrent_requests_cannot_overspend(self):
        limiter = self.limiter()
        with ThreadPoolExecutor(max_workers=16) as pool:
            outcomes = list(pool.map(lambda i: limiter.acquire(str(i)).allowed, range(1000)))
        self.assertEqual(sum(outcomes), 100)

    def test_per_user_concurrent_requests_cannot_overspend(self):
        limiter = self.limiter(global_limit=False, per_user_limit=True)
        with ThreadPoolExecutor(max_workers=16) as pool:
            outcomes = list(pool.map(lambda i: limiter.acquire(str(i % 2)).allowed, range(1000)))
        self.assertEqual(sum(outcomes), 200)

    def test_combined_concurrent_requests_cannot_overspend(self):
        limiter = self.limiter(per_user_limit=True)
        with ThreadPoolExecutor(max_workers=16) as pool:
            outcomes = list(pool.map(lambda i: limiter.acquire(str(i % 2)).allowed, range(1000)))
        self.assertEqual(sum(outcomes), 100)


if __name__ == "__main__":
    unittest.main()
