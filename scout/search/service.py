"""Puts the loop together and runs it. The only place that knows every part."""

import asyncio
import signal
from collections.abc import Callable
from datetime import timedelta
from types import FrameType

from scout.brain.guard import Guard
from scout.brain.runtime import Claude
from scout.core.clock import SystemClock
from scout.core.paths import Home
from scout.core.settings import Settings
from scout.core.state import RunReport
from scout.search.lock import LoopLock
from scout.search.loop import Loop, Task
from scout.store import Store

# Ctrl-C, a service manager, a closed terminal, a closed Windows console.
STOP_SIGNALS = ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK")


def serve(home: Home, settings: Settings, started: Callable[[], None]) -> None:
    """Hold the lock, open the database, run the loop until it is asked to stop.

    ``started`` is called once nothing stands in the way any more. Ctrl-C and the
    system's stop signal are normal ends. ``ScoutError`` for what the user can fix,
    ``AlreadyRunningError`` included.
    """
    with LoopLock(home.lock):
        clock = SystemClock()
        guard = Guard(Claude(home.empty), settings.claude, clock)
        loop = Loop(Store.open(home.database), guard, tasks(settings), clock)
        _on_stop_signal(loop.request_stop)
        started()
        asyncio.run(loop.run())


def tasks(settings: Settings) -> tuple[Task, ...]:
    """What the loop does. Milestone 2 brings the sites, milestone 5 the mailbox."""
    return (
        Task(
            name="sites",
            label="Relevé des sites",
            every=timedelta(minutes=settings.search.interval_minutes),
            at_most=timedelta(hours=2),
            run=_nothing_yet,
        ),
    )


async def _nothing_yet() -> RunReport:
    return RunReport()


def _on_stop_signal(stop: Callable[[], None]) -> None:
    """The first signal asks for a clean end, a second one of the same kind forces it."""

    def handle(number: int, frame: FrameType | None) -> None:
        signal.signal(number, signal.SIG_DFL)
        stop()

    for name in STOP_SIGNALS:
        number = getattr(signal, name, None)
        # An ignored signal stays ignored: that is how ``nohup`` keeps a program alive.
        if number is not None and signal.getsignal(number) is not signal.SIG_IGN:
            signal.signal(number, handle)
