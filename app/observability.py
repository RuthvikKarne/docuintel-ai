"""Optional error reporting setup; disabled unless an operator configures a DSN."""
from app.config import Settings

_initialized = False


def configure_error_reporting(settings: Settings) -> None:
    global _initialized
    if not settings.sentry_dsn or _initialized:
        return
    import sentry_sdk
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.sentry_environment,
        send_default_pii=False,
        traces_sample_rate=0.05,
        integrations=[FastApiIntegration(), SqlalchemyIntegration()],
    )
    _initialized = True


def report_exception(exc: BaseException) -> None:
    try:
        import sentry_sdk
        sentry_sdk.capture_exception(exc)
    except ImportError:
        return
