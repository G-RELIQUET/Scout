"""The autonomous loop: when to work, when to pause, when to stop.

It knows nothing of listings. What there is to do comes as ``Task`` objects,
each with its own pace: sites, mailbox, listings sent by the user.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from typing import Any, Protocol

from scout.brain.guard import Permission, Ruling
from scout.core import french
from scout.core.clock import Clock
from scout.core.errors import NotNowError, ScoutError
from scout.core.settings import Settings
from scout.core.state import (
    HEARTBEAT_LOST_AFTER,
    Control,
    ControlKind,
    LoopSnapshot,
    LoopStatus,
    PauseReason,
    RunOutcome,
    RunReport,
)
from scout.store import Store

log = logging.getLogger(__name__)

TICK = timedelta(seconds=10)
GAUGE_WHILE_WORKING = timedelta(minutes=5)
GAUGE_WHILE_WAITING = timedelta(minutes=15)
STOP_WITHIN = timedelta(seconds=20)
KEEP_JOURNAL = timedelta(days=30)
REST_AFTER_A_FAILURE = timedelta(minutes=15)
"""At least: a task that is due every minute must not fail every minute."""

# Beyond that, something hangs: it is cancelled, and the loop goes on.
_READING_AT_MOST = timedelta(minutes=2)
_ANSWER_AT_MOST = timedelta(minutes=5)
_WINDING_DOWN_AT_MOST = timedelta(minutes=3)

_GUARD = "the reading of the gauge"
_UNCHECKED = (
    "Scout n'arrive pas à vérifier votre limite Claude, et ne commence aucun passage en"
    " attendant. Il réessaie sans arrêt. Si cela dure, relancez-le."
)
NOT_DONE = "Scout n'a pas pu traiter cette demande."
"""How the answer begins when Scout fails: « Sources » knows it by these words."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Task:
    """Something done again and again. May be cancelled at any ``await``.

    Cancelled or cut, it must be able to pick up where it left off at the next
    pass: the loop does not repeat what the task has already saved.
    """

    name: str  # one of ``TaskName``
    label: str  # French, for the screen: « Visite des sites »
    every: timedelta  # from the start of a pass to the start of the next
    at_most: timedelta  # beyond that, the pass is cut
    run: Callable[[], Awaitable[RunReport]]
    needs_claude: bool = False  # waits for as long as Claude can't be used
    wanted: Callable[[], bool] | None = None  # is there anything to do? Cheap. None: always
    wind_down: Callable[[], None] | None = None
    """Asks a pass to end by itself, once what it has begun is saved. None: it is cancelled."""


class Checks(Protocol):
    """What the loop needs of ``scout.brain.guard.Guard``."""

    async def check(self) -> Ruling: ...


Handler = Callable[[Control], Awaitable[str]]
"""Does what a request asks and returns the French answer shown to the user."""


class _Job:
    """Work going on beside the loop: a pass, a reading of the gauge, an answer."""

    def __init__(
        self,
        action: Callable[[], Awaitable[Any]],
        at_most: timedelta,
        now: datetime,
        row: int = 0,
    ) -> None:
        self.work = asyncio.ensure_future(_call(action))
        self.started_at = now
        self.row = row  # of the run or of the request it belongs to
        self.cut: RunOutcome | None = None  # why the loop cancelled it, or had it end early
        self._at_most = at_most
        self._beats = 0
        self._ending_since: datetime | None = None
        self._cancelled_at: datetime | None = None

    def beat(self, now: datetime) -> None:
        """Counted in beats: the time the computer sleeps is not time spent working."""
        self._beats += 1
        if self._beats * TICK >= self._at_most:
            self.cancel(RunOutcome.TOO_LONG, now)

    def interrupt(self, wind_down: Callable[[], None] | None, now: datetime) -> None:
        """For a pause. A question that Claude is answering is paid for: better have its answer."""
        if wind_down is None or (
            self._ending_since is not None
            and _elapsed(self._ending_since, _WINDING_DOWN_AT_MOST, now)
        ):
            self.cancel(RunOutcome.INTERRUPTED, now)
        elif self._ending_since is None:
            self._ending_since, self.cut = now, self.cut or RunOutcome.INTERRUPTED
            wind_down()

    def cancel(self, why: RunOutcome, now: datetime) -> None:
        """May be repeated: code that swallows a cancellation gets another one."""
        self.cut = self.cut or why
        if _elapsed(self._cancelled_at, STOP_WITHIN, now):
            self._cancelled_at = now
            self.work.cancel()


