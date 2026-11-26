"""Run with python3 example.py; no third-party packages required."""

from rate_limiter import RateLimiter


def main() -> None:
    global_only = RateLimiter()
    print("Global: Alice spends 100:", global_only.acquire("alice", cost=100))
    print("Global: Bob shares the exhausted bucket:", global_only.acquire("bob"))

    per_user = RateLimiter(global_limit=False, per_user_limit=True)
    print("Per-user: Alice spends 100:", per_user.acquire("alice", cost=100))
    print("Per-user: Alice tries again:", per_user.acquire("alice"))
    print("Per-user: Bob has his own allowance:", per_user.acquire("bob"))

    combined = RateLimiter(global_limit=True, per_user_limit=True)
    print("Combined: Alice spends 100:", combined.acquire("alice", cost=100))
    print("Combined: Bob is blocked by global limit:", combined.acquire("bob"))


if __name__ == "__main__":
    main()
