"""The loop, over days that last a moment."""

import asyncio
import functools
import inspect
import logging
import signal
import threading
import time
from contextlib import asynccontextmanager, suppress
from copy import copy
from dataclasses import replace
from datetime import timedelta
from itertools import pairwise

import pytest

from scout.brain.guard import Permission, Ruling
from scout.core import french
from scout.core.clock import SystemClock
from scout.core.errors import (
    BrainReplyError,
    BudgetReachedError,
    NotNowError,
    ScoutError,
    StoreError,
)
from scout.core.settings import ClaudeSettings, Settings
from scout.core.state import (
    HEARTBEAT_LOST_AFTER,
    Control,
    ControlKind,
    Gauge,
    LoopStatus,
    PauseReason,
    Run,
    RunOutcome,
    RunReport,
    Window,
)
from scout.search.loop import (
    GAUGE_WHILE_WAITING,
    GAUGE_WHILE_WORKING,
    KEEP_JOURNAL,
    NOT_DONE,
    REST_AFTER_A_FAILURE,
    STOP_WITHIN,
    TICK,
    Loop,
    Task,
)
from scout.store.controls import Controls
from scout.store.loop_state import LoopState
from scout.store.runs import Runs
from tests.fakes import START, FakeClock

SECOND, MINUTE, HOUR = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1)
GO = Ruling(permission=Permission.GO, gauge=Gauge(Window(12), Window(5), START))
NO_GAUGE = Ruling(permission=Permission.NO_CLAUDE, problem="Vérifiez votre connexion Internet.")


class FakeStore:
    """The part of the store the loop uses, in memory. While ``failure`` is set, all of it fails."""

    def __init__(self):
        self.failure = None
        self.controls = FakeControls(self)
        self.loop = FakeLoopState(self)
        self.runs = FakeRuns(self)
        self.requests, self.captures, self.mailbox = (Shelf(self) for _ in range(3))

    def reach(self):
        if self.failure is not None:
            raise copy(self.failure)


class FakeControls:
    def __init__(self, store):
        self._store = store
        self.all = {}

    def ask(self, kind, now, payload=None):
        control = Control(len(self.all) + 1, kind, payload or {}, now)
        self.all[control.id] = control
        return control.id

    def waiting(self):
        self._store.reach()
        return [control for control in self.all.values() if control.answered_at is None]

    def answer(self, control_id, answer, now):
        self._store.reach()
        assert isinstance(answer, str)
        if self.all[control_id].answered_at is None:
            self.all[control_id] = replace(self.all[control_id], answered_at=now, answer=answer)

    def get(self, control_id):
        return self.all.get(control_id)

    def last_answered(self, kind):
        self._store.reach()
        done = [c.answered_at for c in self.all.values() if c.kind is kind and c.answered_at]
        return max(done, default=None)

    def forget_before(self, moment):
        self._store.reach()
        old = [c.id for c in self.all.values() if c.answered_at and c.answered_at < moment]
        for control_id in old:
            del self.all[control_id]
        return len(old)


class FakeLoopState:
    def __init__(self, store):
        self._store = store
        self.saved = []

    def save(self, snapshot):
        self._store.reach()
        self.saved.append(snapshot)

    def read(self):
        self._store.reach()
        return self.saved[-1] if self.saved else None

    def user_paused(self):
        self._store.reach()
        return bool(self.saved) and self.saved[-1].pause_reason is PauseReason.USER


class FakeRuns:
    def __init__(self, store):
        self._store = store
        self.rows = {}

    def start(self, task, now):
        self._store.reach()
        run = Run(len(self.rows) + 1, task, now)
        self.rows[run.id] = run
        return run.id

    def finish(self, run_id, outcome, report, now):
        self._store.reach()
        assert self.rows[run_id].outcome is None, "a pass is noted once"
        self.rows[run_id] = replace(
            self.rows[run_id], finished_at=now, outcome=outcome, report=report
        )

    def close_interrupted(self, now):
        self._store.reach()
        left_open = [run.id for run in self.rows.values() if run.finished_at is None]
        for run_id in left_open:
            self.finish(run_id, RunOutcome.INTERRUPTED, RunReport(), now)
        return len(left_open)

    def latest(self, limit=20, task=None):
        rows = [run for run in self.rows.values() if task in (None, run.task)]
        return rows[::-1][:limit]

    def last_done_at(self, task):
        self._store.reach()
        done = [r for r in self.rows.values() if r.task == task and r.outcome is RunOutcome.DONE]
        return done[-1].started_at if done else None

    def forget_before(self, moment):
        self._store.reach()
        old = [r.id for r in self.rows.values() if r.finished_at and r.started_at < moment]
        for run_id in old:
            del self.rows[run_id]
        return len(old)


class Shelf:
    """What was asked of the sites, sent by the user, or read in the mailbox. The loop does
    nothing of it itself: it only tidies it."""

    def __init__(self, store):
        self._store = store

    def forget_before(self, moment):
        self._store.reach()
        return 0


class Reluctant:
    """Makes one function of the store fail, for as long as the test wants."""

    def __init__(self, monkeypatch, shelf, name):
        self.fails = True
        self._function = getattr(shelf, name)
        monkeypatch.setattr(shelf, name, self)

    def __call__(self, *arguments):
        if self.fails:
            raise StoreError("La base est occupée.")
        return self._function(*arguments)


class FakeGuard:
    """Says what the test has set. A limit lifts when its time has come."""

    def __init__(self, clock):
        self._clock = clock
        self.ruling = GO
        self.takes = timedelta()
        self.failure = None
        self.reads = []

    def limit(self, resume_at, reason=PauseReason.FIVE_HOUR_LIMIT):
        gauge = Gauge(Window(80, resume_at), Window(41), self._clock.now())
        self.ruling = Ruling(
            permission=Permission.STOP,
            gauge=gauge,
            pause_reason=reason,
            resume_at=resume_at,
            stops_at=80,
        )

    async def check(self):
        self.reads.append(self._clock.now())
        if self.takes:
            await self._clock.sleep(self.takes.total_seconds())
        if self.failure is not None:
            raise copy(self.failure)
        if self.ruling.resume_at is not None and self.ruling.resume_at <= self._clock.now():
            self.ruling = GO
        return self.ruling


class Work:
    """A task that remembers its passes."""

    def __init__(self, clock, name, every, lasts, at_most):
        self._clock = clock
        self._busy = False
        self.lasts = lasts
        self.failure = None
        self.starts = []
        self.task = Task(
            name=name, label=f"Tâche {name}", every=every, at_most=at_most, run=self._run
        )

    async def _run(self):
        assert not self._busy, "the same task never runs twice at once"
        self._busy = True
        self.starts.append(self._clock.now())
        try:
            if self.lasts:
                await self._clock.sleep(self.lasts.total_seconds())
            if self.failure is not None:
                raise copy(self.failure)
            return RunReport(found=1)
        finally:
            self._busy = False


