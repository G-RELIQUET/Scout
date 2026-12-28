"""``scout start`` and ``scout stop``. The halves are small programs, or none at all."""

import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest

from scout import start
from scout.core.autostart import watcher
from scout.core.errors import AlreadyRunningError, StoreError
from scout.core.lock import FolderLock, is_held
from scout.core.paths import Home, prepare
from scout.start import Half

ENDS_WITH_THE_WATCHER = """
import signal, sys, time
from scout import start
signal.signal(signal.SIGTERM, lambda *_: sys.exit(7))
start.when_alone()
time.sleep(60)
"""
TAKES_ITS_TIME = ENDS_WITH_THE_WATCHER.replace("sys.exit(7)", "(time.sleep(1.5), sys.exit(7))")
STUBBORN = """
import signal, sys, time
from pathlib import Path
signal.signal(signal.SIGTERM, signal.SIG_IGN)
Path(sys.argv[1]).touch()
time.sleep(60)
"""


@pytest.fixture
def home(private_home) -> Home:
    home = Home(private_home)
    prepare(home)
    return home


@pytest.fixture
def said() -> list[str]:
    return []


@pytest.fixture
def half(home):
    """Makes halves, and leaves none behind."""
    made: list[Half] = []

    def make(*command: str, name: str = "run") -> Half:
        made.append(Half(name, home, home.lock, command or ("rien",)))
        return made[-1]

    yield make
    for one in made:
        if isinstance(one._process, subprocess.Popen):
            with suppress(OSError):
                one._process.kill()
            one.hang_up()
            one._process.wait()


@pytest.fixture
def up(home):
    """Both halves run, as far as anybody can tell."""
    with FolderLock(home.lock), FolderLock(home.dashboard_lock):
        yield


def python(code: str, *words: str) -> tuple[str, ...]:
    return (sys.executable, "-c", code, *words)


def until(true, why: str) -> None:
    end = time.monotonic() + 30
    while not true():
        assert time.monotonic() < end, why
        time.sleep(0.02)


@pytest.fixture
def watched(home) -> Iterator[Callable[..., threading.Thread]]:
    """The watcher in a thread. It ends with the test, even one that fails: ``pytest`` would wait
    for it for ever."""
    begun = []

    def begin(*halves: Half, **options: bool) -> threading.Thread:
        arrives = partial(start.watch, home, halves, **options)
        begun.append(threading.Thread(target=arrives, daemon=True))
        begun[-1].start()
        return begun[-1]

    yield begin
    home.go_on.unlink(missing_ok=True)
    for one in begun:
        one.join(20)


# --- scout start ------------------------------------------------------------------


def test_start_launches_the_watcher_then_opens_the_page(home, said, up):
    launched, answers = [], iter([False, False, True])
    start.start(
        home, said.append, reopen=lambda: next(answers), spawn=lambda *a: launched.append(a)
    )
    assert launched == [((*watcher(home), "--asked"), home)]
    assert "fermer cette fenêtre" in said[0]
    assert home.go_on.exists()


def test_start_only_opens_the_page_of_a_scout_that_runs(home, said, up):
    with FolderLock(home.watch_lock):
        start.start(home, said.append, reopen=lambda: True, spawn=pytest.fail)
    assert "Scout est en marche" in said[0]


def test_start_waits_for_the_search_too(home, said, monkeypatch):
    """« Scout est en marche » would be wrong: the page alone was there."""
    monkeypatch.setattr(start, "PATIENCE", 0.5)
    with FolderLock(home.dashboard_lock), pytest.raises(StoreError, match="scout stop"):
        start.start(home, said.append, reopen=lambda: True, spawn=lambda *_: None)
    assert said == []


def test_start_while_the_last_one_stops(home, said, up):
    lock, launched = FolderLock(home.watch_lock), []
    lock.__enter__()
    threading.Timer(1, lock.__exit__, (None, None, None)).start()
    reopen = lambda: bool(launched)  # noqa: E731
    start.start(home, said.append, reopen=reopen, spawn=lambda *_: launched.append(1))
    assert launched == [1]


