"""The loop as a whole: real database, real guard, real loop, real program.

Only ``claude`` is a stand-in and, in the first half, the clock. Without a search, the
program asks nothing of any site.
"""

import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from scout import start
from scout.brain.guard import Guard
from scout.brain.runtime import Account
from scout.core.autostart import watcher
from scout.core.clock import from_text, to_text
from scout.core.lock import is_held
from scout.core.paths import Home, prepare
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
from tests.brain.fake_claude import OFFLINE, PRIVATE, FakeClaude, usage_output, usage_report
from tests.fakes import START, FakeClock

MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)
RESET = START + 3 * HOUR


class StandInClaude:
    """Says what the real command says, with the percentages of the test."""

    session, week, offline = 10, 6, False

    async def account(self) -> Account:
        return Account(signed_in=True, plan="max")

    async def usage(self) -> dict:
        if self.offline:
            return OFFLINE
        return usage_report(session=self.session, week=self.week, session_reset=RESET)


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


@pytest.mark.parametrize("offline", [False, True])
@pytest.mark.parametrize(
    ("session", "week", "reason"),
    [(80, 6, PauseReason.FIVE_HOUR_LIMIT), (10, 80, PauseReason.WEEKLY_LIMIT)],
)
def test_at_80_percent_everything_stops_then_resumes(store, session, week, reason, offline):
    async def script(clock: FakeClock, claude: StandInClaude) -> None:
        await clock.advance(HOUR)
        claude.session, claude.week = session, week
        await clock.advance(20 * MINUTE)
        paused = state(store)
        assert (paused.status, paused.pause_reason) == (LoopStatus.PAUSED, reason)
        assert paused.is_alive(clock.now())

        # Neither the user, the hour of the next pass nor a dead network lifts the stop.
        claude.offline = offline
        request = store.controls.ask(ControlKind.RUN_NOW, clock.now())
        store.controls.ask(ControlKind.RESUME, clock.now())
        await clock.advance(90 * MINUTE)
        assert state(store).status is LoopStatus.PAUSED
        assert bool(state(store).brain_problem) is offline
        assert starts(store) == [timedelta()]
        assert store.controls.waiting() == []
        assert store.controls.get(request).answer

        claude.session, claude.week, claude.offline = 3, 6, False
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

PROGRAM = """
import os, sys
from functools import partialmethod

import tests.conftest  # no network and no real claude in this process either
from scout import cli
from scout.brain.runtime import Claude
from tests.brain.fake_claude import COMMAND

if "FAKE_CLAUDE" in os.environ:
    Claude.__init__ = partialmethod(Claude.__init__, command=COMMAND)
sys.exit(cli.main(sys.argv[1:]))
"""

QUICK = """
from datetime import timedelta
from scout.search import loop

loop.TICK = timedelta(seconds=0.1)
"""

DEAF = """
import asyncio
from contextlib import suppress
from datetime import timedelta
from scout.search import loop, service

async def deaf():
    while True:
        with suppress(asyncio.CancelledError):
            await asyncio.sleep(3600)

hour = timedelta(hours=1)
task = loop.Task(name="sites", label="Sourde", every=hour, at_most=hour, run=deaf)
service.tasks = lambda *_, **__: [task]
loop.STOP_WITHIN = timedelta(seconds=0.2)
"""

STUCK = """
import time
from datetime import timedelta
from scout.search import loop, service

async def stuck():
    time.sleep(60)

hour = timedelta(hours=1)
task = loop.Task(name="bloquée", label="Bloquée", every=hour, at_most=hour, run=stuck)
service.tasks = lambda *_, **__: [task]
"""

NOHUP = """
import signal
signal.signal(signal.SIGHUP, signal.SIG_IGN)
"""

WINDOWS = sys.platform == "win32"


@pytest.fixture
def fake(tmp_path, monkeypatch) -> FakeClaude:
    """The program finds this ``claude``. Without it, it finds none."""
    fake = FakeClaude(tmp_path / "fake")
    monkeypatch.setenv("FAKE_CLAUDE", str(fake.folder))
    return fake


def scout(*arguments: str, first: str = "") -> subprocess.Popen:
    """The program, in a process of its own. ``first`` is what to change in it."""
    return subprocess.Popen(
        [sys.executable, "-c", first + PROGRAM, *arguments],
        cwd=Path(__file__).parents[1],
        env={**os.environ, "PYTHONUTF8": "1"},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        # There, only a group of its own can be told to stop.
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0,
    )


def status() -> dict:
    process = scout("status", "--json")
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


def news(now: dict) -> dict:
    """What the running loop says of itself. Empty as long as it has said nothing."""
    return (now["loop"]["alive"] and now["loop"]["snapshot"]) or {}


def stop(process: subprocess.Popen, how: str = "SIGINT") -> str:
    """Ctrl-C, or worse. A clean end has nothing to complain about."""
    process.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signal.Signals[how])
    output, errors = process.communicate(timeout=30)
    assert (process.returncode, errors) == (0, "")
    first, where, last = output.splitlines()
    assert "scout dashboard" in where
    assert last == "Scout est arrêté."
    return first


