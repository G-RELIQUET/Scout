"""Puts the loop together and runs it. The only place that knows every part."""

import asyncio
import logging
import signal
from collections.abc import Callable, Coroutine
from datetime import timedelta
from types import FrameType
from typing import Any

from scout.brain.guard import Guard
from scout.brain.runtime import Claude
from scout.core.clock import SystemClock
from scout.core.errors import StoreError
from scout.core.paths import Home
from scout.core.settings import Settings
from scout.core.state import RunReport
from scout.search.lock import LoopLock
from scout.search.loop import Loop, Task
from scout.store import Store

log = logging.getLogger(__name__)

# Ctrl-C, a service manager, a closed terminal, a closed Windows console. Windows
# may not wait for the goodbye: the lock, freed with the process, still tells the truth.
STOP_SIGNALS = ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK")


def serve(home: Home, settings: Settings, say: Callable[[str], object]) -> None:
    """Hold the lock, open the database, run the loop until it is asked to stop.

    ``say`` gives the user a French sentence: that Scout has started, once nothing
    stands in the way any more, then what no saved state can show. Ctrl-C and the
    system's stop signal are normal ends. ``ScoutError`` for what the user can fix,
    ``AlreadyRunningError`` included.
    """
    lock = LoopLock(home.lock)
    with lock:
        clock = SystemClock()
        loop = Loop(
            Store.open(home.database),
            Guard(Claude(home.empty), settings.claude, clock),
            tasks(settings),
            clock,
            settings=settings,
            say=say,
            still_ours=lock.is_in_place,
        )
        _on_stop_signal(loop.request_stop)
        say("Scout est en marche tant que cette fenêtre reste ouverte. Pour l'arrêter : Ctrl-C.")
        _run(loop.run())
        if not lock.is_in_place():
            raise StoreError(
                f"Le dossier de Scout « {home.data} » a été déplacé, remplacé ou supprimé."
                " Scout s'est arrêté pour ne rien abîmer. Remettez ce dossier à sa place, puis"
                " relancez Scout. Sans lui, Scout repartira de zéro."
            )


def tasks(settings: Settings) -> tuple[Task, ...]:
    """What the loop does. Milestone 2 brings the sites, milestone 5 the mailbox.

    Until then, one pass that does nothing, and whose name says so on the screen.
    """
    return (
        Task(
            name="à vide",
            label="Passage à vide",
            every=timedelta(minutes=settings.search.interval_minutes),
            at_most=timedelta(hours=2),
            run=_nothing_yet,
        ),
    )


async def _nothing_yet() -> RunReport:
    return RunReport()


def _run(work: Coroutine[Any, Any, None]) -> None:
    """``asyncio.run``, except that a task deaf to its cancellation is left behind.

    ``Loop.run`` has already waited for it, and ``asyncio.run`` would wait forever.
    """
    events = asyncio.new_event_loop()
    events.set_exception_handler(_log_apart)
    try:
        events.run_until_complete(work)
    finally:
        events.close()


def _log_apart(events: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
    """What went wrong where nobody waits: the default is to complain on the user's screen."""
    log.warning("asyncio: %s", context["message"], exc_info=context.get("exception"))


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
