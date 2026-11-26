# Python rate limiter: 100 tokens per minute

A dependency-free, thread-safe token-bucket implementation supporting a global
limit, a per-user limit, or both together. Requires Python 3.9 or newer.

## Files

| File | Purpose |
| --- | --- |
| `rate_limiter.py` | Implements `RateLimiter`, immutable `Decision` results, internal bucket state, refill arithmetic, locking, and safe user-bucket cleanup. |
| `example.py` | Runnable demonstration of global, per-user, and combined modes with Alice and Bob. |
| `test_rate_limiter.py` | Standard-library tests for refill boundaries, independent users, atomic deductions, validation, cleanup, and concurrent requests. Uses a fake clock so tests need no sleeps. |
| `README.md` | Explains the files, algorithm, API, usage, testing, and deployment limitations. |

## Run

Extract the archive and open its `rate_limiter` directory, then run:

```sh
python3 example.py
python3 -m unittest discover -s . -p 'test_*.py' -v
```

No installation or requirements file is necessary: all imports are from Python's
standard library. To use it in another project, copy `rate_limiter.py` into that
project and import `RateLimiter`.

## Select a mode

```python
from rate_limiter import RateLimiter

# 100 tokens shared by every user.
global_limiter = RateLimiter()
global_decision = global_limiter.acquire()

# 100 tokens for each user independently.
user_limiter = RateLimiter(global_limit=False, per_user_limit=True)
user_decision = user_limiter.acquire("alice")

# Every accepted request consumes one token from each applicable bucket.
combined_limiter = RateLimiter(global_limit=True, per_user_limit=True)
combined_decision = combined_limiter.acquire("alice")

if combined_decision.allowed:
    print("Proceed; tokens remaining:", combined_decision.remaining)
else:
    print("Blocked by:", combined_decision.blocked_by)
    print("Try again in", combined_decision.retry_after, "seconds")
```

Create the limiter once at application startup and reuse that same instance for
all relevant requests. Creating one per request resets the allowance. These
three example instances are independent; use the combined instance when both
scopes must be checked atomically.

| Mode | Bucket sharing | Effect when Alice spends 100 immediately |
| --- | --- | --- |
| Global | One bucket for everyone | Bob must wait for refill too. |
| Per-user | One bucket per user ID | Bob still has his own 100 tokens. |
| Combined | One global bucket plus one per user | Bob is blocked by the global bucket. |

With identical global and per-user settings, the global limit is already the
tighter aggregate constraint. Combined mode still explicitly checks both scopes;
it does not allow each user 100 additional requests beyond the global budget.

## How the algorithm works

Each bucket starts full with **100 tokens**. The refill rate is **100 / 60 tokens
per second**, so one token becomes available every **0.6 seconds**. A normal
request spends one token; `acquire("alice", cost=5)` spends five.

On each attempt:

1. Acquire a lock and read the monotonic clock.
2. Refill applicable buckets by elapsed time, capped at 100 tokens.
3. Check whether every applicable bucket can cover the requested cost.
4. If any bucket cannot, reject without deducting from either bucket and compute
   the time needed for all buckets to afford the request.
5. Otherwise, deduct from all applicable buckets and allow the request.

Refill is lazy: no background thread or timer is required. Internally, each
token is represented by 60 billion integer credit units, and each elapsed
nanosecond adds `tokens_per_minute` units. This preserves fractional tokens
without floating-point accumulation. The default monotonic clock is unaffected
by changes to the wall clock. One lock makes checking and charging both scopes
atomic across threads sharing the instance.

**This is a burst-capable token bucket, not a strict rolling-window counter.**
It permits an immediate burst of 100, then refills continuously. For example,
after spending 100 at startup, another 50 can be spent 30 seconds later. It can
therefore accept more than 100 requests within some 60-second intervals, while
its sustained refill rate remains 100 tokens/minute.

## API and results

`RateLimiter(global_limit=True, per_user_limit=False, tokens_per_minute=100,
capacity=100, clock=monotonic_ns)` configures an instance. Rate and capacity must
be positive integers; at least one scope must be enabled. The optional clock is
for tests and must return monotonic integer nanoseconds.

`acquire(user_id=None, *, cost=1)` returns immediately; it never sleeps.

| Result field | Meaning |
| --- | --- |
| `allowed` | Whether the request was accepted and charged. |
| `remaining` | Whole tokens remaining in the most constrained applicable bucket, after charging if accepted. This is a snapshot. |
| `retry_after` | Seconds until all applicable buckets could afford this cost, assuming no intervening accepted requests; zero on success. |
| `blocked_by` | Tuple containing `"global"`, `"user"`, both, or neither. |

Costs must be integers from 1 through capacity. Invalid configuration, costs,
or missing/blank user IDs in per-user mode raise `ValueError` without charging.
User IDs are exact, case-sensitive strings. Obtain them from your authenticated
identity layer; do not let callers change identities to obtain fresh allowances.
The global-only mode ignores the optional user ID.

For an HTTP integration, map a denied decision to status 429 and set the
`Retry-After` header to `str(math.ceil(decision.retry_after))`. The retry delay is
an estimate, not a reservation: competing requests may consume refilled tokens.

## Memory and deployment

`prune_idle_users()` removes fully refilled user buckets and returns how many
were removed. Removing only full buckets preserves the allowance when a user
returns. Call it periodically if the application sees many distinct users;
there is no automatic cleanup. The scan takes O(tracked users) time while holding
the lock. Normal attempts take O(1) expected time. Memory is O(tracked users).

This implementation coordinates **one Python process and one shared instance**.
State resets on process restart. Separate workers, server instances, and separate
limiter instances have independent budgets. For a deployment-wide limit across
processes or servers, use a shared store such as Redis with an atomic operation
covering both scope checks and deductions; that distributed backend is not
included here.

Accepted attempts are charged immediately, even if the subsequent application
operation fails. There is no refund, queue, fairness guarantee, or blocking wait.