@pytest.mark.parametrize("how", ["SIGINT"] if WINDOWS else ["SIGINT", "SIGTERM", "SIGHUP"])
def test_the_real_program_from_start_to_stop(private_home, how):
    before = status()
    assert before["loop"] == {"alive": False, "snapshot": None}
    assert before["claude"]["found"] is False
    assert not private_home.exists(), "looking at the status must create nothing"

    running = scout("run")
    second = None
    try:
        now = wait_until(running, news)
        assert now["loop"]["snapshot"]["status"] == "running"
        assert now["permission"] == "no_claude"
        assert now["problems"]

        second = scout("run")
        output, message = second.communicate(timeout=30)
        assert (second.returncode, output) == (1, "")
        assert message.startswith("Scout est déjà en marche")

        assert stop(running, how).startswith("Scout est en marche tant que cette fenêtre")
    finally:
        running.kill()
        if second:
            second.kill()

    after = status()["loop"]
    assert (after["alive"], after["snapshot"]["status"]) == (False, "stopped")


def test_the_real_program_obeys_its_settings_and_the_gauge(private_home, fake):
    (private_home / "data" / "empty").mkdir(parents=True)  # their names are compared later
    settings = "search:\n  interval_minutes: 45\nclaude:\n  five_hour_max_percent: 30\n"
    (private_home / "scout.yaml").write_text(settings, encoding="utf-8")
    reset = datetime.now(UTC) + 2 * HOUR

    running = scout("run")
    try:
        now = wait_until(running, lambda now: any(run["outcome"] for run in now["last_runs"]))
        ((outcome, began),) = [(run["outcome"], run["started_at"]) for run in now["last_runs"]]
        assert outcome == "done"
        assert from_text(now["loop"]["snapshot"]["next_pass_at"]) == from_text(began) + 45 * MINUTE
        assert now["limits"]["five_hour_max_percent"] == 30
        assert now["loop"]["snapshot"]["settings"]["claude"]["five_hour_max_percent"] == 30
        assert (now["permission"], now["gauge"]["five_hour"]["percent"]) == ("go", 10)
        assert now["problems"] == []
        stop(running)
    finally:
        running.kill()

    fake.prints("usage", usage_output(usage_report(session=30, session_reset=reset)))
    running = scout("run")
    try:
        now = wait_until(running, lambda now: news(now).get("status") == "paused")
        assert now["loop"]["snapshot"]["pause_reason"] == "five_hour_limit"
        assert now["loop"]["snapshot"]["resume_at"] == to_text(reset)
        assert now["permission"] == "stop"
        stop(running)
    finally:
        running.kill()

    assert len(status()["last_runs"]) == 1
    empty = (private_home / "data" / "empty").resolve()
    assert {(run["folder"], *run["files"]) for run in fake.received("usage")} == {(str(empty),)}
    written = [file for file in private_home.rglob("*") if file.is_file()]
    assert private_home / "data" / "logs" / "scout.log" in written
    assert not [file for file in written if PRIVATE.encode() in file.read_bytes()]


@pytest.mark.skipif(WINDOWS, reason="refused there while Scout runs")
def test_the_real_program_stops_when_its_folder_moves(private_home):
    running = scout("run", first=QUICK)
    try:
        wait_until(running, news)
        moved = (private_home / "data").rename(private_home / "ailleurs")
        _, message = running.communicate(timeout=30)
    finally:
        running.kill()
    assert running.returncode == 1
    assert message.startswith(f"Le dossier de Scout « {private_home / 'data'} » a été déplacé")
    assert not (private_home / "data").exists(), "nothing is written in its place"
    moved.rename(private_home / "data")
    assert status()["loop"]["alive"] is False


@pytest.mark.skipif(WINDOWS, reason="only Ctrl-C stops it there, in a window that is open")
def test_the_real_program_ends_well_when_nobody_reads_it_any_more():
    with scout("run") as running:
        try:
            wait_until(running, news)
            running.stdout.close()
            running.send_signal(signal.SIGHUP)
            assert running.stderr.read() == ""
            assert running.wait(timeout=30) == 0
        finally:
            running.kill()
    assert status()["loop"]["snapshot"]["status"] == "stopped"


@pytest.mark.skipif(WINDOWS, reason="there is no such signal there")
def test_the_real_program_outlives_its_terminal_when_told_to():
    running = scout("run", first=QUICK + NOHUP)
    try:
        before = news(wait_until(running, news))["heartbeat_at"]
        running.send_signal(signal.SIGHUP)
        wait_until(running, lambda now: news(now)["heartbeat_at"] > before)
        stop(running, "SIGTERM")
    finally:
        running.kill()


