import pytest

from app.rate_limit import reset_rate_limits


@pytest.fixture(autouse=True)
def isolate_process_local_rate_limiter():
    reset_rate_limits()
    yield
    reset_rate_limits()
