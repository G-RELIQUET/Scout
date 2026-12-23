"""Stand-ins shared by several tests."""

import asyncio
import heapq
import itertools
from datetime import UTC, datetime, timedelta

START = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)


class FakeClock:
    """Time that moves only when the test says so. A day passes in no time.

    Works for code whose every wait goes through ``Clock.sleep``.
    """

    def __init__(self, start: datetime = START) -> None:
        self._now = start
        self._waiting: list[tuple[datetime, int, asyncio.Future[None]]] = []
        self._order = itertools.count()

    def now(self) -> datetime:
        return self._now

    async def sleep(self, seconds: float) -> None:
        wake = asyncio.get_running_loop().create_future()
        until = self._now + timedelta(seconds=max(seconds, 0))
        heapq.heappush(self._waiting, (until, next(self._order), wake))
        await wake

    async def advance(self, length: timedelta = timedelta()) -> None:
        """Let time pass, waking each sleeper at its own moment."""
        end = self._now + length
        await _settle()
        while self._waiting and self._waiting[0][0] <= end:
            moment, _, wake = heapq.heappop(self._waiting)
            self._now = max(self._now, moment)
            if not wake.done():
                wake.set_result(None)
                await _settle()
        self._now = max(self._now, end)

    def computer_sleeps(self, length: timedelta) -> None:
        """Time moves on while nobody is awake to see it. Follow with ``advance``."""
        self._now += length


async def _settle() -> None:
    """Let every coroutine that can move go as far as it can.

    Code that never rests would burn the user's processor: the test fails.
    """
    ready = asyncio.get_running_loop()._ready  # private, but nothing else tells
    for _ in range(500):
        await asyncio.sleep(0)
        if not ready:
            return
    raise AssertionError("something never rests")
