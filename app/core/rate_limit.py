from collections import defaultdict, deque
from threading import Lock
import time
from typing import Callable

from fastapi import HTTPException, Request, status


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by client IP and route."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str, *, limit: int, window_seconds: int) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many requests. Please try again later.",
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = SlidingWindowRateLimiter()


def client_ip_from_request(request: Request) -> str:
    """Best-effort client IP behind one trusted reverse proxy (Render).

    The proxy appends the address it saw to X-Forwarded-For, so the LAST entry
    is the real client. Earlier entries are client-supplied and can be forged,
    so trusting the first one would let anyone dodge the limit.
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    entries = [part.strip() for part in forwarded.split(",") if part.strip()]
    if entries:
        return entries[-1]
    return request.client.host if request.client else "unknown"


def rate_limit(limit: int, window_seconds: int) -> Callable[[Request], None]:
    """FastAPI dependency enforcing a per-IP sliding-window rate limit."""

    def _dependency(request: Request) -> None:
        client_ip = client_ip_from_request(request)
        key = f"{request.url.path}:{client_ip}"
        rate_limiter.check(key, limit=limit, window_seconds=window_seconds)

    return _dependency
