"""Periodic bounded cleanup, with graceful shutdown and redacted errors."""

import asyncio
import logging
import math
from collections.abc import Callable

logger = logging.getLogger(__name__)

CLEANUP_INTERVAL_SECONDS = 60.0


async def run_cleanup_loop(
    cleanup: Callable[[], object],
    stop: asyncio.Event,
    *,
    interval: float = CLEANUP_INTERVAL_SECONDS,
) -> None:
    """Wait between batches, never launch overlapping cleanup calls.

    The caller performs an initial batch and awaits this task during
    shutdown, before disposing the database engine.
    """
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("Cleanup interval must be positive.")
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except TimeoutError:
            if stop.is_set():
                break
            try:
                await asyncio.to_thread(cleanup)
            except Exception:  # noqa: BLE001 - periodic task boundary
                # Database exceptions can include sensitive auth information.
                logger.warning("Authentication maintenance failed; will retry.")