class Readings(Work):
    """Questions to Claude: only when there are some, and one at a time."""

    def __init__(self, clock, waiting, lasts):
        super().__init__(clock, "reading", every=MINUTE, lasts=lasts, at_most=HOUR)
        self.waiting = waiting  # questions yet to ask
        self.task = replace(
            self.task,
            run=self._ask_them_all,
            needs_claude=True,
            wanted=lambda: self.waiting > 0,
            wind_down=self._wind_down,
        )

    def _wind_down(self):
        self._ending = True

    async def _ask_them_all(self):
        self._ending, answered = False, 0
        while self.waiting and not self._ending:
            await self._run()
            self.waiting, answered = self.waiting - 1, answered + 1
        return RunReport(read=answered)


class World:
    """One data folder and its clock. Each ``running`` is a new process on the same data."""

    def __init__(self):
        self.clock = FakeClock()
        self.store = FakeStore()
        self.guard = FakeGuard(self.clock)

    def work(self, name="sites", *, every=2 * HOUR, lasts=20 * MINUTE, at_most=HOUR):
        return Work(self.clock, name, every, lasts, at_most)

    def readings(self, waiting, *, lasts=30 * SECOND):
        return Readings(self.clock, waiting, lasts)

    @asynccontextmanager
    async def running(self, *works, **options):
        tasks = [work.task if isinstance(work, Work) else work for work in works]
        loop = Loop(self.store, self.guard, tasks, self.clock, **options)
        self.process = asyncio.create_task(loop.run())
        await self.clock.advance()
        try:
            yield loop
        finally:
            loop.request_stop()
            await self.clock.advance()
            await self.process

    def ask(self, kind, payload=None):
        return self.store.controls.ask(kind, self.clock.now(), payload)

    async def answer(self, kind, payload=None):
        """Ask, let the loop see it at its next beat, and return what it answered."""
        control_id = self.ask(kind, payload)
        await self.clock.advance(TICK)
        return self.store.controls.get(control_id).answer

    @property
    def now(self):
        return self.clock.now()

    @property
    def state(self):
        return self.store.loop.saved[-1]

    @property
    def outcomes(self):
        return [run.outcome for run in self.store.runs.rows.values()]


@pytest.fixture
def world():
    return World()


def simulated(test):
    @functools.wraps(test)
    def run(*args, **fixtures):
        asyncio.run(test(*args, **fixtures))

    return run


@pytest.fixture(autouse=True)
def words(monkeypatch):
    monkeypatch.setattr(french, "when", lambda moment, now: f"à {moment:%H:%M}")


@pytest.fixture(autouse=True)
def errors(caplog):
    """The errors logged so far. A test that expects some takes them out."""
    caplog.set_level(logging.INFO, logger="scout")

    def take():
        found = [r for r in caplog.get_records("call") if r.levelno >= logging.ERROR]
        caplog.clear()
        return found

    yield take
    assert [record.getMessage() for record in take()] == []


@pytest.mark.parametrize(
    ("fake", "real"), [(FakeControls, Controls), (FakeLoopState, LoopState), (FakeRuns, Runs)]
)
def test_the_fake_store_is_faithful(fake, real):
    for name, method in inspect.getmembers(real, inspect.isfunction):
        if not name.startswith("_"):
            expected = list(inspect.signature(method).parameters)
            assert list(inspect.signature(getattr(fake, name)).parameters) == expected


# Passes


@simulated
async def test_a_day_holds_the_exact_number_of_passes(world, caplog):
    sites = world.work("sites", every=2 * HOUR, lasts=20 * MINUTE)
    mailbox = world.work("mailbox", every=10 * MINUTE, lasts=30 * SECOND)
    async with world.running(sites, mailbox):
        await world.clock.advance(24 * HOUR - TICK)

        assert sites.starts == [START + turn * 2 * HOUR for turn in range(12)]
        assert mailbox.starts == [START + turn * 10 * MINUTE for turn in range(144)]
        assert world.outcomes == [RunOutcome.DONE] * (12 + 144)
        assert {run.report for run in world.store.runs.rows.values()} == {RunReport(found=1)}
        assert set(sites.starts + mailbox.starts) <= set(world.guard.reads)
        beats = [snapshot.heartbeat_at for snapshot in world.store.loop.saved]
        assert max(later - sooner for sooner, later in pairwise(beats)) == TICK
        assert caplog.messages == ["the guard says go. No problem."]


@simulated
async def test_a_day_with_nothing_to_do(world):
    async with world.running():
        await world.clock.advance(24 * HOUR - TICK)
        assert world.guard.reads == [START + turn * GAUGE_WHILE_WAITING for turn in range(96)]
        assert world.state.is_alive(world.now)
        assert world.state.status is LoopStatus.RUNNING
        assert world.state.next_pass_at is None


@simulated
async def test_the_state_says_what_goes_on(world):
    sites, mailbox = world.work("sites"), world.work("mailbox", every=10 * MINUTE, lasts=MINUTE)
    async with world.running(sites, mailbox):
        assert world.state.status is LoopStatus.RUNNING
        assert world.state.started_at == START
        assert world.state.gauge == GO.gauge
        assert set(world.state.working_on) == {"sites", "mailbox"}
        await world.clock.advance(MINUTE)
        assert world.state.working_on == ("sites",)
        assert world.state.next_pass_at == START + 10 * MINUTE
        await world.clock.advance(19 * MINUTE)
        assert world.state.working_on == ("mailbox",)


@simulated
async def test_the_state_says_which_settings_it_obeys(world):
    settings = Settings(claude=ClaudeSettings(five_hour_max_percent=60))
    async with world.running(settings=settings):
        assert world.state.settings == settings


@simulated
async def test_a_restart_keeps_the_turns(world):
    sites = world.work(every=2 * HOUR, lasts=MINUTE)
    async with world.running(sites):
        await world.clock.advance(MINUTE)
    async with world.running(sites):
        assert world.state.next_pass_at == START + 2 * HOUR
        await world.clock.advance(START + 2 * HOUR - world.now - SECOND)
        assert len(sites.starts) == 1
        await world.clock.advance(TICK)
        assert len(sites.starts) == 2


@pytest.mark.parametrize("failure", [ScoutError("Le site ne répond pas."), KeyError("secret")])
@simulated
async def test_a_failure_waits_for_its_turn_and_a_restart_does_not(world, errors, failure):
    broken, healthy = world.work("broken", every=HOUR), world.work("healthy", every=HOUR)
    broken.failure = failure
    async with world.running(broken, healthy):
        await world.clock.advance(5 * HOUR - TICK)
        assert broken.starts == healthy.starts == [START + turn * HOUR for turn in range(5)]
        assert world.outcomes == [RunOutcome.FAILED, RunOutcome.DONE] * 5
    async with world.running(broken, healthy):
        assert len(broken.starts) == 6
        assert len(healthy.starts) == 5

    reports = [run.report for run in world.store.runs.rows.values() if run.task == "broken"]
    (sentence,) = reports[0].errors
    logged = errors()
    assert len(logged) == 5
    assert all(repr(record.exc_info[1]) == repr(failure) for record in logged)
    if isinstance(failure, ScoutError):
        assert sentence == "Le site ne répond pas."
    else:
        assert sentence.startswith("Tâche broken : un problème inattendu")
        assert "secret" not in sentence


