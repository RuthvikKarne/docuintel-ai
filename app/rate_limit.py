"""Shared Redis sliding-window limiter with a process-local development fallback."""
from collections import defaultdict, deque
from functools import lru_cache
from time import monotonic
import uuid

from fastapi import HTTPException, Request

_events: dict[str, deque[float]] = defaultdict(deque)

_REDIS_SLIDING_WINDOW = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local window = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window)
local count = redis.call('ZCARD', KEYS[1])
if count >= limit then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  return {0, math.max(1, tonumber(oldest[2]) + window - now)}
end
redis.call('ZADD', KEYS[1], now, ARGV[3])
redis.call('PEXPIRE', KEYS[1], window)
return {1, 0}
"""


@lru_cache(maxsize=8)
def _redis_client(url: str):
    from redis import Redis
    return Redis.from_url(url, decode_responses=True, socket_connect_timeout=1, socket_timeout=1)


def check_rate_limit_store(url: str) -> None:
    from redis.exceptions import RedisError
    try:
        _redis_client(url).ping()
    except (RedisError, OSError) as exc:
        raise RuntimeError("Configured Redis rate-limit store is unavailable.") from exc


def _enforce_shared_limit(url: str, key: str, limit: int, window: int) -> None:
    from redis.exceptions import RedisError
    try:
        allowed, retry_ms = _redis_client(url).eval(
            _REDIS_SLIDING_WINDOW, 1, f"docuintel:auth-rate:{key}",
            max(window, 1) * 1000, max(limit, 1), f"{monotonic()}:{uuid.uuid4().hex}",
        )
    except (RedisError, OSError) as exc:
        raise HTTPException(503, "Authentication rate limiting is unavailable.") from exc
    if not int(allowed):
        retry_after = max(1, (int(retry_ms) + 999) // 1000)
        raise HTTPException(429, "Too many authentication requests. Try again shortly.",
                            headers={"Retry-After": str(retry_after)})


def enforce_auth_rate_limit(request: Request) -> None:
    settings = request.app.state.settings
    address = request.client.host if request.client else "unknown"
    if settings.rate_limit_redis_url:
        _enforce_shared_limit(settings.rate_limit_redis_url, address,
                              settings.rate_limit_auth_requests, settings.rate_limit_auth_window_seconds)
        return

    now = monotonic()
    window = max(settings.rate_limit_auth_window_seconds, 1)
    if len(_events) > 10_000:
        stale = [ip for ip, queue in _events.items() if not queue or now - queue[-1] > window]
        for ip in stale:
            _events.pop(ip, None)
    events = _events[address]
    while events and now - events[0] > window:
        events.popleft()
    limit = max(settings.rate_limit_auth_requests, 1)
    if len(events) >= limit:
        retry_after = max(1, int(window - (now - events[0])))
        raise HTTPException(429, "Too many authentication requests. Try again shortly.", headers={"Retry-After": str(retry_after)})
    events.append(now)


def reset_rate_limits() -> None:
    """Test helper; safe to call only in isolated tests."""
    _events.clear()
