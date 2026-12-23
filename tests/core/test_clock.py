import asyncio
import time
from datetime import UTC, datetime, timedelta, timezone

import pytest

from scout.core.clock import SystemClock, from_text, to_text
from tests.fakes import START, FakeClock


def test_times_are_kept_in_utc_and_sort_as_text():
    paris = datetime(2026, 12, 23, 10, 15, 42, 999_999, tzinfo=timezone(timedelta(hours=1)))
    assert to_text(paris) == "2026-12-23T09:15:42Z"
    assert from_text("2026-12-23T09:15:42Z") == datetime(2026, 12, 23, 9, 15, 42, tzinfo=UTC)
    assert to_text(paris) < to_text(paris + timedelta(seconds=1))


def test_a_time_without_a_zone_is_refused():
    with pytest.raises(ValueError):
        to_text(datetime(2026, 12, 23, 9, 15))  # noqa: DTZ001
    with pytest.raises(ValueError):
        from_text("2026-12-23T09:15:42")


def test_the_real_clock_is_aware_and_really_waits():
    clock = SystemClock()
    assert clock.now().tzinfo is UTC
    began = time.monotonic()
    asyncio.run(clock.sleep(0.1))
    assert time.monotonic() - began > 0.08


def test_the_fake_clock_wakes_everyone_in_order():
    async def scenario() -> list[tuple[str, datetime]]:
        clock, seen = FakeClock(), []

        async def every(name: str, seconds: int) -> None:
            while True:
                await clock.sleep(seconds)
                seen.append((name, clock.now()))

        tasks = [asyncio.create_task(every("a", 10)), asyncio.create_task(every("b", 25))]
        await clock.advance(timedelta(seconds=30))
        assert clock.now() == START + timedelta(seconds=30)
        for task in tasks:
            task.cancel()
        return seen

    assert asyncio.run(scenario()) == [
        (name, START + timedelta(seconds=seconds))
        for name, seconds in [("a", 10), ("a", 20), ("b", 25), ("a", 30)]
    ]


def test_the_fake_clock_can_oversleep():
    async def scenario() -> datetime:
        clock = FakeClock()
        sleeper = asyncio.create_task(clock.sleep(10))
        await clock.advance()
        clock.computer_sleeps(timedelta(hours=3))
        assert not sleeper.done()
        await clock.advance()
        assert sleeper.done()
        return clock.now()

    assert asyncio.run(scenario()) == START + timedelta(hours=3)
