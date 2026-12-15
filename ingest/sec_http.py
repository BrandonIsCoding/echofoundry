"""Polite, resilient HTTP access to SEC EDGAR.

SEC fair-access rules cap automated traffic at 10 requests per second and
require a descriptive User-Agent. This client enforces a conservative minimum
gap between requests (default 0.2 s, i.e. 5 requests per second) across ALL
calls made through one instance, and retries transient failures (429, 5xx,
connection errors, timeouts) with exponential backoff that honours
Retry-After. Client errors such as 404 are raised immediately, never retried.

Clock, sleep and session are injectable so the behaviour is testable offline.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable

import requests

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
MAX_RETRY_AFTER_SECONDS = 120.0
MAX_BACKOFF_SECONDS = 60.0


class SecRequestError(RuntimeError):
    """A request kept failing with transient errors until retries ran out."""


class SecHttpClient:
    def __init__(
        self,
        user_agent: str,
        *,
        min_interval: float = 0.2,
        max_retries: int = 5,
        backoff_base: float = 1.0,
        timeout: float = 30.0,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        if not user_agent or not user_agent.strip():
            raise ValueError("A descriptive SEC User-Agent is required.")

        if min_interval < 0 or max_retries < 0 or backoff_base < 0:
            raise ValueError(
                "min_interval, max_retries and backoff_base cannot be negative."
            )

        self._user_agent = user_agent.strip()
        self._min_interval = min_interval
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._timeout = timeout
        self._session = session if session is not None else requests.Session()
        self._sleep = sleep
        self._monotonic = monotonic
        self._jitter = jitter
        self._last_request_at = float("-inf")

    def _throttle(self) -> None:
        now = self._monotonic()
        wait = self._last_request_at + self._min_interval - now

        if wait > 0:
            self._sleep(wait)
            now = self._monotonic()

        self._last_request_at = now

    @staticmethod
    def _retry_after_seconds(response: requests.Response) -> float | None:
        value = response.headers.get("Retry-After")

        if value is None:
            return None

        try:
            seconds = float(value)
        except ValueError:
            return None  # an HTTP-date; fall back to plain backoff

        return min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)

    def _backoff_delay(self, attempt: int, retry_after: float | None) -> float:
        exponential = min(self._backoff_base * (2**attempt), MAX_BACKOFF_SECONDS)
        base = max(exponential, retry_after or 0.0)
        return base + self._jitter() * 0.25 * self._backoff_base

    def get(
        self,
        url: str,
        *,
        accept: str = "*/*",
        timeout: float | None = None,
    ) -> requests.Response:
        """GET ``url`` with throttling and retries; return a successful response."""
        headers = {"User-Agent": self._user_agent, "Accept": accept}
        request_timeout = self._timeout if timeout is None else timeout
        last_error: Exception | None = None

        for attempt in range(self._max_retries + 1):
            retry_after: float | None = None
            self._throttle()

            try:
                response = self._session.get(
                    url, headers=headers, timeout=request_timeout
                )
            except (requests.ConnectionError, requests.Timeout) as error:
                last_error = error
            else:
                if response.status_code not in RETRYABLE_STATUS:
                    response.raise_for_status()
                    return response

                last_error = SecRequestError(
                    f"HTTP {response.status_code} for {url}"
                )
                retry_after = self._retry_after_seconds(response)

            if attempt < self._max_retries:
                self._sleep(self._backoff_delay(attempt, retry_after))

        raise SecRequestError(
            f"Giving up on {url} after {self._max_retries + 1} attempts: "
            f"{last_error}"
        ) from last_error
