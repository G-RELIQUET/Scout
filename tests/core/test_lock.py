"""One loop per data folder, for real: files, processes and a brutal end."""

import errno
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from scout.core import lock
from scout.core.errors import AlreadyRunningError, StoreError
from scout.core.lock import FolderLock, is_held

ROOT = Path(__file__).parents[2]

# Holds the lock, and starts another program the way Scout starts ``claude``.
HOLDER = """
import subprocess, sys
from pathlib import Path
from scout.core.lock import FolderLock

with FolderLock(Path(sys.argv[1])):
    child = [sys.executable, "-c", "import sys; print('ready', flush=True); sys.stdin.read()"]
    subprocess.run(child, stdin=sys.stdin, stdout=sys.stdout)
"""


@pytest.fixture
def path(tmp_path):
    return tmp_path / "scout.lock"


def test_a_second_loop_is_refused_at_once(path):
    with FolderLock(path):
        with pytest.raises(AlreadyRunningError, match="déjà en marche"), FolderLock(path):
            pass
        with pytest.raises(AlreadyRunningError), FolderLock(path):  # the refusal freed nothing
            pass


def test_the_lock_is_given_back(path):
    lock = FolderLock(path)
    with lock:
        pass
    with pytest.raises(KeyError), lock:
        raise KeyError
    with FolderLock(path):
        pass


def test_a_file_left_behind_means_nothing(path):
    path.write_text("left by a computer that lost power", encoding="utf-8")
    with FolderLock(path):
        pass


def test_a_killed_loop_frees_the_lock(path):
    holder = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(path)],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    with holder:
        assert holder.stdout.readline().split() == [b"ready"]
        with pytest.raises(AlreadyRunningError), FolderLock(path):
            pass
        holder.kill()
        holder.wait()
        take_soon(path)  # although the program it had started is still there


def take_soon(path):
    """Windows frees the locks of a dead process a moment later."""
    for _ in range(100):
        try:
            with FolderLock(path):
                return
        except AlreadyRunningError:
            time.sleep(0.02)
    pytest.fail("the lock outlived its process")


def test_a_folder_scout_cannot_use_is_explained(tmp_path):
    with (
        pytest.raises(StoreError, match="dossier"),
        FolderLock(tmp_path / "missing" / "scout.lock"),
    ):
        pass


def test_anyone_can_ask_whether_a_loop_runs(path):
    assert not is_held(path)
    assert not path.exists(), "asking must create nothing"
    with FolderLock(path):
        assert is_held(path)
        assert is_held(path)  # asking gave nothing back
    assert not is_held(path)
    with FolderLock(path):  # nor kept anything
        pass


def test_a_lock_nobody_can_read_is_no_answer(path):
    path.mkdir()
    with pytest.raises(StoreError, match="dossier"):
        is_held(path)


def test_a_disk_without_locks_is_not_a_loop_that_runs(path, monkeypatch):
    """Some shared folders: Scout can't tell, so it neither starts nor claims anything."""
    path.touch()

    def refuses(_):
        raise OSError(errno.ENOLCK, "no locks available")

    monkeypatch.setattr(lock, "_take", refuses)
    with pytest.raises(StoreError, match="disque de cet ordinateur"):
        is_held(path)
    with pytest.raises(StoreError, match="disque de cet ordinateur"), FolderLock(path):
        pass


def test_a_question_does_not_prevent_a_start(path):
    """Someone asks at the very moment Scout starts: one refusal proves nothing."""
    path.touch()
    with path.open("rb") as file:
        lock._take(file)
        letting_go = threading.Timer(0.05, lock._give_back, [file])
        letting_go.start()
        with FolderLock(path):
            letting_go.join()


@pytest.mark.skipif(sys.platform == "win32", reason="refused there while a file is open")
def test_a_folder_that_moves_is_noticed(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    loop_lock = FolderLock(data / "scout.lock")
    with loop_lock:
        assert loop_lock.is_in_place()
        moved = data.rename(tmp_path / "elsewhere")
        assert not loop_lock.is_in_place()
        data.mkdir()
        (data / "scout.lock").touch()  # another one took its place
        assert not loop_lock.is_in_place()
        (data / "scout.lock").unlink()
        data.rmdir()
        moved.rename(data)
        assert loop_lock.is_in_place()


@pytest.mark.skipif(sys.platform == "win32", reason="refused there while a file is open")
def test_a_disk_that_does_not_answer_is_not_a_folder_that_moved(path, monkeypatch):
    loop_lock = FolderLock(path)
    with loop_lock:

        def fails(_):
            raise OSError("the disk is waking up")

        monkeypatch.setattr(Path, "stat", fails)
        assert loop_lock.is_in_place()
