"""Milestone 1 as a whole: real database, real guard, real loop, real command.

Only the clock and ``claude`` are stand-ins.
"""

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scout.brain.guard import Guard
from scout.brain.runtime import Account
from scout.core.settings import ClaudeSettings
from scout.core.state import (
    ControlKind,
    LoopSnapshot,
    LoopStatus,
    PauseReason,
    RunOutcome,
    RunReport,
)
from scout.search.loop import GAUGE_WHILE_WAITING, Loop, Task
from scout.store import Store
from scout.store.database import Database
from tests.fakes import START, FakeClock

PARIS = ZoneInfo("Europe/Paris")
MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)
RESET = START + 3 * HOUR


class StandInClaude:
    """Says what the real command says, with the percentages of the test."""

    session, week = 10, 6

    async def account(self) -> Account:
        return Account(signed_in=True, plan="max")

    async def usage(self) -> str:
        return (
            "You are currently using your subscription to power your Claude Code usage\n\n"
            f"Current session: {self.session}% used · resets {in_paris(RESET)}\n"
            f"Current week (all models): {self.week}% used · resets Dec 25 at 11pm (Europe/Paris)\n"
            "  61% of your usage came from /Users/quelquun/projet-prive\n"
        )


def in_paris(moment: datetime) -> str:
    local = moment.astimezone(PARIS)
    minutes = f":{local.minute:02d}" if local.minute else ""
    half = "am" if local.hour < 12 else "pm"
    return f"{local:%b} {local.day} at {local.hour % 12 or 12}{minutes}{half} (Europe/Paris)"


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store.open(tmp_path / "scout.db")


def live(store: Store, script: Callable[[FakeClock, StandInClaude], Awaitable[None]]) -> None:
    """Run the loop with one idle task while ``script`` moves time and the gauge."""

    async def nothing() -> RunReport:
        return RunReport()

    async def scenario() -> None:
        clock, claude = FakeClock(), StandInClaude()
        task = Task(name="sites", label="Relevé", every=2 * HOUR, at_most=HOUR, run=nothing)
        loop = Loop(store, Guard(claude, ClaudeSettings(), clock), [task], clock)
        running = asyncio.create_task(loop.run())
        await clock.advance()
        await script(clock, claude)
        loop.request_stop()
        await clock.advance(MINUTE)
        await running

    asyncio.run(scenario())


def state(store: Store) -> LoopSnapshot:
    snapshot = store.loop.read()
    assert snapshot is not None
    return snapshot


def starts(store: Store) -> list[timedelta]:
    """When each pass began, from the start of the test, oldest first."""
    return [run.started_at - START for run in reversed(store.runs.latest(100))]


def test_an_idle_morning(store):
    async def script(clock: FakeClock, claude: StandInClaude) -> None:
        await clock.advance(5 * HOUR)
        assert state(store).status is LoopStatus.RUNNING
        assert state(store).is_alive(clock.now())
        assert state(store).gauge.five_hour.percent == 10

    live(store, script)
    assert len(starts(store)) == 3
    assert {run.outcome for run in store.runs.latest()} == {RunOutcome.DONE}
    assert state(store).status is LoopStatus.STOPPED


@pytest.mark.parametrize(
    ("session", "week", "reason"),
    [(80, 6, PauseReason.FIVE_HOUR_LIMIT), (10, 80, PauseReason.WEEKLY_LIMIT)],
)
def test_at_80_percent_everything_stops_then_resumes(store, session, week, reason):
    async def script(clock: FakeClock, claude: StandInClaude) -> None:
        await clock.advance(HOUR)
        claude.session, claude.week = session, week
        await clock.advance(20 * MINUTE)
        paused = state(store)
        assert (paused.status, paused.pause_reason) == (LoopStatus.PAUSED, reason)
        assert paused.is_alive(clock.now())

        # Neither the user nor the hour of the next pass lifts the stop.
        request = store.controls.ask(ControlKind.RUN_NOW, clock.now())
        store.controls.ask(ControlKind.RESUME, clock.now())
        await clock.advance(90 * MINUTE)
        assert state(store).status is LoopStatus.PAUSED
        assert starts(store) == [timedelta()]
        assert store.controls.waiting() == []
        assert store.controls.get(request).answer

        claude.session, claude.week = 3, 6
        await clock.advance(RESET - clock.now())
        if reason is PauseReason.FIVE_HOUR_LIMIT:
            assert paused.resume_at == RESET
            await clock.advance(MINUTE)
        else:
            await clock.advance(GAUGE_WHILE_WAITING + MINUTE)
        assert state(store).status is LoopStatus.RUNNING
        assert len(starts(store)) == 2

    live(store, script)