@simulated
async def test_a_pass_that_hangs_is_cut_and_waits_for_its_turn(world):
    stuck = world.work("stuck", every=2 * HOUR, lasts=50 * HOUR, at_most=30 * MINUTE)
    mailbox = world.work("mailbox", every=10 * MINUTE, lasts=SECOND)
    async with world.running(stuck, mailbox):
        await world.clock.advance(4 * HOUR - TICK)
        assert stuck.starts == [START, START + 2 * HOUR]
        assert len(mailbox.starts) == 24
        cut = [run for run in world.store.runs.rows.values() if run.task == "stuck"]
        assert [run.outcome for run in cut] == [RunOutcome.TOO_LONG] * 2
        assert [run.finished_at - run.started_at for run in cut] == [30 * MINUTE] * 2


@simulated
async def test_a_pass_longer_than_its_turn_is_followed_by_another(world):
    slow = world.work(every=10 * MINUTE, lasts=25 * MINUTE)
    async with world.running(slow):
        await world.clock.advance(HOUR)
        assert [start - START for start in slow.starts] == [0 * MINUTE, 25 * MINUTE, 50 * MINUTE]


@simulated
async def test_a_task_that_cancels_itself_has_failed(world, errors):
    async def confused():
        raise asyncio.CancelledError

    task = Task(name="sites", label="Sites", every=HOUR, at_most=HOUR, run=confused)
    async with world.running(task):
        assert world.outcomes == [RunOutcome.FAILED]
        assert len(errors()) == 1


@simulated
async def test_one_pass_catches_up_after_the_computer_slept(world):
    sites = world.work(every=2 * HOUR, lasts=MINUTE)
    async with world.running(sites):
        await world.clock.advance(HOUR)
        world.clock.computer_sleeps(9 * HOUR)
        await world.clock.advance(2 * HOUR - TICK)
        assert sites.starts == [START, START + 10 * HOUR]
        await world.clock.advance(TICK)
        assert len(sites.starts) == 3


@simulated
async def test_sleeping_is_not_working_too_long(world):
    async def long_pass():
        for _ in range(30):
            await world.clock.sleep(60)
        return RunReport(found=30)

    task = Task(name="sites", label="Sites", every=6 * HOUR, at_most=HOUR, run=long_pass)
    async with world.running(task):
        await world.clock.advance(10 * MINUTE)
        world.clock.computer_sleeps(90 * MINUTE)
        await world.clock.advance(20 * MINUTE)
        (run,) = world.store.runs.rows.values()
        assert (run.outcome, run.report.found) == (RunOutcome.DONE, 30)


@simulated
async def test_a_clock_set_back_does_not_stop_the_passes(world):
    sites = world.work(every=2 * HOUR, lasts=MINUTE)
    ahead = START + timedelta(days=400)
    world.store.runs.finish(
        world.store.runs.start("sites", ahead), RunOutcome.DONE, RunReport(), ahead
    )
    async with world.running(sites):
        assert sites.starts == [START]


# The 80 % limit


@simulated
async def test_the_limit_stops_a_pass_which_resumes_at_the_reset(world):
    sites = world.work(every=2 * HOUR, lasts=20 * MINUTE)
    reset = START + 47 * MINUTE
    async with world.running(sites):
        await world.clock.advance(6 * MINUTE)
        world.guard.limit(reset)
        await world.clock.advance(4 * MINUTE)  # the gauge is read every five minutes

        (run,) = world.store.runs.rows.values()
        assert (run.outcome, run.finished_at) == (RunOutcome.INTERRUPTED, START + 10 * MINUTE)
        assert world.state.status is LoopStatus.PAUSED
        assert world.state.pause_reason is PauseReason.FIVE_HOUR_LIMIT
        assert world.state.resume_at == world.state.next_pass_at == reset
        assert world.state.gauge.five_hour.percent == 80
        assert world.state.working_on == ()

        await world.clock.advance(reset - world.now - SECOND)
        assert len(sites.starts) == 1
        await world.clock.advance(SECOND)
        assert sites.starts == [START, reset]
        assert world.state.status is LoopStatus.RUNNING
        assert world.state.pause_reason is world.state.resume_at is None
        await world.clock.advance(20 * MINUTE)
        assert world.outcomes == [RunOutcome.INTERRUPTED, RunOutcome.DONE]


@simulated
async def test_the_gauge_is_read_at_its_own_pace(world):
    sites = world.work(every=12 * HOUR, lasts=12 * MINUTE)
    async with world.running(sites):
        await world.clock.advance(HOUR)
        working = [START + turn * GAUGE_WHILE_WORKING for turn in range(3)]
        waiting = [working[-1] + turn * GAUGE_WHILE_WAITING for turn in range(1, 4)]
        assert world.guard.reads == working + waiting


@simulated
async def test_a_limit_without_a_known_end_lifts_at_the_next_good_reading(world):
    sites = world.work()
    world.guard.ruling = Ruling(permission=Permission.STOP, pause_reason=PauseReason.WEEKLY_LIMIT)
    async with world.running(sites):
        await world.clock.advance(HOUR)
        assert sites.starts == []
        assert world.state.pause_reason is PauseReason.WEEKLY_LIMIT
        assert world.state.resume_at is world.state.next_pass_at is None
        world.guard.ruling = GO
        await world.clock.advance(GAUGE_WHILE_WAITING)
        assert sites.starts == [START + HOUR + GAUGE_WHILE_WAITING]


@simulated
async def test_a_limit_that_outlasts_its_reset_is_not_read_without_a_rest(world):
    stuck = Ruling(
        permission=Permission.STOP,
        pause_reason=PauseReason.FIVE_HOUR_LIMIT,
        resume_at=START + 5 * MINUTE,
    )

    async def check():
        world.guard.reads.append(world.now)
        return stuck

    world.guard.check = check
    async with world.running(world.work()):
        await world.clock.advance(40 * MINUTE)
        assert [read - START for read in world.guard.reads] == [
            minutes * MINUTE for minutes in (0, 5, 20, 35)
        ]
        assert world.state.status is LoopStatus.PAUSED
        assert world.state.resume_at is None  # never a time already past


@simulated
async def test_a_reading_that_straddles_the_reset_is_done_again(world):
    sites = world.work()
    reset = START + TICK

    async def check():
        ruling = GO if world.now >= reset else world.guard.ruling  # known before the wait
        await world.clock.sleep(20)
        return ruling

    world.guard.limit(reset)
    world.guard.check = check
    async with world.running(sites):
        await world.clock.advance(MINUTE)
        assert sites.starts == [START + 40 * SECOND]


@simulated
async def test_a_limit_that_ended_while_the_computer_slept(world):
    sites = world.work()
    world.guard.limit(START + 3 * HOUR)
    async with world.running(sites):
        await world.clock.advance(HOUR)
        reads = len(world.guard.reads)
        world.clock.computer_sleeps(8 * HOUR)
        await world.clock.advance()
        assert len(world.guard.reads) == reads + 1
        assert sites.starts == [START + 9 * HOUR]