@pytest.mark.parametrize(
    ("name", "subject"), [("run", "La recherche"), ("dashboard", "Le tableau de bord")]
)
def test_start_repeats_what_a_half_complains_about(home, said, name, subject):
    def spawn(*_: object) -> None:
        (home.logs / f"{name}.err").write_text("Le port 5757 est pris.\nChangez-le.\n", "utf-8")

    opened = []
    other = home.dashboard_lock if name == "run" else home.lock
    with FolderLock(other), pytest.raises(StoreError) as problem:
        start.start(home, said.append, reopen=lambda: opened.append(1) or False, spawn=spawn)
    assert str(problem.value) == f"{subject} ne démarre pas. Le port 5757 est pris. Changez-le."
    assert bool(opened) is (name == "run")  # the page tells more


def test_start_does_not_repeat_what_was_solved_since(home, said, monkeypatch):
    monkeypatch.setattr(start, "PATIENCE", 0.3)
    old = home.logs / "dashboard.err"
    old.write_text("Le port 5757 est pris.", "utf-8")
    os.utime(old, (1, 1))
    with pytest.raises(StoreError) as problem:
        start.start(home, said.append, reopen=lambda: False, spawn=lambda *_: None)
    assert "5757" not in str(problem.value)


def test_nobody_reads_a_traceback(home, said):
    def spawn(*_: object) -> None:
        (home.logs / "run.err").write_text("Traceback (most recent call last):\n  boom", "utf-8")

    with pytest.raises(StoreError) as problem:
        start.start(home, said.append, reopen=lambda: False, spawn=spawn)
    assert "Traceback" not in str(problem.value)
    assert str(home.logs) in str(problem.value)


def test_start_interrupted_takes_back_what_it_launched(home, said):
    def interrupted() -> bool:
        raise KeyboardInterrupt

    with FolderLock(home.lock), FolderLock(home.dashboard_lock):
        with pytest.raises(KeyboardInterrupt):
            start.start(home, said.append, reopen=interrupted, spawn=lambda *_: None)
        assert not home.go_on.exists()
        home.go_on.write_text("there before", "utf-8")
        with FolderLock(home.watch_lock), pytest.raises(KeyboardInterrupt):
            start.start(home, said.append, reopen=interrupted, spawn=pytest.fail)
        assert home.go_on.exists()  # that one was running already


@pytest.mark.skipif(sys.platform == "win32", reason="a folder can't be closed that way there")
def test_a_disk_that_takes_nothing(home, said):
    home.data.chmod(0o500)
    try:
        with pytest.raises(StoreError, match="plein"):
            start.start(home, said.append, reopen=lambda: True, spawn=pytest.fail)
    finally:
        home.data.chmod(0o700)


# --- scout stop -------------------------------------------------------------------


def test_nothing_to_stop(home, said):
    start.stop(home, said.append)
    assert said == ["Scout est arrêté. Pour le relancer : scout start"]


def test_stop_ends_the_watcher_and_its_halves(home, said, half, watched):
    one = half(*python(TAKES_ITS_TIME))
    watching = watched(one)
    until(lambda: one._process, "the half never started")
    time.sleep(1)
    process, before = one._process, time.monotonic()
    start.stop(home, said.append)
    assert process.poll() is not None  # « arrêté » is only said once it is true
    assert time.monotonic() - before < start.GOODBYE  # it was asked, not left to be killed
    watching.join(10)
    assert not watching.is_alive()
    assert "Scout est arrêté" in said[0]


def test_stop_before_the_watcher_has_arrived(home, said, half, watched):
    """Typed right after ``scout start``, or by Ctrl-C there."""
    start._ask_to_go_on(home)
    start.stop(home, said.append)
    one = half()
    watching = watched(one, asked=True)
    watching.join(10)
    assert not watching.is_alive()
    assert one._process is None


def test_stop_then_start_too_quick_for_the_watcher(home, half, monkeypatch, watched):
    """It sees a file at each look: another one, and it has to leave its place."""
    one = half(*python(ENDS_WITH_THE_WATCHER))
    watching = watched(one)
    until(lambda: one._process, "the half never started")
    home.go_on.write_text("another", "utf-8")
    watching.join(20)
    assert not watching.is_alive()
    assert home.go_on.read_text("utf-8") == "another"


@pytest.mark.parametrize("lock", ["lock", "dashboard_lock"])
def test_stop_does_not_touch_what_runs_in_a_window(home, said, lock):
    with FolderLock(getattr(home, lock)):
        start.stop(home, said.append)
    assert "Ctrl-C" in said[0]
    assert "arrêté" not in said[0]


