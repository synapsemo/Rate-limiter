"""Run:  python demo.py

Shows global vs per-user behaviour with the default 100 tokens/minute.
"""
from ratelimiter import RateLimiter, Scope


def run(scope: Scope) -> None:
    limiter = RateLimiter(scope=scope, user_limit=100, global_limit=100, period=60)
    alice_ok = bob_ok = 0
    # Alice is noisy: 150 requests. Bob then sends 50.
    for _ in range(150):
        alice_ok += limiter.allow("alice").allowed
    for _ in range(50):
        bob_ok += limiter.allow("bob").allowed
    print(f"{scope.value:>6}: alice allowed={alice_ok:3d}/150   bob allowed={bob_ok:3d}/50")


if __name__ == "__main__":
    for s in (Scope.GLOBAL, Scope.USER, Scope.BOTH):
        run(s)
    limiter = RateLimiter(scope=Scope.USER)
    limiter.allow("carol", cost=100)
    blocked = limiter.allow("carol")
    print(f"After spending 100 tokens, carol must wait {blocked.retry_after:.2f}s")