@pytest.mark.parametrize("known", [True, False])
@simulated
async def test_a_failed_reading_does_not_lift_the_limit(world, known):
    """Internet goes down while Scout waits: nothing says that the limit is over."""
    sites = world.work()
    reset = START + 2 * HOUR if known else None
    world.guard.limit(reset)
    async with world.running(sites):
        world.guard.ruling = NO_GAUGE
        await world.clock.advance(2 * HOUR - SECOND)
        assert sites.starts == []
        assert (world.state.status, world.state.resume_at) == (LoopStatus.PAUSED, reset)
        assert world.state.pause_reason is PauseReason.FIVE_HOUR_LIMIT
        assert world.state.gauge.five_hour.percent == 80
        assert world.state.brain_problem == NO_GAUGE.problem
        await world.clock.advance(HOUR)
        if known:  # the time has come, whatever the gauge
            assert sites.starts == [reset]
            assert world.state.brain_problem == NO_GAUGE.problem
        else:
            assert sites.starts == []
            world.guard.ruling = GO
            await world.clock.advance(GAUGE_WHILE_WORKING)
            assert len(sites.starts) == 1
        assert world.state.status is LoopStatus.RUNNING


@simulated
async def test_a_problem_to_fix_is_looked_at_more_often(world):
    """Whoever has just signed in again does not wait for a quarter of an hour."""
    world.guard.ruling = NO_GAUGE
    async with world.running():
        await world.clock.advance(20 * MINUTE)
        assert world.guard.reads == [START + turn * GAUGE_WHILE_WORKING for turn in range(5)]


@simulated
async def test_the_log_notes_a_ruling_once(world, caplog):
    async with world.running(world.work()):
        for ruling in (GO, NO_GAUGE):
            world.guard.ruling = ruling
            await world.clock.advance(3 * HOUR)
        assert [line for line in caplog.messages if line.startswith("the guard says")] == [
            "the guard says go. No problem.",
            "the guard says no_claude. Vérifiez votre connexion Internet.",
        ]


@simulated
async def test_without_claude_collecting_goes_on(world):
    sites = world.work()
    world.guard.ruling = Ruling(permission=Permission.NO_CLAUDE, problem="Connectez-vous à Claude.")
    async with world.running(sites):
        assert sites.starts == [START]
        assert world.state.status is LoopStatus.RUNNING
        assert world.state.brain_problem == "Connectez-vous à Claude."
        world.guard.ruling = GO
        await world.clock.advance(GAUGE_WHILE_WORKING)
        assert world.state.brain_problem is None


@simulated
async def test_a_slow_reading_holds_nothing_back_but_the_passes(world):
    sites = world.work()
    world.guard.takes = 90 * SECOND
    async with world.running(sites):
        await world.clock.advance(20 * SECOND)
        assert world.state.heartbeat_at == START + 20 * SECOND
        assert await world.answer(ControlKind.PAUSE)
        assert world.state.pause_reason is PauseReason.USER
        await world.answer(ControlKind.RESUME)
        await world.clock.advance(MINUTE)
        assert sites.starts == [START + 90 * SECOND]
        assert world.guard.reads == [START]


@simulated
async def test_a_reading_that_never_ends_is_given_up(world, errors):
    sites = world.work()
    world.guard.takes = 10 * HOUR
    async with world.running(sites):
        await world.clock.advance(MINUTE)
        world.guard.takes = timedelta()
        await world.clock.advance(3 * MINUTE)
        assert len(sites.starts) == 1
        assert len(errors()) == 1


@simulated
async def test_a_guard_that_breaks_is_tried_again_at_the_next_beat(world, errors):
    sites = world.work()
    world.guard.failure = RuntimeError("broken")
    async with world.running(sites):
        await world.clock.advance(MINUTE)
        assert world.guard.reads == [START + beat * TICK for beat in range(7)]
        assert sites.starts == []
        assert world.state.is_alive(world.now)
        assert "limite Claude" in world.state.brain_problem
        assert world.state.next_pass_at is None
        assert await world.answer(ControlKind.PAUSE)
        for kind in (ControlKind.RESUME, ControlKind.RUN_NOW):
            assert "ne commence aucun passage" in await world.answer(kind)
        (error,) = errors()  # not one per beat
        assert "broken" in str(error.exc_info[1])

        world.guard.failure = None
        await world.clock.advance(TICK)
        assert len(sites.starts) == 1
        assert world.state.brain_problem is None


@simulated
async def test_a_failed_reading_is_tried_again_even_during_a_pause(world, errors):
    sites = world.work(every=10 * MINUTE, lasts=SECOND)
    async with world.running(sites):
        await world.clock.advance(10 * MINUTE - TICK)
        world.guard.failure = RuntimeError("broken")
        world.ask(ControlKind.PAUSE)
        await world.clock.advance(TICK)
        await world.answer(ControlKind.RESUME)
        assert world.state.brain_problem
        await world.answer(ControlKind.PAUSE)
        world.guard.failure = None
        await world.clock.advance(TICK)
        assert world.state.brain_problem is None
        assert len(errors()) == 1


# Work that comes and goes, and needs Claude


@simulated
async def test_a_task_that_waits_for_work_runs_when_there_is_some(world):
    sites, readings = world.work(lasts=MINUTE), world.readings(waiting=0)
    async with world.running(sites, readings):
        await world.clock.advance(10 * MINUTE)
        assert readings.starts == []
        assert world.guard.reads == [START]  # nothing to do is no reason to read the gauge

        readings.waiting = 2
        await world.clock.advance(TICK)
        assert world.state.working_on == ("reading",)
        assert world.state.next_pass_at == START + 2 * HOUR  # of the sites
        await world.clock.advance(MINUTE)
        assert world.state.working_on == ()
        assert world.store.runs.latest(1)[0].report == RunReport(read=2)


@simulated
async def test_run_now_is_about_the_sites_whatever_waits_for_claude(world):
    sites, readings = world.work(lasts=20 * MINUTE), world.readings(waiting=1)
    async with world.running(sites, readings):
        await world.clock.advance(25 * MINUTE)
        assert "puis commence un passage" in await world.answer(ControlKind.RUN_NOW)
        await world.clock.advance(MINUTE)
        readings.waiting = 1  # due as well
        assert "déjà en cours" in await world.answer(ControlKind.RUN_NOW)


@simulated
async def test_while_claude_can_not_be_used_nothing_is_asked_and_the_gauge_rests(world):
    sites, readings = world.work(), world.readings(waiting=1)
    world.guard.ruling = NO_GAUGE
    async with world.running(sites, readings):
        await world.clock.advance(20 * MINUTE)
        assert (len(sites.starts), readings.starts) == (1, [])
        assert world.guard.reads == [START + turn * GAUGE_WHILE_WORKING for turn in range(5)]
        world.guard.ruling = GO
        await world.clock.advance(GAUGE_WHILE_WORKING)
        assert len(readings.starts) == 1


@pytest.mark.parametrize(("by", "answered"), [("the user", 3), ("the limit", 4)])
@simulated
async def test_a_pause_waits_for_the_answer_that_claude_is_giving(world, by, answered):
    readings = world.readings(waiting=5, lasts=90 * SECOND)
    async with world.running(readings):
        await world.clock.advance(4 * MINUTE)
        if by == "the user":
            await world.answer(ControlKind.PAUSE)
        else:
            world.guard.limit(START + HOUR)
            await world.clock.advance(MINUTE)
        assert world.state.status is LoopStatus.PAUSED
        assert world.state.working_on == ("reading",)
        await world.clock.advance(MINUTE)
        (run,) = world.store.runs.rows.values()
        assert (run.outcome, run.report) == (RunOutcome.INTERRUPTED, RunReport(read=answered))
        assert world.state.working_on == ()

        await world.clock.advance(START + HOUR - TICK - world.now)
        assert (len(world.outcomes), readings.waiting) == (1, 5 - answered)
        if by == "the user":
            await world.answer(ControlKind.RESUME)
        await world.clock.advance(5 * MINUTE)
        assert readings.waiting == 0
        assert world.outcomes == [RunOutcome.INTERRUPTED, RunOutcome.DONE]


