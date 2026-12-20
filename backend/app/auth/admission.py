"""Bound expensive authentication work per operation and per process."""

import math
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from threading import Lock


class AuthOperation(StrEnum):
    LOGIN = "login"
    CALLBACK = "callback"
    SESSION = "session"
    LOGOUT = "logout"
    SELECT_COMPANY = "select_company"
    BUSINESS = "business"


@dataclass(frozen=True, slots=True)
class OperationLimit:
    burst: int
    refill_per_second: float
    max_in_flight: int

    def __post_init__(self):
        if (
            type(self.burst) is not int
            or self.burst < 1
            or not math.isfinite(self.refill_per_second)
            or self.refill_per_second <= 0
            or type(self.max_in_flight) is not int
            or self.max_in_flight < 1
        ):
            raise ValueError("Invalid authentication admission policy.")


# Initial single-worker development policy, not a per-client or distributed
# security boundary. Each operation has its own budget.
DEFAULT_LIMITS = {
    AuthOperation.LOGIN: OperationLimit(20, 0.5, 4),
    AuthOperation.CALLBACK: OperationLimit(20, 0.5, 4),
    AuthOperation.SESSION: OperationLimit(60, 5.0, 6),
    AuthOperation.LOGOUT: OperationLimit(20, 1.0, 4),
    AuthOperation.SELECT_COMPANY: OperationLimit(20, 1.0, 4),
    AuthOperation.BUSINESS: OperationLimit(20, 1.0, 2),
}


@dataclass(slots=True)
class _Bucket:
    tokens: float
    last_refill: float
    in_flight: int = 0


class RateLimited(Exception):
    """No slot/budget available; Retry-After is a conservative retry hint."""

    def __init__(self, retry_after: int):
        super().__init__("Authentication request rate limited.")
        self.retry_after = retry_after


class AuthAdmission:
    """Thread-safe fixed-cardinality token buckets and in-flight work caps."""

    def __init__(
        self,
        limits: Mapping[AuthOperation, OperationLimit] | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._limits = dict(DEFAULT_LIMITS if limits is None else limits)
        if set(self._limits) != set(AuthOperation) or not all(
            isinstance(limit, OperationLimit) for limit in self._limits.values()
        ):
            raise ValueError("Provide limits for every authentication operation.")
        self._clock = clock
        now = clock()
        self._buckets = {
            operation: _Bucket(float(limit.burst), now)
            for operation, limit in self._limits.items()
        }
        self._lock = Lock()

    @contextmanager
    def reserve(self, operation: AuthOperation) -> Iterator[None]:
        """Fail immediately on saturation; always release an admitted slot."""
        if not isinstance(operation, AuthOperation):
            raise TypeError("An authentication operation is required.")
        limit = self._limits[operation]
        with self._lock:
            bucket = self._buckets[operation]
            now = max(bucket.last_refill, self._clock())
            bucket.tokens = min(
                float(limit.burst),
                bucket.tokens + (now - bucket.last_refill) * limit.refill_per_second,
            )
            bucket.last_refill = now
            if bucket.in_flight >= limit.max_in_flight:
                raise RateLimited(1)
            if bucket.tokens < 1:
                raise RateLimited(
                    max(1, math.ceil((1 - bucket.tokens) / limit.refill_per_second))
                )
            bucket.tokens -= 1
            bucket.in_flight += 1
        try:
            yield
        finally:
            with self._lock:
                bucket.in_flight -= 1