async def _call(action: Callable[[], Awaitable[Any]]) -> Any:
    return await action()


def _elapsed(since: datetime | None, length: timedelta, now: datetime) -> bool:
    """Also true when it never began, or in the future: the computer had a wrong time."""
    return since is None or not since <= now < since + length


def _shown(error: BaseException, otherwise: str) -> str:
    """Only the message of an expected problem is written for the user."""
    return (str(error) if isinstance(error, ScoutError) else "") or otherwise


def _name(step: Callable[..., object]) -> str:
    return getattr(step, "__qualname__", repr(step))


class Loop:
    def __init__(
        self,
        store: Store,
        guard: Checks,
        tasks: Sequence[Task],
        clock: Clock,
        handlers: Mapping[ControlKind, Handler] | None = None,
        *,
        settings: Settings | None = None,
        say: Callable[[str], object] = log.info,
        still_ours: Callable[[], bool] = lambda: True,
    ) -> None:
        """``handlers`` answers the requests the loop doesn't know by itself.

        ``settings`` is only copied into the saved state, for whoever reads it.
        ``say`` gives a French sentence to the user when nothing else can: not one
        thing is saved any more. ``still_ours`` is False once the data folder has
        been moved or replaced.
        """
        self._store = store
        self._guard = guard
        self._tasks = tuple(tasks)
        self._clock = clock
        self._handlers = dict(handlers or {})
        self._settings = settings
        self._say = say
        self._still_ours = still_ours

        self._wake: asyncio.Future[None] | None = None
        self._stopping = False
        self._opened = False
        self._started_at = clock.now()
        self._tidied_at: datetime | None = None

        # Two reasons to pause, and neither lifts the other.
        self._user_pause = False
        self._ruling: Ruling | None = None  # the last one
        self._read_at: datetime | None = None
        self._read_again = False  # the user has just changed how far Scout may go

        # What goes on beside the loop.
        self._passes: dict[str, _Job] = {}
        self._answering: dict[ControlKind, _Job] = {}
        self._reading: _Job | None = None

        self._turns: dict[str, datetime] = {}  # last start of each task. Without one, it is due
        self._failed: set[str] = set()  # tasks whose last pass failed
        self._obeyed: set[int] = set()  # requests whose answer isn't saved yet
        self._unsaved: list[tuple[Any, ...]] = []  # writes, repeated until they succeed
        self._failing: dict[str, BaseException] = {}  # what fails at the moment, and how
        self._silent_beats = 0  # in a row, without a saved state
        self._told = False  # that nothing is saved any more

    async def run(self) -> None:
        """Work until ``request_stop``. The caller holds the ``FolderLock``.

        Every ``TICK``: save a ``LoopSnapshot``, answer the waiting requests,
        start what is due, collect what is finished.

        Passes
        - Each task runs on its own: a long one never delays another, and the
          same one never runs twice at once.
        - A task is due when it has no ``DONE`` pass younger than ``every``, a
          restart included. After the computer slept, one pass catches up, not
          one per missed turn.
        - Every pass is a row of ``store.runs``, with its outcome. A task that
          raises is ``FAILED``: the loop goes on and tries again at its next turn,
          ``REST_AFTER_A_FAILURE`` later at least.
          The report shows the message of a ``ScoutError``, and a plain French
          sentence for any other error, whose detail goes to the log.
        - One that has a ``wanted`` is due when it says so. Its passes come and go
          with the work: neither ``next_pass_at`` nor ``RUN_NOW`` speaks of them.

        Guard
        - Read before every pass, every ``GAUGE_WHILE_WORKING`` while a task runs,
          every ``GAUGE_WHILE_WAITING`` otherwise, and at ``resume_at``.
        - ``STOP`` interrupts the running tasks and starts nothing until a new
          reading says otherwise. ``NO_CLAUDE`` stops nothing: the problem is
          shown, and the gauge read again every ``GAUGE_WHILE_WORKING``. Only a task
          that ``needs_claude`` waits. Nor does it lift a ``STOP`` before
          ``resume_at``: unreadable isn't below the limit.
        - A task whose question is turned down (``NotNowError``) is interrupted, not
          failed: the limit was reached meanwhile, or the gauge can't be read for a
          moment. It is due again, so the gauge is read at the next tick.

        Requests
        - ``PAUSE`` interrupts the running tasks and lasts until ``RESUME``, even
          across a restart: ``pause_reason`` stays ``USER`` in the saved snapshot.
          Interrupted: cancelled, or asked to ``wind_down`` when the task can.
          Its end makes every task due: a search may have changed meanwhile.
        - ``RUN_NOW`` makes every task due. During a user pause it only answers
          that Scout is paused.
        - Neither lifts a ``STOP``: the answer gives the time of the resume,
          and the pass asked for happens then.
        - ``LIMITS_CHANGED`` has the gauge read again at the next tick. What it says then,
          against the new limits, lifts a ``STOP`` or begins one.
        - A kind without a handler is answered too, so that it never waits forever.

        Housekeeping: rows a crash left open are closed at start; answered requests,
        passes, what was asked of the sites, what the user has sent and the alerts read are
        deleted after ``KEEP_JOURNAL``. Their listings stay.

        A database that stays locked, or a failed reading, is logged and tried
        again at the next tick; when it lasts, the user is told. Only
        ``request_stop`` ends the loop, or a folder that is no longer the one it
        started with: nothing more is written then, not even the goodbye.
        """
        self._wake = asyncio.get_running_loop().create_future()
        tick: asyncio.Future[None] | None = None
        try:
            while not self._stopping and self._still_ours():
                ticking = tick is None or tick.done()
                self._attempt(self._beat, self._clock.now(), ticking)
                if ticking:
                    self._attempt(self._speak_up)
                    tick = asyncio.ensure_future(self._clock.sleep(TICK.total_seconds()))
                await self._first_of(tick, self._wake)
        finally:
            if tick is not None:
                tick.cancel()
            await self._wind_up()

    def request_stop(self) -> None:
        """Ask for a clean end, from any thread or signal handler. Safe to repeat.

        Running tasks are cancelled and get ``STOP_WITHIN`` to finish. The last
        snapshot says ``STOPPED``.
        """
        self._stopping = True
        wake = self._wake
        if wake is not None:
            with suppress(RuntimeError):  # the event loop is already closed
                wake.get_loop().call_soon_threadsafe(lambda: wake.done() or wake.set_result(None))

    async def _first_of(self, *signals: asyncio.Future[None]) -> None:
        """Wait for one of the signals, or for the end of something beside the loop."""
        await asyncio.wait(
            {*signals, *(job.work for job in self._jobs())}, return_when=asyncio.FIRST_COMPLETED
        )

    async def _wind_up(self) -> None:
        """Cancel everything, leave it ``STOP_WITHIN`` to end, then say goodbye."""
        now = self._clock.now()
        self._collect(now)
        for job in self._jobs():
            job.cancel(RunOutcome.INTERRUPTED, now)
        limit = asyncio.ensure_future(self._clock.sleep(STOP_WITHIN.total_seconds()))
        while self._jobs() and not limit.done():
            await self._first_of(limit)
            self._collect(self._clock.now())
        limit.cancel()

        now = self._clock.now()
        for name, job in self._passes.items():
            log.warning("pass %r ignores its cancellation: left behind", name)
            self._unsaved.append((self._store.runs.finish, job.row, job.cut, RunReport(), now))
        self._passes.clear()
        if self._still_ours() and (self._opened or self._attempt(self._open, now)):
            self._save(
                replace(
                    self._snapshot(now),
                    status=LoopStatus.STOPPED,
                    pause_reason=PauseReason.USER if self._user_pause else None,
                    resume_at=None,
                    stops_at=None,
                    next_pass_at=None,
                )
            )

    # One beat.

    def _beat(self, now: datetime, ticking: bool) -> None:
        """Look at everything once, without waiting for anything.

        Comes at every ``TICK``, and in between as soon as something has ended.
        """
        if not self._opened and not self._attempt(self._open, now):
            return
        just_read = self._collect(now)
        self._attempt(self._obey_requests, now)
        self._hold_back(now, ticking)
        if just_read:
            self._attempt(self._start_due, now)
        # Only on a tick: otherwise, a pass that can't start would be tried without a rest.
        if ticking and self._must_read(now):
            self._read_again = False
            self._reading = _Job(self._guard.check, _READING_AT_MOST, now)
        self._save(self._snapshot(now))
        if _elapsed(self._tidied_at, timedelta(days=1), now):
            self._attempt(self._tidy, now)

    def _attempt(self, step: Callable[..., object], *arguments: Any) -> bool:
        """A step that fails is logged, and doesn't prevent the others."""
        name = _name(step)
        try:
            step(*arguments)
        except Exception as error:
            if self._is_news(name, error):
                log.exception("%s failed, tried again every %s", name, TICK)
            return False
        self._works(name)
        return True

    def _is_news(self, name: str, error: BaseException) -> bool:
        """The same failure at every beat, for hours, would push all the rest out of the log."""
        known = repr(self._failing.get(name)) == repr(error)
        self._failing[name] = error
        return not known

    def _works(self, name: str) -> None:
        if self._failing.pop(name, None) is not None:
            log.info("%s works again", name)

    def _speak_up(self) -> None:
        """Every screen shows what is saved: only the terminal can say that nothing is."""
        steps = (self._beat, self._open, self._store.loop.save)
        failures = [self._failing[name] for name in map(_name, steps) if name in self._failing]
        if not failures:
            if self._told:
                self._say("Scout enregistre de nouveau ses données.")
            self._silent_beats, self._told = 0, False
            return
        self._silent_beats += 1
        if self._silent_beats * TICK >= HEARTBEAT_LOST_AFTER and not self._told:
            cause = _shown(failures[0], "Le détail est dans son journal.")
            self._say(f"Scout tourne, mais n'arrive plus à enregistrer ses données. {cause}")
            self._told = True

    def _open(self, now: datetime) -> None:
        """Pick up where the last run ended, before anything is written over it.

        Only what is needed is read: the rest, written by another version of Scout,
        could prevent the start for ever.
        """
        user_pause = self._store.loop.user_paused()
        self._store.runs.close_interrupted(now)
        for task in self._tasks:
            started_at = self._store.runs.last_done_at(task.name)
            if started_at is not None:
                self._turns[task.name] = started_at
        self._user_pause = user_pause
        self._opened = True

    def _tidy(self, now: datetime) -> None:
        self._store.controls.forget_before(now - KEEP_JOURNAL)
        self._store.runs.forget_before(now - KEEP_JOURNAL)
        self._store.requests.forget_before(now - KEEP_JOURNAL)
        self._store.captures.forget_before(now - KEEP_JOURNAL)
        self._store.mailbox.forget_before(now - KEEP_JOURNAL)
        self._tidied_at = now

    # What has ended.

    def _jobs(self) -> list[_Job]:
        reading = [self._reading] if self._reading is not None else []
        return [*self._passes.values(), *self._answering.values(), *reading]

    def _collect(self, now: datetime) -> bool:
        """Take note of what has ended. True when the gauge has just been read."""
        for task in self._tasks:
            job = self._passes.get(task.name)
            if job is not None and job.work.done():
                del self._passes[task.name]
                self._note_pass(task, job, now)
        for kind, job in list(self._answering.items()):
            if job.work.done():
                del self._answering[kind]
                self._note_answer(job, now)
        job = self._reading
        if job is None or not job.work.done():
            return False
        self._reading = None
        return self._note_reading(job, now)

    def _note_pass(self, task: Task, job: _Job, now: datetime) -> None:
        report, outcome = RunReport(), RunOutcome.DONE
        try:
            report = job.work.result()
        except NotNowError:  # its guard knew before the loop, which reads the gauge next
            outcome = RunOutcome.INTERRUPTED
        except (Exception, asyncio.CancelledError) as error:
            outcome = RunOutcome.FAILED
            if job.cut is None or not isinstance(error, asyncio.CancelledError):
                log.error("pass %r failed", task.name, exc_info=error)
                sentence = (
                    f"{task.label} : un problème inattendu a interrompu ce passage."
                    " Scout réessaiera au prochain."
                )
                report = RunReport(errors=(_shown(error, sentence),))
        outcome = job.cut or outcome
        if outcome is RunOutcome.INTERRUPTED:  # picked up as soon as Scout may work again
            self._turns.pop(task.name, None)
        if outcome in (RunOutcome.FAILED, RunOutcome.TOO_LONG):
            self._failed.add(task.name)
        else:
            self._failed.discard(task.name)
        self._unsaved.append((self._store.runs.finish, job.row, outcome, report, now))

    def _note_answer(self, job: _Job, now: datetime) -> None:
        try:
            answer = job.work.result()
        except (Exception, asyncio.CancelledError) as error:
            if job.cut is RunOutcome.INTERRUPTED:  # the request waits for the next start
                return
            log.error("request %d failed", job.row, exc_info=error)
            answer = f"{NOT_DONE} {_shown(error, 'Réessayez dans quelques minutes.')}"
        self._unsaved.append((self._store.controls.answer, job.row, answer, now))

    def _note_reading(self, job: _Job, now: datetime) -> bool:
        try:
            ruling = job.work.result()
        except (Exception, asyncio.CancelledError) as error:
            if job.cut is not RunOutcome.INTERRUPTED and self._is_news(_GUARD, error):
                log.error("%s failed, tried again every %s", _GUARD, TICK, exc_info=error)
            return False
        self._works(_GUARD)
        last = self._ruling
        if last is None or (ruling.permission, ruling.problem) != (last.permission, last.problem):
            log.info("the guard says %s. %s", ruling.permission, ruling.problem or "No problem.")
        limit_goes_on = self._limited and (last.resume_at is None or now < last.resume_at)
        if limit_goes_on and ruling.permission is Permission.NO_CLAUDE:
            ruling = replace(last, problem=ruling.problem)
        self._ruling, self._read_at = ruling, job.started_at
        return True

    # What may run.

    @property
    def _limited(self) -> bool:
        return self._ruling is not None and self._ruling.permission is Permission.STOP

    @property
    def _paused(self) -> bool:
        return self._user_pause or self._limited

    def _hold_back(self, now: datetime, ticking: bool) -> None:
        """Cancel what takes too long and, during a pause, have every pass end."""
        if ticking:
            for job in self._jobs():
                job.beat(now)
        if self._paused:
            for task in self._tasks:
                if job := self._passes.get(task.name):
                    job.interrupt(task.wind_down, now)

    def _due(self, now: datetime) -> list[Task]:
        return [
            task
            for task in self._tasks
            if task.name not in self._passes
            and _elapsed(self._turns.get(task.name), self._pace(task), now)
            and not (task.needs_claude and self._without_claude)
            and self._is_wanted(task)
        ]

    def _pace(self, task: Task) -> timedelta:
        failed = task.name in self._failed
        return max(task.every, REST_AFTER_A_FAILURE) if failed else task.every

    @property
    def _without_claude(self) -> bool:
        return self._ruling is not None and self._ruling.permission is Permission.NO_CLAUDE

    def _is_wanted(self, task: Task) -> bool:
        """False when nobody can tell: the question is asked again at the next beat."""
        if task.wanted is None:
            return True
        name = _name(task.wanted)
        try:
            wanted = task.wanted()
        except Exception as error:
            if self._is_news(name, error):
                log.exception("%s failed, tried again every %s", name, TICK)
            return False
        self._works(name)
        return wanted

    def _start_due(self, now: datetime) -> None:
        if self._paused:
            return
        for task in self._due(now):
            row = self._store.runs.start(task.name, now)
            self._turns[task.name] = now
            self._passes[task.name] = _Job(task.run, task.at_most, now, row)

    def _must_read(self, now: datetime) -> bool:
        """Before every pass, at the end of a limit, and at a steady pace anyway."""
        if self._reading is not None:
            return False
        if self._read_again or _GUARD in self._failing:
            return True
        if self._limited:
            resume_at = self._ruling.resume_at
            if resume_at is not None and self._read_at < resume_at <= now:
                return True
        elif not self._user_pause and self._due(now):
            return True
        to_fix = self._ruling is not None and self._ruling.problem is not None
        pace = GAUGE_WHILE_WORKING if self._passes or to_fix else GAUGE_WHILE_WAITING
        return _elapsed(self._read_at, pace, now)

    # Requests.

    def _obey_requests(self, now: datetime) -> None:
        waiting = self._store.controls.waiting()
        self._obeyed.intersection_update(control.id for control in waiting)
        gauge_awaited = self._ruling is None and _GUARD not in self._failing
        for control in waiting:
            if gauge_awaited and control.kind in (ControlKind.RESUME, ControlKind.RUN_NOW):
                return  # the answer depends on the first reading. The next ones keep their order
            if control.id not in self._obeyed and control.kind not in self._answering:
                self._attempt(self._obey, control, now)

    def _obey(self, control: Control, now: datetime) -> None:
        answer = None
        match control.kind:
            case ControlKind.PAUSE:
                self._user_pause = True
                answer = "Scout est en pause. Il reprendra quand vous le lui demanderez."
            case ControlKind.RESUME:
                answer = "Scout est en marche."
                if self._user_pause:
                    self._turns.clear()
                    answer += " Il vérifie votre limite Claude, puis commence un passage."
                self._user_pause = False
                if self._limited:
                    answer = f"Votre pause est levée, mais Scout attend encore. {self._limit(now)}."
                elif _GUARD in self._failing:
                    answer = f"Votre pause est levée. {_UNCHECKED}"
            case ControlKind.RUN_NOW:
                answer = self._run_now(now)
            case ControlKind.LIMITS_CHANGED:
                self._read_again = True
                answer = "C'est noté. Scout relit votre consommation."
            case kind if kind in self._handlers:
                action = partial(self._handlers[kind], control)
                self._answering[kind] = _Job(action, _ANSWER_AT_MOST, now, control.id)
            case _:
                answer = (
                    "Cette version de Scout ne sait pas répondre à cette demande."
                    " Mettez Scout à jour, puis relancez-le."
                )
        self._obeyed.add(control.id)
        if answer is not None:
            self._unsaved.append((self._store.controls.answer, control.id, answer, now))

    def _run_now(self, now: datetime) -> str:
        if self._user_pause:
            return (
                "Scout est en pause, à votre demande."
                " Pour qu'il fasse un passage, demandez-lui d'abord de reprendre."
            )
        self._turns.clear()
        if self._limited:
            return f"Scout est en pause. {self._limit(now)} et fera alors le passage demandé."
        if _GUARD in self._failing:
            return f"C'est noté. {_UNCHECKED}"
        if all(task.wanted for task in self._due(now)):
            return "Un passage est déjà en cours. Scout en fera un autre juste après."
        return "C'est noté. Scout vérifie votre limite Claude, puis commence un passage."

    def _limit(self, now: datetime) -> str:
        """Why Scout waits, and until when. The caller ends the sentence."""
        weekly = self._ruling.pause_reason is PauseReason.WEEKLY_LIMIT
        resume_at = self._resume_at(now)
        return f"{french.limit_reached(weekly, self._ruling.stops_at)}. Il reprendra " + (
            french.when(resume_at, now) if resume_at else "dès qu'elle sera remise à zéro"
        )

    # What everyone else sees.

    def _resume_at(self, now: datetime) -> datetime | None:
        """End of the limit. None when unknown, or announced for a time already past."""
        resume_at = self._ruling.resume_at if self._limited else None
        return resume_at if resume_at is not None and resume_at > now else None

    def _next_pass_at(self, now: datetime) -> datetime | None:
        """None when nobody knows: nothing to do, or something in the way without a known end."""
        resume_at = self._resume_at(now)
        endless = self._user_pause or _GUARD in self._failing or (self._limited and not resume_at)
        steady = [task for task in self._tasks if task.wanted is None]
        if endless or not steady:
            return None
        turns = [(self._turns.get(task.name), self._pace(task)) for task in steady]
        first = min(now if _elapsed(turn, every, now) else turn + every for turn, every in turns)
        return max(first, resume_at or now)

    def _snapshot(self, now: datetime) -> LoopSnapshot:
        ruling = self._ruling
        reason = PauseReason.USER if self._user_pause else None
        if self._limited and not self._user_pause:
            reason = ruling.pause_reason
        problem = ruling.problem if ruling is not None else None
        if _GUARD in self._failing:
            problem = _UNCHECKED
        return LoopSnapshot(
            status=LoopStatus.PAUSED if self._paused else LoopStatus.RUNNING,
            started_at=self._started_at,
            heartbeat_at=now,
            pause_reason=reason,
            resume_at=None if self._user_pause else self._resume_at(now),
            stops_at=ruling.stops_at if self._limited and not self._user_pause else None,
            working_on=tuple(self._passes),
            next_pass_at=self._next_pass_at(now),
            gauge=ruling.gauge if ruling is not None else None,
            brain_problem=problem,
            settings=self._settings,
        )

    def _save(self, snapshot: LoopSnapshot) -> None:
        """The state first: a pause is confirmed once it would survive a crash."""
        if self._attempt(self._store.loop.save, snapshot):
            self._unsaved = [write for write in self._unsaved if not self._attempt(*write)]