@simulated
async def test_an_answer_that_never_comes_does_not_hold_a_pause_up(world):
    readings = world.readings(waiting=1, lasts=50 * MINUTE)
    async with world.running(readings):
        await world.clock.advance(MINUTE)
        await world.answer(ControlKind.PAUSE)
        await world.clock.advance(3 * MINUTE)
        assert world.state.working_on == ()
        assert (world.outcomes, readings.waiting) == ([RunOutcome.INTERRUPTED], 1)


@simulated
async def test_the_end_does_not_wait_for_an_answer(world):
    async with world.running(world.readings(waiting=1, lasts=50 * MINUTE)) as loop:
        await world.clock.advance(MINUTE)
        loop.request_stop()
        await world.clock.advance()
        assert world.process.done()
        assert world.outcomes == [RunOutcome.INTERRUPTED]


@simulated
async def test_a_task_that_meets_the_limit_before_the_loop_has_not_failed(world):
    readings = world.readings(waiting=2)
    async with world.running(readings):
        readings.failure = BudgetReachedError("Votre consommation Claude a atteint la limite.")
        world.guard.limit(START + HOUR)
        await world.clock.advance(MINUTE)
        (run,) = world.store.runs.rows.values()
        assert (run.outcome, run.report) == (RunOutcome.INTERRUPTED, RunReport())
        assert world.state.pause_reason is PauseReason.FIVE_HOUR_LIMIT
        readings.failure = None
        await world.clock.advance(HOUR)
        assert readings.waiting == 0


@simulated
async def test_a_moment_without_a_gauge_is_no_failure(world, errors):
    """Nothing is red in the journal, and no quarter of an hour is lost."""
    readings = world.readings(waiting=2)
    async with world.running(readings):
        readings.failure = NotNowError(NO_GAUGE.problem)
        world.guard.ruling = NO_GAUGE
        await world.clock.advance(MINUTE)
        (run,) = world.store.runs.rows.values()
        assert (run.outcome, run.report) == (RunOutcome.INTERRUPTED, RunReport())
        assert world.state.brain_problem == NO_GAUGE.problem
        readings.failure, world.guard.ruling = None, GO
        await world.clock.advance(GAUGE_WHILE_WORKING + 2 * MINUTE)
        assert readings.waiting == 0
        assert errors() == []


@simulated
async def test_a_task_that_fails_is_left_alone_for_a_while(world, errors):
    readings = world.readings(waiting=3)
    readings.failure = BrainReplyError("Claude ne répond pas.")
    async with world.running(readings):
        await world.clock.advance(40 * MINUTE)
        assert readings.starts == [START + turn * REST_AFTER_A_FAILURE for turn in range(3)]
        assert world.store.runs.latest(1)[0].report.errors == ("Claude ne répond pas.",)
        assert len(errors()) == 3

        readings.failure, readings.waiting = None, 1
        await world.clock.advance(6 * MINUTE)
        assert (len(readings.starts), readings.waiting) == (4, 0)
        readings.waiting = 1  # it works again: at its own pace
        await world.clock.advance(MINUTE)
        assert readings.waiting == 0


@simulated
async def test_not_knowing_whether_there_is_work_costs_nothing_else(world, errors):
    def wanted():
        raise StoreError("La base est occupée.")

    sites, readings = world.work(lasts=MINUTE), world.readings(waiting=1)
    broken = replace(readings.task, wanted=wanted)
    async with world.running(sites, broken):
        await world.clock.advance(5 * MINUTE)
        assert world.state.is_alive(world.now)
        assert (len(sites.starts), readings.starts) == (1, [])
        assert len(errors()) == 1  # not one per beat


# Requests


@simulated
async def test_the_pause_of_the_user_lasts_until_they_resume(world):
    sites = world.work(every=2 * HOUR, lasts=20 * MINUTE)
    async with world.running(sites):
        await world.clock.advance(5 * MINUTE)
        assert "en pause" in await world.answer(ControlKind.PAUSE)
        assert world.outcomes == [RunOutcome.INTERRUPTED]
        world.guard.reads.clear()
        await world.clock.advance(3 * HOUR)
        assert len(sites.starts) == 1
        assert len(world.guard.reads) == 3 * HOUR // GAUGE_WHILE_WAITING
        assert world.state.status is LoopStatus.PAUSED
        assert world.state.pause_reason is PauseReason.USER
        assert world.state.resume_at is world.state.next_pass_at is None

        assert "en marche" in await world.answer(ControlKind.RESUME)
        assert sites.starts == [START, world.now]
        assert world.state.status is LoopStatus.RUNNING


@pytest.mark.parametrize("crash", [False, True])
@simulated
async def test_the_pause_of_the_user_survives_a_restart(world, crash):
    sites = world.work()
    async with world.running(sites):
        await world.answer(ControlKind.PAUSE)
        paused = world.state
    if crash:
        world.store.loop.saved.append(paused)
    async with world.running(sites):
        await world.clock.advance(3 * HOUR)
        assert len(sites.starts) == 1
        assert world.state.pause_reason is PauseReason.USER
        await world.answer(ControlKind.RESUME)
        assert len(sites.starts) == 2


@simulated
async def test_a_pause_asked_while_scout_was_off_comes_first(world):
    sites = world.work()
    control = world.ask(ControlKind.PAUSE)
    async with world.running(sites):
        assert world.store.controls.get(control).answer
        await world.clock.advance(HOUR)
        assert sites.starts == []


@simulated
async def test_requests_left_while_scout_was_off_keep_their_order(world):
    world.guard.takes = SECOND
    controls = [world.ask(ControlKind.RESUME), world.ask(ControlKind.PAUSE)]
    async with world.running(world.work()):
        await world.clock.advance(MINUTE)
        assert all(world.store.controls.get(control).answer for control in controls)
        assert world.state.pause_reason is PauseReason.USER


@simulated
async def test_run_now_makes_every_task_due(world):
    sites = world.work("sites", every=5 * HOUR, lasts=MINUTE)
    mailbox = world.work("mailbox", every=5 * HOUR, lasts=10 * MINUTE)
    async with world.running(sites, mailbox):
        await world.clock.advance(5 * MINUTE)
        assert "commence un passage" in await world.answer(ControlKind.RUN_NOW)
        assert sites.starts == [START, world.now]
        assert mailbox.starts == [START]  # never twice at once
        await world.clock.advance(5 * MINUTE)
        assert mailbox.starts == [START, START + 10 * MINUTE]
        await world.clock.advance(HOUR)
        assert len(sites.starts) == len(mailbox.starts) == 2


@simulated
async def test_run_now_says_when_a_pass_is_already_running(world):
    async with world.running(world.work()):
        assert "déjà en cours" in await world.answer(ControlKind.RUN_NOW)


