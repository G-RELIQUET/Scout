"""The autonomous loop: when to work, when to pause, when to stop.

It knows nothing of listings. What there is to do comes as ``Task`` objects,
each with its own pace: sites, mailbox, listings sent by the user.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from scout.brain.guard import Ruling
from scout.core.clock import Clock
from scout.core.state import Control, ControlKind, RunReport
from scout.store import Store

TICK = timedelta(seconds=10)
GAUGE_WHILE_WORKING = timedelta(minutes=5)
GAUGE_WHILE_WAITING = timedelta(minutes=15)
STOP_WITHIN = timedelta(seconds=20)
KEEP_JOURNAL = timedelta(days=30)


@dataclass(frozen=True, slots=True, kw_only=True)
class Task:
    """Something done again and again. May be cancelled at any ``await``.

    Cancelled or cut, it must be able to pick up where it left off at the next
    pass: the loop does not repeat what the task has already saved.
    """

    name: str  # "sites"
    label: str  # French, for the screen: « Relevé des sites »
    every: timedelta  # from the start of a pass to the start of the next
    at_most: timedelta  # beyond that, the pass is cut
    run: Callable[[], Awaitable[RunReport]]


class Checks(Protocol):
    """What the loop needs of ``scout.brain.guard.Guard``."""

    async def check(self) -> Ruling: ...


Handler = Callable[[Control], Awaitable[str]]
"""Does what a request asks and returns the French answer shown to the user."""


class Loop:
    def __init__(
        self,
        store: Store,
        guard: Checks,
        tasks: Sequence[Task],
        clock: Clock,
        handlers: Mapping[ControlKind, Handler] | None = None,
    ) -> None:
        """``handlers`` answers the requests the loop doesn't know by itself."""
        self._store = store
        self._guard = guard
        self._tasks = tuple(tasks)
        self._clock = clock
        self._handlers = dict(handlers or {})

    async def run(self) -> None:
        """Work until ``request_stop``. The caller holds the ``LoopLock``.

        Every ``TICK``: save a ``LoopSnapshot``, answer the waiting requests,
        start what is due, collect what is finished.

        Passes
        - Each task runs on its own: a long one never delays another, and the
          same one never runs twice at once.
        - A task is due when it has no ``DONE`` pass younger than ``every``, a
          restart included. After the computer slept, one pass catches up, not
          one per missed turn.
        - Every pass is a row of ``store.runs``, with its outcome. A task that
          raises is ``FAILED``: the loop goes on and tries again at its next turn.
          The report shows the message of a ``ScoutError``, and a plain French
          sentence for any other error, whose detail goes to the log.

        Guard
        - Read before every pass, every ``GAUGE_WHILE_WORKING`` while a task runs,
          every ``GAUGE_WHILE_WAITING`` otherwise, and at ``resume_at``.
        - ``STOP`` cancels the running tasks and starts nothing until a new
          reading says otherwise. ``NO_CLAUDE`` stops nothing: the problem is shown.

        Requests
        - ``PAUSE`` cancels the running tasks and lasts until ``RESUME``, even
          across a restart: ``pause_reason`` stays ``USER`` in the saved snapshot.
        - ``RUN_NOW`` makes every task due. During a user pause it only answers
          that Scout is paused.
        - None of them lifts a ``STOP``: the answer gives the time of the resume,
          and the pass asked for happens then.
        - A kind without a handler is answered too, so that it never waits forever.

        Housekeeping: rows a crash left open are closed at start; answered
        requests and passes older than ``KEEP_JOURNAL`` are deleted once a day.

        A database that stays locked, or a failed reading, is logged and tried
        again at the next tick. Only ``request_stop`` ends the loop.
        """
        raise NotImplementedError

    def request_stop(self) -> None:
        """Ask for a clean end, from any thread or signal handler. Safe to repeat.

        Running tasks are cancelled and get ``STOP_WITHIN`` to finish. The last
        snapshot says ``STOPPED``.
        """
        raise NotImplementedError
