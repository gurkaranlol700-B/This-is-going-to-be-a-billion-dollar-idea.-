"""Retry decorator for flaky network calls (Gmail / Gemini APIs)."""

from collections.abc import Callable
from functools import wraps
from typing import TypeVar

from googleapiclient.errors import HttpError
from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_exponential

from app.config.settings import get_settings

T = TypeVar("T")

# HTTP status codes worth retrying: rate limiting and transient server errors.
# Client errors like 400/403/404/409 are deterministic — retrying just wastes
# time and quota, so they fail fast instead.
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def _is_retryable(exc: BaseException, exceptions: tuple[type[BaseException], ...]) -> bool:
    if isinstance(exc, HttpError):
        return exc.resp.status in _RETRYABLE_STATUS
    return isinstance(exc, exceptions)


def with_retry(
    exceptions: tuple[type[BaseException], ...] = (Exception,),
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """Retries the wrapped callable with bounded exponential backoff.

    Reads `max_retries` from settings at call time rather than decoration
    time, so importing a decorated module never forces settings to load.
    `HttpError`s are only retried for transient status codes; other listed
    exception types are always retried.
    """

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        def wrapper(*args, **kwargs) -> T:
            settings = get_settings()
            retrying = Retrying(
                stop=stop_after_attempt(settings.max_retries),
                wait=wait_exponential(multiplier=1, min=1, max=10),
                retry=retry_if_exception(lambda exc: _is_retryable(exc, exceptions)),
                reraise=True,
            )
            return retrying(func, *args, **kwargs)

        return wrapper

    return decorator
