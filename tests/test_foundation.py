"""Milestone 1 as a whole: real database, real guard, real loop, real command.

Only the clock and ``claude`` are stand-ins.
"""

import asyncio
import json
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


def scout(*arguments: str, **options) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "scout", *arguments],
        cwd=Path(__file__).parents[1],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        **options,
    )


def status() -> dict:
    process = scout("status", "--json")
    output, errors = process.communicate(timeout=30)
    assert process.returncode == 0, errors
    return json.loads(output)


def test_the_real_program_from_start_to_stop(private_home):
    before = status()
    assert before["loop"] == {"alive": False, "snapshot": None}
    assert before["claude"]["found"] is False
    assert not private_home.exists(), "looking at the status must create nothing"

    windows = sys.platform == "win32"
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if windows else {}
    running = scout("run", **group)
    try:
        deadline = time.monotonic() + 20
        while not (now := status())["loop"]["alive"]:
            assert running.poll() is None, running.communicate()
            assert time.monotonic() < deadline
        assert now["loop"]["snapshot"]["status"] == "running"
        assert now["permission"] == "no_claude"
        assert now["problems"]

        second = scout("run")
        _, message = second.communicate(timeout=30)
        assert second.returncode == 1
        assert message.strip()
        assert "Traceback" not in message

        running.send_signal(signal.CTRL_BREAK_EVENT if windows else signal.SIGINT)
        output, errors = running.communicate(timeout=30)
        assert running.returncode == 0, (output, errors)
        assert "Traceback" not in output + errors
    finally:
        running.kill()

    after = status()["loop"]
    assert (after["alive"], after["snapshot"]["status"]) == (False, "stopped")