def test_stop_says_so_when_the_watcher_goes_on(home, said, monkeypatch):
    monkeypatch.setattr(start, "PATIENCE", 0)
    with FolderLock(home.watch_lock), pytest.raises(StoreError, match="redémarrez"):
        start.stop(home, said.append)
    assert said == []


def test_stop_waits_longer_than_a_half_that_is_stuck():
    assert start.PATIENCE > start.GOODBYE + 2 * start.LAST_WORDS


# --- scout status -----------------------------------------------------------------


def test_status_repeats_what_a_half_complains_about(home):
    (home.logs / "dashboard.err").write_text("Le port 5757 est pris.", "utf-8")
    assert start.what_is_wrong(home) == []  # nothing watches: it is only an old story
    with FolderLock(home.watch_lock):
        assert start.what_is_wrong(home) == [
            "Le tableau de bord ne démarre pas. Le port 5757 est pris."
        ]
        with FolderLock(home.dashboard_lock):
            assert start.what_is_wrong(home) == []


# --- the watcher ------------------------------------------------------------------


def test_one_watcher_for_a_folder(home, half):
    with FolderLock(home.watch_lock), pytest.raises(AlreadyRunningError):
        start.watch(home, [half()])


def test_both_halves_are_the_commands_of_scout(home, monkeypatch):
    seen = []
    monkeypatch.setattr(Half, "look", lambda half: (seen.append(half), start._forget(home)))
    start.watch(home)
    assert [(half.name, half.lock) for half in seen] == [
        ("run", home.lock),
        ("dashboard", home.dashboard_lock),
    ]
    assert not is_held(home.watch_lock)


def test_start_wakes_a_half_that_rests(home, half, monkeypatch, watched):
    """After an hour of falls it is tried every quarter of an hour. The user waits in front."""
    monkeypatch.setattr(start, "RESTS", (3600,))
    one = half(*python("raise SystemExit(1)"))
    starts = []
    begin = Half._start
    monkeypatch.setattr(Half, "_start", lambda half: starts.append(1) or begin(half))
    watching = watched(one)
    until(lambda: one._falls, "it never fell")
    time.sleep(1)
    assert len(starts) == 1
    start._ask_to_go_on(home)
    until(lambda: len(starts) == 2, "it still rests")
    start._forget(home)
    watching.join(20)
    assert not watching.is_alive()


@pytest.mark.skipif(sys.platform == "win32", reason="an open folder can't be moved there")
def test_a_folder_that_was_moved_is_left_alone(home, half, watched):
    one = half("rien")
    watching = watched(one)
    until(lambda: one._not_before, "it never looked")
    home.data.rename(home.root / "ailleurs")
    watching.join(20)
    assert not watching.is_alive()
    assert not home.data.exists()  # and nothing is written where it was


@pytest.mark.skipif(sys.platform == "win32", reason="an open folder can't be moved there")
def test_a_folder_put_back_from_a_copy_is_left_to_the_next_start(home, half, watched):
    """It holds the same order to go on, and maybe the data of another watcher."""
    one = half("rien")
    watching = watched(one)
    until(lambda: one._not_before, "it never looked")
    shutil.copytree(home.data, home.root / "copie")
    home.data.rename(home.root / "ailleurs")
    (home.root / "copie").rename(home.data)
    watching.join(20)
    assert not watching.is_alive()


# --- one half ---------------------------------------------------------------------


@pytest.fixture
def clock(monkeypatch):
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(
        start, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=lambda seconds: None)
    )
    return clock


class Falls:
    """A process that has already ended."""

    stdin = None

    def __init__(self, code: int | None = 1) -> None:
        self.code = code

    def poll(self) -> int | None:
        return self.code


@pytest.fixture
def starts(monkeypatch, clock):
    """When a half was started, and what each start gives."""
    starts = SimpleNamespace(at=[], gives=Falls)

    def begin(half: Half):
        starts.at.append(clock.now)
        return starts.gives()

    monkeypatch.setattr(Half, "_start", begin)
    return starts


