"""Exercise the periodic cleanup task without any external service."""

import asyncio

import pytest

from backend.app.auth.maintenance import run_cleanup_loop


def test_already_stopped_does_no_work():
    async def run():
        stop = asyncio.Event()
        stop.set()
        await run_cleanup_loop(lambda: pytest.fail("Cleanup after stop"), stop)

    asyncio.run(run())


def test_retry_after_failure_without_logging_sensitive_details(caplog):
    calls = []

    async def run():
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()

        def cleanup():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("synthetic-private-database-secret")
            loop.call_soon_threadsafe(stop.set)

        await asyncio.wait_for(
            run_cleanup_loop(cleanup, stop, interval=0.005), timeout=3
        )

    asyncio.run(run())
    assert len(calls) == 2
    assert "Authentication maintenance failed; will retry." in caplog.text
    assert "synthetic-private-database-secret" not in caplog.text


@pytest.mark.parametrize("interval", [0, -1, float("nan"), float("inf")])
def test_invalid_interval(interval):
    async def run():
        with pytest.raises(ValueError):
            await run_cleanup_loop(lambda: None, asyncio.Event(), interval=interval)

    asyncio.run(run())