@simulated
async def test_run_now_changes_nothing_to_the_pause_of_the_user(world):
    sites = world.work(every=2 * HOUR, lasts=MINUTE)
    async with world.running(sites):
        await world.clock.advance(MINUTE)
        await world.answer(ControlKind.PAUSE)
        assert "en pause" in await world.answer(ControlKind.RUN_NOW)
        assert world.state.pause_reason is PauseReason.USER
        await world.clock.advance(HOUR)
        assert sites.starts == [START]


@simulated
async def test_at_the_end_of_the_pause_of_the_user_scout_goes_and_looks(world):
    """Without waiting for its usual turn: that is what « Reprendre » asks for."""
    sites = world.work(every=2 * HOUR, lasts=MINUTE)
    async with world.running(sites):
        await world.clock.advance(MINUTE)
        assert await world.answer(ControlKind.RESUME) == "Scout est en marche."
        assert sites.starts == [START], "it was not in pause"
        await world.answer(ControlKind.PAUSE)
        await world.clock.advance(MINUTE)
        assert "commence un passage" in await world.answer(ControlKind.RESUME)
        assert sites.starts == [START, world.now]
        await world.clock.advance(HOUR)
        assert len(sites.starts) == 2


@pytest.mark.parametrize("kind", list(ControlKind))
@simulated
async def test_no_request_lifts_the_limit(world, kind):
    sites = world.work(every=6 * HOUR, lasts=MINUTE)
    reset = START + 2 * HOUR

    async def handler(control):
        return "C'est fait."

    async with world.running(sites, handlers=dict.fromkeys(ControlKind, handler)):
        await world.clock.advance(MINUTE)
        world.guard.limit(reset)
        await world.clock.advance(GAUGE_WHILE_WAITING)
        answer = await world.answer(kind)
        assert answer
        if kind in (ControlKind.RESUME, ControlKind.RUN_NOW):
            assert "à 11:00" in answer
        await world.clock.advance(reset - world.now - SECOND)
        assert sites.starts == [START]
        assert world.state.status is LoopStatus.PAUSED
        await world.clock.advance(SECOND)
        assert sites.starts == ([START, reset] if kind is ControlKind.RUN_NOW else [START])


@pytest.mark.parametrize(
    ("reason", "resume_at", "name", "end"),
    [
        (PauseReason.FIVE_HOUR_LIMIT, START + 2 * HOUR, "limite de 5 heures", "à 11:00"),
        (PauseReason.WEEKLY_LIMIT, None, "limite de la semaine", "dès qu'elle sera remise à zéro"),
    ],
)
@simulated
async def test_the_answer_knows_the_limit_from_the_first_second(
    world, reason, resume_at, name, end
):
    world.guard.limit(resume_at, reason)
    world.guard.takes = SECOND
    control = world.ask(ControlKind.RUN_NOW)
    async with world.running(world.work()):
        await world.clock.advance(SECOND)
        answer = world.store.controls.get(control).answer
        assert f"Votre abonnement Claude a atteint {french.percent(80)} de sa {name}," in answer
        assert f"Il reprendra {end} et fera alors le passage demandé." in answer


@simulated
async def test_a_higher_limit_has_scout_resume_without_waiting(world):
    """The user has just said that it may go further into their plan."""
    sites = world.work()
    world.guard.limit(START + 2 * HOUR)
    async with world.running(sites):
        assert (world.state.status, world.state.stops_at) == (LoopStatus.PAUSED, 80)
        reads = len(world.guard.reads)
        world.guard.ruling = GO
        answer = await world.answer(ControlKind.LIMITS_CHANGED)
        assert answer == "C'est noté. Scout relit votre consommation."
        await world.clock.advance(2 * TICK)
        assert (world.state.status, world.state.stops_at) == (LoopStatus.RUNNING, None)
        assert len(world.guard.reads) == reads + 1, "read once more, not at every beat"
        assert len(sites.starts) == 1


@simulated
async def test_a_lower_limit_stops_what_goes_on(world):
    sites = world.work(lasts=HOUR)
    async with world.running(sites):
        assert world.state.working_on == ("sites",)
        world.guard.limit(START + 2 * HOUR)
        await world.answer(ControlKind.LIMITS_CHANGED)
        await world.clock.advance(2 * TICK)
        assert (world.state.status, world.state.working_on) == (LoopStatus.PAUSED, ())


@simulated
async def test_a_limit_changed_while_the_gauge_is_read_is_heard_too(world):
    """That reading may have looked at the limit before."""
    world.guard.limit(START + 2 * HOUR)
    async with world.running(world.work()):
        world.guard.takes = 2 * TICK
        await world.answer(ControlKind.LIMITS_CHANGED)
        await world.clock.advance(TICK)
        reads = len(world.guard.reads)
        await world.answer(ControlKind.LIMITS_CHANGED)
        await world.clock.advance(6 * TICK)
        assert len(world.guard.reads) == reads + 1


@simulated
async def test_a_higher_limit_does_not_lift_a_stop_that_nobody_can_check(world):
    world.guard.limit(START + 2 * HOUR)
    async with world.running(world.work()):
        world.guard.ruling = Ruling(permission=Permission.NO_CLAUDE, problem="Jauge illisible.")
        await world.answer(ControlKind.LIMITS_CHANGED)
        await world.clock.advance(2 * TICK)
        assert (world.state.status, world.state.stops_at) == (LoopStatus.PAUSED, 80)
        world.guard.ruling = GO
        await world.clock.advance(6 * MINUTE)
        assert world.state.status is LoopStatus.RUNNING


@simulated
async def test_the_two_pauses_are_independent(world):
    sites = world.work()
    reset = START + 2 * HOUR
    world.guard.limit(reset)
    async with world.running(sites):
        assert world.state.pause_reason is PauseReason.FIVE_HOUR_LIMIT
        await world.answer(ControlKind.PAUSE)
        assert world.state.pause_reason is PauseReason.USER
        assert world.state.resume_at is None
        await world.answer(ControlKind.RESUME)
        assert world.state.pause_reason is PauseReason.FIVE_HOUR_LIMIT
        assert world.state.resume_at == reset

        await world.answer(ControlKind.PAUSE)
        await world.clock.advance(3 * HOUR)
        assert world.state.gauge == GO.gauge  # the limit is over
        assert world.state.pause_reason is PauseReason.USER
        assert sites.starts == []
        await world.answer(ControlKind.RESUME)
        assert len(sites.starts) == 1


@simulated
async def test_a_request_nobody_knows_is_answered_too(world):
    async with world.running():
        assert "Mettez Scout à jour" in await world.answer(ControlKind.TEST_MAILBOX)


@simulated
async def test_the_number_of_a_forgotten_request_may_come_back(world):
    """SQLite gives it again once the journal is tidied."""
    async with world.running():
        assert await world.answer(ControlKind.PAUSE)
        await world.clock.advance(TICK)
        world.store.controls.all.clear()
        assert await world.answer(ControlKind.RESUME)
        assert list(world.store.controls.all) == [1]
        assert world.state.status is LoopStatus.RUNNING


