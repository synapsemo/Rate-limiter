# Python Rate Limiter (Token Bucket, 100 tokens / minute)

A small, dependency-free, thread-safe rate limiter. Supports a **global** limit, a **per-user** limit, or **both**.

## Project layout

| File | Purpose |
|------|---------|
| `ratelimiter/token_bucket.py` | The core algorithm. `TokenBucket` holds up to 100 tokens and refills at 100/60 ≈ 1.67 tokens/sec. Refill is *lazy* (computed from elapsed time on each call, no background thread). Returns a `Decision` (allowed, remaining, retry_after, limit, scope). Uses a lock so it's safe across threads and an injectable clock so it's testable. |
| `ratelimiter/limiter.py` | `RateLimiter` – the public class. Chooses the strategy via `Scope`: `GLOBAL` (one shared bucket), `USER` (one bucket per `user_id`, created on demand), or `BOTH` (user bucket first, then global; the user token is refunded if global rejects). Also evicts buckets idle for ≥ 1 period so memory stays bounded. |
| `ratelimiter/__init__.py` | Exposes `RateLimiter`, `Scope`, `TokenBucket`, `Decision` for easy imports. |
| `demo.py` | Runnable example comparing the three scopes with a noisy user (Alice) and a normal user (Bob). |
| `tests/test_limiter.py` | `unittest` suite using a fake clock: burst limit, refill, capacity cap, oversized cost, thread-safety, global sharing, per-user isolation, refund logic, idle eviction. |
| `index.html` | Optional interactive visual simulator of the same algorithm (open in a browser). |
| `README.md` | This file. |

## Quick start

```python
from ratelimiter import RateLimiter, Scope

limiter = RateLimiter(scope=Scope.USER, user_limit=100, period=60)

decision = limiter.allow("alice")          # cost=1 by default
if not decision.allowed:
    print(f"Slow down, retry in {decision.retry_after:.1f}s")
```

Run the demo and tests (Python 3.8+):

```bash
python demo.py
python -m unittest discover -s tests -v
```

## Global vs per-user – which to choose?

| Scope | How it works | Good for | Downside |
|-------|--------------|----------|----------|
| `GLOBAL` | One bucket shared by all callers | Protecting a fragile backend / paid upstream API quota | One heavy user can starve everyone |
| `USER` | One bucket per user id | Fairness, abuse prevention | Total load = users × limit |
| `BOTH` | Must pass both checks | Production APIs | Slightly more state |

## How the token bucket works

1. The bucket starts full (100 tokens).
2. Each request spends `cost` tokens (default 1).
3. Tokens regenerate continuously: `elapsed_seconds × 100 / 60`, capped at 100.
4. If there aren't enough tokens the request is rejected and `retry_after` tells the caller how long to wait (e.g. return HTTP 429 with a `Retry-After` header).

## Limitations / scaling

* State lives in process memory. With multiple servers each would have its own counters. To share limits, port the same logic to **Redis** (store `tokens` + `last_refill` in a hash and update atomically with a Lua script).
* A request costing more than the bucket capacity is always rejected (`retry_after = inf`).
