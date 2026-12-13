"""Bounded retries with exponential backoff.

Only the exception types listed in `retry_on` are retried (transient service
errors). Anything else, such as a programming error, fails immediately.
"""
from __future__ import annotations

import time
from typing import Callable, TypeVar

from workflow.config import RetrySettings
from workflow.infra.logger import WorkflowLogger

T = TypeVar("T")


class RetryExhaustedError(Exception):
    """Raised when every attempt failed with a retryable error."""

    def __init__(self, attempts: int, last_error: Exception) -> None:
        super().__init__(f"gave up after {attempts} attempts: {last_error}")
        self.attempts = attempts
        self.last_error = last_error


class RetryPolicy:
    """Calls a function up to `max_attempts` times, logging every attempt."""

    def __init__(
        self,
        settings: RetrySettings,
        logger: WorkflowLogger,
        retry_on: tuple[type[Exception], ...],
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """`sleep` is injectable so tests do not really wait."""
        if settings.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self._settings = settings
        self._logger = logger
        self._retry_on = retry_on
        self._sleep = sleep

    def delay_for(self, attempt: int) -> float:
        """Wait time after a failed `attempt`: base, 2x base, 4x base ..."""
        return self._settings.base_delay_seconds * 2 ** (attempt - 1)

    def call(self, func: Callable[[], T], *, event_id: str, step: str) -> T:
        """Run `func`; retry on transient errors; raise RetryExhaustedError at the end."""
        max_attempts = self._settings.max_attempts
        for attempt in range(1, max_attempts + 1):
            try:
                result = func()
            except self._retry_on as exc:
                error = f"{type(exc).__name__}: {exc}"
                if attempt == max_attempts:
                    self._logger.log(event_id, step, "ATTEMPT_FAILED",
                                     f"{error}; no attempts left", attempt)
                    raise RetryExhaustedError(attempt, exc) from exc
                delay = self.delay_for(attempt)
                self._logger.log(event_id, step, "ATTEMPT_FAILED",
                                 f"{error}; retrying in {delay:g}s", attempt)
                self._sleep(delay)
            else:
                self._logger.log(event_id, step, "ATTEMPT_OK", "call succeeded", attempt)
                return result
        raise AssertionError("unreachable")  # loop always returns or raises
