"""Bounded authentication admission with a deterministic clock."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from backend.app.auth.admission import (
    AuthAdmission,
    AuthOperation,
    OperationLimit,
    RateLimited,
)


def policy(burst=2, refill=0.5, active=1):
    return {op: OperationLimit(burst, refill, active) for op in AuthOperation}


def test_burst_refill_and_retry_after():
    now = [0.0]
    admission = AuthAdmission(policy(), clock=lambda: now[0])
    for _ in range(2):
        with admission.reserve(AuthOperation.LOGIN):
            pass
    with pytest.raises(RateLimited) as error, admission.reserve(AuthOperation.LOGIN):
        pytest.fail("Empty budget accepted")
    assert error.value.retry_after == 2
    now[0] = 1.1
    with pytest.raises(RateLimited) as error, admission.reserve(AuthOperation.LOGIN):
        pytest.fail("Partial token accepted")
    assert error.value.retry_after == 1
    now[0] = 2.0
    with admission.reserve(AuthOperation.LOGIN):
        pass


def test_separate_operation_budgets():
    admission = AuthAdmission(policy(burst=1), clock=lambda: 0.0)
    with admission.reserve(AuthOperation.LOGIN):
        for op in (AuthOperation.CALLBACK, AuthOperation.SESSION, AuthOperation.LOGOUT):
            with admission.reserve(op):
                pass
    with pytest.raises(RateLimited), admission.reserve(AuthOperation.LOGIN):
        pytest.fail("Exhausted login budget accepted")


def test_active_slots_released_across_threads():
    admission = AuthAdmission(policy(), clock=lambda: 0.0)
    started, release = Event(), Event()

    def hold():
        with admission.reserve(AuthOperation.CALLBACK):
            started.set()
            assert release.wait(timeout=3)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(hold)
        try:
            assert started.wait(timeout=3)
            with pytest.raises(RateLimited), admission.reserve(AuthOperation.CALLBACK):
                pytest.fail("Concurrent work cap ignored")
        finally:
            release.set()
        future.result(timeout=3)
    with admission.reserve(AuthOperation.CALLBACK):
        pass


def test_exception_releases_slot_but_consumes_token():
    admission = AuthAdmission(policy(), clock=lambda: 0.0)
    with pytest.raises(RuntimeError), admission.reserve(AuthOperation.SESSION):
        raise RuntimeError("synthetic")
    with admission.reserve(AuthOperation.SESSION):
        pass
    with pytest.raises(RateLimited), admission.reserve(AuthOperation.SESSION):
        pytest.fail("Failed operations must count toward quota")


def test_idle_time_does_not_increase_burst_capacity():
    now = [0.0]
    admission = AuthAdmission(policy(burst=1), clock=lambda: now[0])
    with admission.reserve(AuthOperation.LOGOUT):
        pass
    now[0] = 10000.0
    with admission.reserve(AuthOperation.LOGOUT):
        pass
    with pytest.raises(RateLimited), admission.reserve(AuthOperation.LOGOUT):
        pytest.fail("Burst cap exceeded")


def test_backwards_clock_does_not_refill_bucket():
    now = [10.0]
    admission = AuthAdmission(policy(burst=1), clock=lambda: now[0])
    with admission.reserve(AuthOperation.LOGIN):
        pass
    now[0] = 0.0
    with pytest.raises(RateLimited), admission.reserve(AuthOperation.LOGIN):
        pytest.fail("Clock rollback refilled bucket")


@pytest.mark.parametrize(
    "args",
    [
        (0, 1, 1),
        (1, 0, 1),
        (1, float("inf"), 1),
        (1, float("nan"), 1),
        (1, 1, 0),
        (True, 1, 1),
    ],
)
def test_invalid_policy(args):
    with pytest.raises(ValueError):
        OperationLimit(*args)


def test_policy_requires_all_operations():
    with pytest.raises(ValueError):
        AuthAdmission({AuthOperation.LOGIN: OperationLimit(1, 1, 1)})


def test_operation_must_be_enum():
    with pytest.raises(TypeError), AuthAdmission().reserve("login"):
        pytest.fail("Arbitrary operation key accepted")
