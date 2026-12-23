"""One loop per data folder, for real: files, processes and a brutal end."""

import subprocess
import sys
import time
from pathlib import Path

import pytest

from scout.core.errors import AlreadyRunningError, StoreError
from scout.search.lock import LoopLock

ROOT = Path(__file__).parents[2]

# Holds the lock, and starts another program the way Scout starts ``claude``.
HOLDER = """
import subprocess, sys
from pathlib import Path
from scout.search.lock import LoopLock

with LoopLock(Path(sys.argv[1])):
    child = [sys.executable, "-c", "import sys; print('ready', flush=True); sys.stdin.read()"]
    subprocess.run(child, stdin=sys.stdin, stdout=sys.stdout)
"""


@pytest.fixture
def path(tmp_path):
    return tmp_path / "scout.lock"


def test_a_second_loop_is_refused_at_once(path):
    with LoopLock(path):
        with pytest.raises(AlreadyRunningError, match="déjà en marche"), LoopLock(path):
            pass
        with pytest.raises(AlreadyRunningError), LoopLock(path):  # the refusal freed nothing
            pass


def test_the_lock_is_given_back(path):
    lock = LoopLock(path)
    with lock:
        pass
    with pytest.raises(KeyError), lock:
        raise KeyError
    with LoopLock(path):
        pass


def test_a_file_left_behind_means_nothing(path):
    path.write_text("left by a computer that lost power", encoding="utf-8")
    with LoopLock(path):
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
        with pytest.raises(AlreadyRunningError), LoopLock(path):
            pass
        holder.kill()
        holder.wait()
        take_soon(path)  # although the program it had started is still there


def take_soon(path):
    """Windows frees the locks of a dead process a moment later."""
    for _ in range(100):
        try:
            with LoopLock(path):
                return
        except AlreadyRunningError:
            time.sleep(0.02)
    pytest.fail("the lock outlived its process")


def test_a_folder_scout_cannot_use_is_explained(tmp_path):
    with pytest.raises(StoreError, match="dossier"), LoopLock(tmp_path / "missing" / "scout.lock"):
        pass
