"""Small per-process limiter for local deployments; use a shared limiter for multi-worker production."""
from collections import defaultdict, deque
from time import monotonic

from fastapi import HTTPException, Request

_events: dict[str, deque[float]] = defaultdict(deque)


def enforce_auth_rate_limit(request: Request) -> None:
    settings = request.app.state.settings
    key = request.client.host if request.client else "unknown"
    now = monotonic()
    window = max(settings.rate_limit_auth_window_seconds, 1)
    if len(_events) > 10_000:
        stale = [address for address, queue in _events.items() if not queue or now - queue[-1] > window]
        for address in stale:
            _events.pop(address, None)
    events = _events[key]
    while events and now - events[0] > window:
        events.popleft()
    if len(events) >= settings.rate_limit_auth_requests:
        retry_after = max(1, int(window - (now - events[0])))
        raise HTTPException(429, "Too many authentication requests. Try again shortly.", headers={"Retry-After": str(retry_after)})
    events.append(now)


def reset_rate_limits() -> None:
    """Test helper; safe to call only in isolated tests."""
    _events.clear()