def test_a_half_that_keeps_falling_rests_longer_and_longer(half, clock, starts):
    one = half()
    for _ in range(4000):
        one.look()
        clock.now += 1
    waits = [round(b - a) for a, b in zip(starts.at, starts.at[1:], strict=False)]
    assert waits[:6] == [3, 11, 61, 301, 901, 901]  # one second to see that it fell


def test_the_falls_of_yesterday_are_forgotten(half, clock, starts):
    one = half()
    for _ in range(100):
        one.look()
        clock.now += 1
    starts.gives = lambda: Falls(None)
    clock.now += start.RESTS[-1]
    one.look()  # this one holds
    running = one._process
    clock.now += start.SETTLED + 1
    one.look()
    running.code, before = 1, clock.now
    starts.gives = Falls
    while starts.at[-1] < before:
        one.look()
        clock.now += 1
    assert starts.at[-1] - before <= start.RESTS[0] + 1


def test_a_half_in_a_window_of_the_user_is_theirs(home, half, clock, starts):
    one = half()
    with FolderLock(home.lock):
        one.look()
        clock.now += start.ELSEWHERE + 1
        one.look()
        assert starts.at == []
    clock.now += start.ELSEWHERE + 1
    one.look()
    assert len(starts.at) == 1


def test_a_half_that_cannot_start_does_not_stop_the_other(home, half, clock, caplog):
    one = half(str(home.root / "absent"))
    one.look()
    assert one._process is None
    assert "can't be started" in caplog.text
    caplog.clear()
    one.look()  # not again before a while
    assert caplog.text == ""


def test_a_half_works_on_the_same_data_with_the_same_code(home, half, tmp_path):
    told = tmp_path / "told.txt"
    code = """
import os, sys
from pathlib import Path
import scout
told = "|".join([os.environ["SCOUT_HOME"], str(Path(scout.__file__).parents[1]), os.getcwd()])
Path(sys.argv[1]).write_text(told, "utf-8")
"""
    one = half(*python(code, str(told)))
    one.look()
    assert one._process.wait(30) == 0
    where, scout, folder = told.read_text("utf-8").split("|")
    assert Path(where) == home.root
    assert Path(scout) == Path(start.__file__).parents[1]
    assert Path(folder).resolve() == home.empty.resolve()


def test_what_a_half_complains_about_is_kept(home, half):
    one = half(*python("raise SystemExit('Plus de place.')"))
    one.look()
    assert one._process.wait(30) == 1
    assert "Plus de place." in (home.logs / "run.err").read_text("utf-8")


def test_a_half_ends_when_the_watcher_lets_go(half):
    """Even if the watcher was killed: the computer closes the pipe for it."""
    one = half(*python(ENDS_WITH_THE_WATCHER))
    one.look()
    assert one._process.poll() is None
    one.hang_up()
    one._process.wait(30)


def test_a_half_ends_by_the_main_thread(half):
    """The other one can do nothing against a wait."""
    one = half(*python(ENDS_WITH_THE_WATCHER))
    one.look()
    time.sleep(1)  # it is asleep by now
    one.hang_up()
    assert one._process.wait(10) == 7


def test_a_half_that_ends_by_itself_does_not_crash(half, home):
    one = half(*python("from scout import start; start.when_alone(); raise SystemExit(3)"))
    one.look()
    assert one._process.wait(30) == 3
    assert (home.logs / "run.err").read_text("utf-8") == ""


def test_a_half_that_does_not_listen_is_killed(half, monkeypatch, tmp_path):
    monkeypatch.setattr(start, "GOODBYE", 0.3)
    monkeypatch.setattr(start, "LAST_WORDS", 0.3)
    ready = tmp_path / "ready"
    one = half(*python(STUBBORN, str(ready)))
    one.look()
    until(ready.exists, "it never started")
    start._end([one])
    assert one._process.wait(10) is not None


def test_scout_runs_without_its_logs(home, half):
    home.logs.rmdir()
    home.logs.touch()  # a file where a folder is needed
    one = half(*python("raise SystemExit(4)"))
    one.look()
    assert one._process.wait(30) == 4


def test_the_end_of_the_pipe_is_told_once():
    told = threading.Event()
    reading, writing = os.pipe()
    start.when_alone(told.set, reading)
    os.write(writing, b"never read")
    assert not told.wait(0.3)
    os.close(writing)
    assert told.wait(10)
    os.close(reading)