@pytest.mark.skipif(WINDOWS, reason="a console sends it another way")
def test_a_second_ctrl_c_ends_a_program_that_is_stuck():
    with scout("run", first=STUCK) as running:
        try:
            wait_until(running, lambda now: news(now).get("working_on"))
            give_up = time.monotonic() + 20
            while running.poll() is None and time.monotonic() < give_up:
                running.send_signal(signal.SIGINT)
                time.sleep(0.2)
            assert running.poll() == -signal.SIGINT
        finally:
            running.kill()


def test_a_task_deaf_to_its_cancellation_does_not_hold_the_program():
    running = scout("run", first=DEAF)
    try:
        wait_until(running, lambda now: news(now).get("working_on"))
        stop(running)
    finally:
        running.kill()
    assert [run["outcome"] for run in status()["last_runs"]] == ["interrupted"]


# Both halves, by ``scout start``


NO_BROWSER = """
from scout.dashboard import app
app._open = lambda address, *_: print(address)
"""


@pytest.fixture
def in_the_background(private_home, free_port):
    """A folder with its own port. Whatever happens, nothing is left running."""
    home = Home(private_home)
    home.root.mkdir()
    home.settings_file.write_text(f"dashboard:\n  port: {free_port}\n", "utf-8")
    yield home
    start.stop(home, print)
    assert not any(map(is_held, (home.watch_lock, home.lock, home.dashboard_lock)))


@pytest.fixture
def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as server:
        return server.getsockname()[1]


def told(process: subprocess.Popen) -> str:
    output, errors = process.communicate(timeout=60)
    assert (process.returncode, errors) == (0, "")
    return output


def test_start_then_stop(in_the_background, free_port):
    home = in_the_background
    address, sentence = told(scout("start", first=NO_BROWSER)).splitlines()
    assert address.startswith(f"http://127.0.0.1:{free_port}/#ticket=")
    assert "vous pouvez fermer cette fenêtre" in sentence.lower()
    with socket.create_connection(("127.0.0.1", free_port), timeout=5):
        pass
    wait_until_running = time.monotonic() + 30
    while not status()["loop"]["alive"]:
        assert time.monotonic() < wait_until_running
    again, _ = told(scout("start", first=NO_BROWSER)).splitlines()
    assert again != address  # the same Scout, and a ticket that was never used

    assert "Scout est arrêté" in told(scout("stop"))
    assert not any(map(is_held, (home.watch_lock, home.lock, home.dashboard_lock)))
    logs = {file.name: file.read_text("utf-8") for file in home.logs.iterdir()}
    assert {"start.log", "scout.log", "dashboard.log"} <= logs.keys()
    assert "does not end by itself" not in logs["start.log"]  # asked, and never killed
    assert status()["loop"]["snapshot"]["status"] == "stopped"
    assert "ticket=" not in "".join(logs.values())
    assert logs["run.err"] + logs["dashboard.err"] == ""
    assert Store.open(home.database).requests.latest(1) == []  # nobody was asked anything


def test_a_port_already_taken_is_said_at_once(in_the_background, free_port):
    with socket.create_server(("127.0.0.1", free_port)):
        process = scout("start", first=NO_BROWSER)
        output, errors = process.communicate(timeout=60)
    assert (process.returncode, output) == (1, "")
    assert errors.startswith("Le tableau de bord ne démarre pas. ")
    assert str(free_port) in errors
    # The port is free again: nobody has to wait for the next try.
    assert "en marche" in told(scout("start", first=NO_BROWSER))


@pytest.mark.skipif(WINDOWS, reason="the end of a session is told in another way there")
def test_the_end_of_the_session_ends_everything(in_the_background, tmp_path):
    """As the computer starts it: from another folder, and with next to no variables."""
    home = in_the_background
    prepare(home)
    bare = {"HOME": str(tmp_path), "SCOUT_CLAUDE_PATH": os.environ["SCOUT_CLAUDE_PATH"]}
    process = subprocess.Popen(watcher(home), cwd=tmp_path, env=bare)
    deadline = time.monotonic() + 40
    while not (is_held(home.lock) and is_held(home.dashboard_lock)):
        assert process.poll() is None
        assert time.monotonic() < deadline
        time.sleep(0.1)
    process.terminate()
    assert process.wait(40) == 0
    assert not any(map(is_held, (home.watch_lock, home.lock, home.dashboard_lock)))


@pytest.mark.skipif(WINDOWS, reason="no sessions there")
def test_the_watcher_is_tied_neither_to_the_terminal_nor_to_its_folder(private_home, tmp_path):
    home, written = Home(private_home), tmp_path / "written"
    prepare(home)
    code = (
        "import os, sys; from pathlib import Path;"
        "Path(sys.argv[1]).write_text(f'{os.getsid(0)} {os.getcwd()}', 'utf-8')"
    )
    assert start._in_background((sys.executable, "-c", code, str(written)), home).wait(20) == 0
    session, folder = written.read_text("utf-8").split(" ", 1)
    assert int(session) != os.getsid(0)
    assert Path(folder).samefile(home.empty)
