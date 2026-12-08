"""Shared HTTP timeout, retry/backoff, and lightweight per-provider circuit breaker."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_PROVIDER_TIMEOUT = httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0)
LONG_PROVIDER_TIMEOUT = httpx.Timeout(connect=5.0, read=45.0, write=10.0, pool=5.0)

DEFAULT_RETRY_STATUSES: frozenset[int] = frozenset({429, 500, 502, 503, 504})
TRANSIENT_HTTPX_ERRORS = (
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.RemoteProtocolError,
)


class ProviderCircuitOpenError(httpx.TransportError):
    """Raised when a provider's circuit breaker is open due to consecutive transient failures."""

    def __init__(self, provider: str, retry_after_seconds: float) -> None:
        self.provider = provider
        self.retry_after_seconds = max(0.0, retry_after_seconds)
        super().__init__(
            f"Circuit breaker open for provider '{provider}' "
            f"(retry in {self.retry_after_seconds:.1f}s)"
        )


@dataclass
class _CircuitState:
    consecutive_failures: int = 0
    opened_until_monotonic: float = 0.0
    total_opens: int = 0


class ProviderCircuitBreaker:
    """In-process lightweight circuit breaker keyed by external provider name."""

    def __init__(
        self,
        *,
        failure_threshold: int = 5,
        cooldown_seconds: float = 60.0,
    ) -> None:
        self._failure_threshold = max(1, int(failure_threshold))
        self._cooldown_seconds = max(1.0, float(cooldown_seconds))
        self._states: dict[str, _CircuitState] = {}

    def _state(self, provider: str) -> _CircuitState:
        key = provider.strip().lower() or "default"
        state = self._states.get(key)
        if state is None:
            state = _CircuitState()
            self._states[key] = state
        return state

    def check_allowed(self, provider: str, *, now: float | None = None) -> None:
        state = self._state(provider)
        current = time.monotonic() if now is None else now
        if state.opened_until_monotonic > current:
            remaining = state.opened_until_monotonic - current
            raise ProviderCircuitOpenError(provider, remaining)

    def record_success(self, provider: str) -> None:
        state = self._state(provider)
        state.consecutive_failures = 0
        state.opened_until_monotonic = 0.0

    def record_failure(self, provider: str, *, now: float | None = None) -> None:
        state = self._state(provider)
        current = time.monotonic() if now is None else now
        state.consecutive_failures += 1
        if state.consecutive_failures >= self._failure_threshold:
            state.opened_until_monotonic = current + self._cooldown_seconds
            state.total_opens += 1
            logger.warning(
                "[http_resilience] circuit breaker OPEN for provider=%s "
                "after %d consecutive failures (cooldown=%.0fs)",
                provider,
                state.consecutive_failures,
                self._cooldown_seconds,
            )

    def snapshot(self, *, now: float | None = None) -> dict[str, dict[str, Any]]:
        current = time.monotonic() if now is None else now
        out: dict[str, dict[str, Any]] = {}
        for provider, state in sorted(self._states.items()):
            remaining = max(0.0, state.opened_until_monotonic - current)
            out[provider] = {
                "state": "open" if remaining > 0 else "closed",
                "consecutive_failures": state.consecutive_failures,
                "retry_after_seconds": round(remaining, 2),
                "total_opens": state.total_opens,
            }
        return out

    def reset(self, provider: str | None = None) -> None:
        if provider is None:
            self._states.clear()
        else:
            self._states.pop(provider.strip().lower(), None)


_DEFAULT_BREAKER = ProviderCircuitBreaker()


def get_circuit_breaker_snapshot() -> dict[str, dict[str, Any]]:
    """Return read-only status snapshot of all tracked provider circuit breakers."""
    return _DEFAULT_BREAKER.snapshot()


def reset_circuit_breakers(provider: str | None = None) -> None:
    """Reset one or all provider circuit breakers (useful for tests or manual recovery)."""
    _DEFAULT_BREAKER.reset(provider)