@simulated
async def test_a_slow_answer_delays_nothing_else(world):
    seen = []

    async def handler(control):
        seen.append(control.payload["search"])
        await world.clock.sleep(60)
        return f"Recherche {control.payload['search']} à jour."

    async with world.running(handlers={ControlKind.SEARCH_CHANGED: handler}):
        first = world.ask(ControlKind.SEARCH_CHANGED, {"search": 1})
        second = world.ask(ControlKind.SEARCH_CHANGED, {"search": 2})
        assert await world.answer(ControlKind.PAUSE)
        assert world.state.heartbeat_at == world.now
        assert seen == [1]  # the second one waits for the first
        await world.clock.advance(3 * MINUTE)
        assert seen == [1, 2]
        answers = [world.store.controls.get(control).answer for control in (first, second)]
        assert answers == ["Recherche 1 à jour.", "Recherche 2 à jour."]


@pytest.mark.parametrize(
    ("failure", "sentence"),
    [
        (ScoutError("Votre disque est plein."), "Votre disque est plein."),
        (KeyError("x"), "Réessayez dans quelques minutes."),
    ],
)
@simulated
async def test_a_handler_that_fails_gives_an_answer(world, errors, failure, sentence):
    async def handler(control):
        raise failure

    async with world.running(handlers={ControlKind.TEST_MAILBOX: handler}):
        assert await world.answer(ControlKind.TEST_MAILBOX) == f"{NOT_DONE} {sentence}"
        (error,) = errors()
        assert error.exc_info[1] is failure


@simulated
async def test_a_handler_that_never_ends_gives_an_answer_too(world, errors):
    async def handler(control):
        await world.clock.sleep(24 * 3600)

    async with world.running(handlers={ControlKind.TEST_MAILBOX: handler}):
        assert await world.answer(ControlKind.TEST_MAILBOX) is None
        await world.clock.advance(5 * MINUTE)
        said = world.store.controls.get(1).answer
        assert said == f"{NOT_DONE} Réessayez dans quelques minutes."
        assert len(errors()) == 1


@simulated
async def test_a_request_cut_by_the_end_waits_for_the_next_start(world):
    handled = []

    async def handler(control):
        handled.append(control.id)
        await world.clock.sleep(60)
        return "C'est fait."

    handlers = {ControlKind.SEARCH_CHANGED: handler}
    async with world.running(handlers=handlers):
        assert await world.answer(ControlKind.SEARCH_CHANGED) is None
    async with world.running(handlers=handlers):
        await world.clock.advance(MINUTE)
        assert handled == [1, 1]
        assert world.store.controls.get(1).answer == "C'est fait."


# The database


@simulated
async def test_a_locked_database_loses_nothing(world, errors, caplog):
    sites = world.work(every=HOUR, lasts=5 * MINUTE)
    async with world.running(sites):
        await world.clock.advance(4 * MINUTE)
        world.store.failure = StoreError("La base est occupée.")
        control = world.ask(ControlKind.RUN_NOW)
        await world.clock.advance(3 * HOUR)
        assert sites.starts == [START]  # no pass without its row
        assert 1 <= len(errors()) <= 3  # not one per beat

        world.store.failure = None
        await world.clock.advance(TICK)
        first = world.store.runs.rows[1]
        assert (first.outcome, first.finished_at) == (RunOutcome.DONE, START + 5 * MINUTE)
        assert world.store.controls.get(control).answer
        assert "works again" in caplog.text
        assert len(sites.starts) == 2
        await world.clock.advance(30 * MINUTE)
        assert len(sites.starts) == 2


@pytest.mark.parametrize("until_the_end", [False, True])
@simulated
async def test_a_database_locked_at_start_does_not_lose_the_pause(
    world, errors, monkeypatch, until_the_end
):
    sites = world.work()
    async with world.running(sites):
        await world.answer(ControlKind.PAUSE)
    read = Reluctant(monkeypatch, world.store.loop, "user_paused")
    async with world.running(sites):
        await world.clock.advance(MINUTE)
        read.fails = until_the_end
        await world.clock.advance(HOUR)
    assert world.state.pause_reason is PauseReason.USER
    assert len(sites.starts) == 1
    assert len(errors()) == 1


@simulated
async def test_an_answer_is_only_given_once_the_pause_is_saved(world, errors, monkeypatch):
    async with world.running():
        save = Reluctant(monkeypatch, world.store.loop, "save")
        assert await world.answer(ControlKind.PAUSE) is None
        assert len(errors()) == 1
        save.fails = False
        await world.clock.advance(TICK)
        assert world.state.pause_reason is PauseReason.USER
        assert world.store.controls.get(1).answer


@simulated
async def test_the_end_of_a_pass_is_written_until_it_succeeds(world, errors, monkeypatch):
    finish = Reluctant(monkeypatch, world.store.runs, "finish")
    async with world.running(world.work(lasts=MINUTE)):
        await world.clock.advance(5 * MINUTE)
        assert world.outcomes == [None]
        assert len(errors()) == 1
        finish.fails = False
        await world.clock.advance(TICK)
        (run,) = world.store.runs.rows.values()
        assert (run.outcome, run.finished_at) == (RunOutcome.DONE, START + MINUTE)


@pytest.mark.parametrize("from_the_start", [True, False])
@simulated
async def test_the_window_says_when_nothing_is_saved_any_more(world, errors, from_the_start):
    """``scout status`` and the dashboard only know what is saved."""
    said = []
    full = StoreError("Le disque est plein.")
    world.store.failure = full if from_the_start else None
    async with world.running(world.work(), say=said.append):
        for _ in range(2):
            world.store.failure = full
            await world.clock.advance(HEARTBEAT_LOST_AFTER - 2 * TICK)
            assert said == []
            await world.clock.advance(HOUR)
            assert said == [
                "Scout tourne, mais n'arrive plus à enregistrer ses données. Le disque est plein."
            ]
            world.store.failure = None
            await world.clock.advance(MINUTE)
            assert said[1:] == ["Scout enregistre de nouveau ses données."]
            said.clear()
        assert errors()


@simulated
async def test_a_window_that_is_gone_does_not_end_the_loop(world, errors):
    def say(sentence):
        raise OSError("no window any more")

    async with world.running(world.work(), say=say):
        world.store.failure = StoreError("Le disque est plein.")
        await world.clock.advance(HOUR)
        world.store.failure = None
        await world.clock.advance(TICK)
        assert world.state.is_alive(world.now)
        assert 1 <= len(errors()) <= 4  # not one per beat


@pytest.mark.parametrize("asked_to_stop", [False, True])
@simulated
async def test_a_loop_whose_folder_is_gone_ends_and_writes_nothing(world, asked_to_stop):
    """Moved, or replaced by the folder of another loop."""
    ours = True
    async with world.running(world.work(), still_ours=lambda: ours) as loop:
        await world.clock.advance(MINUTE)
        saved, rows = list(world.store.loop.saved), dict(world.store.runs.rows)
        ours = False
        if asked_to_stop:
            loop.request_stop()
        await world.clock.advance(timedelta() if asked_to_stop else TICK)
        assert world.process.done()
        assert (world.store.loop.saved, world.store.runs.rows) == (saved, rows)


