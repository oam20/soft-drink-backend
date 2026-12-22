import time

from django.core.cache import cache

from shared.exceptions import DomainError


class SlidingWindowRateLimiter:
    """Sliding-window rate limiter backed by Django cache (Redis in prod, locmem locally)."""

    def check(self, key: str, *, limit: int, window_seconds: int) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        cache_key = f"rl:{key}"
        entries: list[float] = cache.get(cache_key) or []
        entries = [ts for ts in entries if ts > cutoff]
        if len(entries) >= limit:
            retry_after = max(1, int(window_seconds - (now - entries[0])))
            raise DomainError(
                status_code=429,
                code="RATE_LIMITED",
                message="Rate limit exceeded. Please wait before trying again.",
                headers={"Retry-After": str(retry_after)},
            )
        entries.append(now)
        cache.set(cache_key, entries, timeout=window_seconds)

    def reset(self) -> None:
        cache.clear()


rate_limiter = SlidingWindowRateLimiter()