def _compute_backoff_seconds(
    attempt: int,
    *,
    base_backoff_seconds: float,
    max_backoff_seconds: float,
    retry_after_header: str | None = None,
) -> float:
    if retry_after_header:
        try:
            parsed = float(retry_after_header.strip())
            if parsed >= 0:
                return min(parsed, max_backoff_seconds)
        except ValueError:
            pass
    delay = base_backoff_seconds * (2**attempt)
    return min(max(0.0, delay), max_backoff_seconds)


async def request_with_resilience(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    provider: str,
    max_retries: int = 2,
    base_backoff_seconds: float = 0.5,
    max_backoff_seconds: float = 4.0,
    retry_statuses: frozenset[int] = DEFAULT_RETRY_STATUSES,
    breaker: ProviderCircuitBreaker | None = None,
    before_retry: Callable[[], Awaitable[Any]] | None = None,
    **kwargs: Any,
) -> httpx.Response:
    """Execute an async HTTP request with bounded retries, backoff, and circuit breaker."""
    active_breaker = breaker or _DEFAULT_BREAKER
    active_breaker.check_allowed(provider)

    attempts = max(1, int(max_retries) + 1)
    upper_method = method.upper()
    last_response: httpx.Response | None = None

    for attempt in range(attempts):
        if attempt > 0 and before_retry is not None:
            await before_retry()
        try:
            if upper_method == "GET":
                response = await client.get(url, **kwargs)
            else:
                response = await client.request(upper_method, url, **kwargs)
        except TRANSIENT_HTTPX_ERRORS as exc:
            if attempt + 1 < attempts:
                delay = _compute_backoff_seconds(
                    attempt,
                    base_backoff_seconds=base_backoff_seconds,
                    max_backoff_seconds=max_backoff_seconds,
                )
                logger.warning(
                    "[http_resilience] transient %s on provider=%s (attempt %d/%d), retrying in %.2fs",
                    type(exc).__name__,
                    provider,
                    attempt + 1,
                    attempts,
                    delay,
                )
                if delay > 0:
                    await asyncio.sleep(delay)
                continue
            active_breaker.record_failure(provider)
            raise

        last_response = response
        if response.status_code in retry_statuses:
            if attempt + 1 < attempts:
                retry_after = (
                    response.headers.get("Retry-After")
                    if getattr(response, "headers", None) is not None
                    else None
                )
                delay = _compute_backoff_seconds(
                    attempt,
                    base_backoff_seconds=base_backoff_seconds,
                    max_backoff_seconds=max_backoff_seconds,
                    retry_after_header=retry_after,
                )
                logger.warning(
                    "[http_resilience] HTTP %d from provider=%s (attempt %d/%d), retrying in %.2fs",
                    response.status_code,
                    provider,
                    attempt + 1,
                    attempts,
                    delay,
                )
                if delay > 0:
                    await asyncio.sleep(delay)
                continue
            active_breaker.record_failure(provider)
            return response

        active_breaker.record_success(provider)
        return response

    assert last_response is not None  # pragma: no cover
    return last_response


async def resilient_get(
    client: httpx.AsyncClient,
    url: str,
    *,
    provider: str,
    max_retries: int = 2,
    base_backoff_seconds: float = 0.5,
    max_backoff_seconds: float = 4.0,
    retry_statuses: frozenset[int] = DEFAULT_RETRY_STATUSES,
    breaker: ProviderCircuitBreaker | None = None,
    before_retry: Callable[[], Awaitable[Any]] | None = None,
    **kwargs: Any,
) -> httpx.Response:
    """Convenience wrapper around request_with_resilience for HTTP GET."""
    return await request_with_resilience(
        client,
        "GET",
        url,
        provider=provider,
        max_retries=max_retries,
        base_backoff_seconds=base_backoff_seconds,
        max_backoff_seconds=max_backoff_seconds,
        retry_statuses=retry_statuses,
        breaker=breaker,
        before_retry=before_retry,
        **kwargs,
    )