@simulated
async def test_the_journal_is_closed_at_start_and_tidied_once_a_day(world, monkeypatch):
    world.store.runs.start("sites", START - HOUR)
    forgotten = []
    for shelf in ("controls", "runs", "requests", "captures", "mailbox"):
        monkeypatch.setattr(getattr(world.store, shelf), "forget_before", forgotten.append)
    async with world.running():
        assert world.outcomes == [RunOutcome.INTERRUPTED]
        await world.clock.advance(HOUR)
        assert forgotten == [START - KEEP_JOURNAL] * 5
        world.clock.computer_sleeps(23 * HOUR - TICK)
        await world.clock.advance()
        assert len(forgotten) == 5
        await world.clock.advance(TICK)
        assert forgotten[5:] == [START + 24 * HOUR - KEEP_JOURNAL] * 5


# The end


@simulated
async def test_the_end_is_clean(world):
    async with world.running(world.work()) as loop:
        await world.clock.advance(MINUTE)
        loop.request_stop()
        loop.request_stop()
        await world.clock.advance()  # no beat needed
        assert world.now == START + MINUTE
        assert world.state.status is LoopStatus.STOPPED
        assert world.state.working_on == ()
        assert world.state.next_pass_at is None
        assert world.outcomes == [RunOutcome.INTERRUPTED]
    loop.request_stop()
    assert asyncio.all_tasks() == {asyncio.current_task()}


@simulated
async def test_a_pass_that_ends_with_the_loop_is_not_interrupted(world):
    async def last():
        loop.request_stop()
        return RunReport(found=1)

    task = Task(name="sites", label="Sites", every=HOUR, at_most=HOUR, run=last)
    loop = Loop(world.store, world.guard, [task], world.clock)
    await loop.run()
    assert world.outcomes == [RunOutcome.DONE]


@simulated
async def test_a_stopped_loop_announces_nothing(world):
    world.guard.limit(START + 2 * HOUR)
    async with world.running(world.work()):
        assert world.state.resume_at
    assert world.state.status is LoopStatus.STOPPED
    assert (world.state.pause_reason, world.state.resume_at) == (None, None)


@simulated
async def test_a_stop_asked_before_the_start(world):
    sites = world.work()
    loop = Loop(world.store, world.guard, [sites.task], world.clock)
    loop.request_stop()
    await loop.run()
    assert sites.starts == []
    assert world.state.status is LoopStatus.STOPPED


@simulated
async def test_a_cancelled_loop_ends_as_cleanly(world):
    """What ``asyncio.run`` does at Ctrl-C."""
    loop = Loop(world.store, world.guard, [world.work().task], world.clock)
    run = asyncio.create_task(loop.run())
    await world.clock.advance(MINUTE)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run
    assert world.outcomes == [RunOutcome.INTERRUPTED]
    assert world.state.status is LoopStatus.STOPPED


@simulated
async def test_a_reading_in_progress_does_not_delay_the_end(world):
    world.guard.takes = 30 * SECOND
    async with world.running(world.work()) as loop:
        loop.request_stop()
        await world.clock.advance()
        assert world.now == START
        assert world.state.status is LoopStatus.STOPPED
        assert world.state.brain_problem is None


@simulated
async def test_a_task_that_ignores_its_cancellation(world, caplog):
    let_go = asyncio.Event()

    async def deaf():
        while not let_go.is_set():
            with suppress(asyncio.CancelledError):
                await let_go.wait()
        return RunReport()

    task = Task(name="sites", label="Sites", every=HOUR, at_most=10 * MINUTE, run=deaf)
    loop = Loop(world.store, world.guard, [task], world.clock)
    run = asyncio.create_task(loop.run())
    try:
        await world.clock.advance(3 * HOUR)
        assert len(world.store.runs.rows) == 1  # still running: never a second one
        assert world.state.working_on == ("sites",)

        loop.request_stop()
        await world.clock.advance(STOP_WITHIN - SECOND)
        assert not run.done()
        await world.clock.advance(SECOND)
        assert run.done()
        assert world.outcomes == [RunOutcome.TOO_LONG]
        assert world.state.status is LoopStatus.STOPPED
        assert world.state.working_on == ()
        assert "left behind" in caplog.text
    finally:
        let_go.set()  # or a failure above would never end


@simulated
async def test_a_cancelled_pass_has_time_to_finish_properly(world):
    async def careful():
        try:
            await world.clock.sleep(3600)
        finally:
            await world.clock.sleep(15)
            tidy.append(world.now)

    tidy = []
    task = Task(name="sites", label="Sites", every=HOUR, at_most=2 * HOUR, run=careful)
    async with world.running(task):
        await world.answer(ControlKind.PAUSE)
        await world.clock.advance(STOP_WITHIN)
        assert tidy == [START + TICK + 15 * SECOND]
        assert world.outcomes == [RunOutcome.INTERRUPTED]


@simulated
async def test_a_failure_while_being_cut_is_not_hidden(world, errors):
    async def clumsy():
        try:
            await world.clock.sleep(3600)
        finally:
            raise ScoutError("Le disque est plein.")

    task = Task(name="sites", label="Sites", every=HOUR, at_most=2 * HOUR, run=clumsy)
    async with world.running(task):
        await world.answer(ControlKind.PAUSE)
        (run,) = world.store.runs.rows.values()
        assert run.outcome is RunOutcome.INTERRUPTED
        assert run.report.errors == ("Le disque est plein.",)
        assert len(errors()) == 1


@simulated
async def test_a_swallowed_cancellation_is_sent_again(world):
    async def hard_of_hearing():
        with suppress(asyncio.CancelledError):
            await world.clock.sleep(3600)
        await world.clock.sleep(3600)

    task = Task(name="sites", label="Sites", every=HOUR, at_most=2 * HOUR, run=hard_of_hearing)
    async with world.running(task):
        await world.answer(ControlKind.PAUSE)
        assert world.state.working_on == ("sites",)
        await world.clock.advance(STOP_WITHIN)
        assert world.state.working_on == ()
        assert world.outcomes == [RunOutcome.INTERRUPTED]


def test_another_thread_stops_the_real_clock_at_once():
    store, guard = FakeStore(), FakeGuard(SystemClock())
    loop = Loop(store, guard, [], SystemClock())
    timer = threading.Timer(0.05, loop.request_stop)
    timer.start()
    began = time.monotonic()
    asyncio.run(loop.run())
    timer.join()
    loop.request_stop()  # too late, and harmless
    assert time.monotonic() - began < TICK.total_seconds() / 2
    assert store.loop.saved[-1].status is LoopStatus.STOPPED


def test_a_signal_handler_may_ask_for_the_end():
    async def interrupted():
        signal.raise_signal(signal.SIGTERM)
        await asyncio.Event().wait()

    store = FakeStore()
    task = Task(name="sites", label="Sites", every=HOUR, at_most=HOUR, run=interrupted)
    loop = Loop(store, FakeGuard(SystemClock()), [task], SystemClock())
    before = signal.signal(signal.SIGTERM, lambda *_: loop.request_stop())
    try:
        asyncio.run(loop.run())
    finally:
        signal.signal(signal.SIGTERM, before)
    assert [run.outcome for run in store.runs.rows.values()] == [RunOutcome.INTERRUPTED]
    assert store.loop.saved[-1].status is LoopStatus.STOPPED