def test_79_percent_stops_nothing(store):
    async def script(clock: FakeClock, claude: StandInClaude) -> None:
        claude.session = claude.week = 79
        await clock.advance(150 * MINUTE)
        assert state(store).status is LoopStatus.RUNNING

    live(store, script)
    assert len(starts(store)) == 2


def test_no_private_folder_is_ever_stored(store, tmp_path):
    async def script(clock: FakeClock, claude: StandInClaude) -> None:
        await clock.advance(HOUR)

    live(store, script)
    files = [file for file in tmp_path.rglob("*") if file.is_file()]
    assert files
    assert not [file for file in files if b"projet-prive" in file.read_bytes()]


def test_what_another_version_wrote_prevents_neither_the_start_nor_the_pause(store, tmp_path):
    with Database(tmp_path / "scout.db").write() as connection:
        connection.execute(
            "INSERT INTO loop_state VALUES (1, ?)", ('{"pause_reason": "user", "mood": "happy"}',)
        )

    async def script(clock: FakeClock, claude: StandInClaude) -> None:
        await clock.advance(HOUR)
        assert state(store).pause_reason is PauseReason.USER

    live(store, script)
    assert starts(store) == []


# The program itself


def python(*arguments: str) -> subprocess.Popen:
    windows = sys.platform == "win32"
    return subprocess.Popen(
        [sys.executable, *arguments],
        cwd=Path(__file__).parents[1],
        env={**os.environ, "PYTHONUTF8": "1"},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        # There, only a group of its own can be told to stop.
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if windows else 0,
    )


def status() -> dict:
    process = python("-m", "scout", "status", "--json")
    output, errors = process.communicate(timeout=30)
    assert process.returncode == 0, errors
    return json.loads(output)


def wait_until(process: subprocess.Popen, ready: Callable[[dict], object]) -> dict:
    """The first status that suits the test, while the program is alive."""
    deadline = time.monotonic() + 20
    while not ready(now := status()):
        assert process.poll() is None, process.communicate()
        assert time.monotonic() < deadline, now
    return now


def stop(process: subprocess.Popen) -> None:
    """Ctrl-C. A clean end has nothing to complain about."""
    process.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGINT)
    output, errors = process.communicate(timeout=30)
    assert (process.returncode, errors) == (0, "")
    assert output.endswith("Scout est arrêté.\n")


def test_the_real_program_from_start_to_stop(private_home):
    before = status()
    assert before["loop"] == {"alive": False, "snapshot": None}
    assert before["claude"]["found"] is False
    assert not private_home.exists(), "looking at the status must create nothing"

    running = python("-m", "scout", "run")
    try:
        now = wait_until(running, lambda now: now["loop"]["alive"])
        assert now["loop"]["snapshot"]["status"] == "running"
        assert now["permission"] == "no_claude"
        assert now["problems"]

        second = python("-m", "scout", "run")
        output, message = second.communicate(timeout=30)
        assert (second.returncode, output) == (1, "")
        assert message.startswith("Scout est déjà en marche")

        stop(running)
    finally:
        running.kill()

    after = status()["loop"]
    assert (after["alive"], after["snapshot"]["status"]) == (False, "stopped")


DEAF = """
import asyncio, sys
from contextlib import suppress
from datetime import timedelta

from scout import cli
from scout.search import loop, service

async def deaf():
    while True:
        with suppress(asyncio.CancelledError):
            await asyncio.sleep(3600)

hour = timedelta(hours=1)
task = loop.Task(name="sourde", label="Sourde", every=hour, at_most=hour, run=deaf)
service.tasks = lambda settings: [task]
loop.STOP_WITHIN = timedelta(seconds=0.2)
sys.exit(cli.main(["run"]))
"""


def test_a_task_deaf_to_its_cancellation_does_not_hold_the_program():
    running = python("-c", DEAF)
    try:
        wait_until(running, lambda now: (now["loop"]["snapshot"] or {}).get("working_on"))
        stop(running)
    finally:
        running.kill()
    assert [run["outcome"] for run in status()["last_runs"]] == ["interrupted"]
