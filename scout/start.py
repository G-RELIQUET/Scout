"""``scout start`` and ``scout stop``: both halves at once, without a window to keep open.

A watcher runs in the background and holds ``home.watch_lock``. It starts ``scout run`` and
``scout dashboard``, each in its own process, and starts again the one that falls. They never
outlive it: each one reads a pipe that the watcher holds, and stops when that pipe closes, even
if the watcher was killed.

A file, ``home.go_on``, says that Scout has to run. ``scout start`` writes it, or touches it to
have a half that rests tried again at once. ``scout stop`` deletes it, which a full disk never
prevents, and which a watcher still on its way finds when it arrives.
"""

import logging
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

from scout.core.autostart import watcher
from scout.core.errors import ScoutError, StoreError
from scout.core.lock import FolderLock, is_held
from scout.core.paths import Home

log = logging.getLogger(__name__)

GOODBYE = 20  # seconds for the halves to end by themselves: one may be in the middle of a page
LAST_WORDS = 5  # seconds more, once they were told to, before they are killed
PATIENCE = 45  # seconds, for Scout to start or to stop: longer than a half that is stuck
RESTS = (2, 10, 60, 300, 900)  # seconds before starting again a half that keeps falling
SETTLED = 600  # seconds alive, after which its past falls are forgotten
ELSEWHERE = 10  # seconds between two looks at a half that runs in a window of the user
STOP = signal.SIGINT if sys.platform == "win32" else signal.SIGTERM
"""What a half receives once it is alone. On Windows, Python only wakes a program that sleeps for
the signal of Ctrl-C: any other one waits for the end of the sleep."""

_NAMES = {"run": "La recherche", "dashboard": "Le tableau de bord"}
_APART = (
    {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    if sys.platform == "win32"
    else {"start_new_session": True}
)
"""Ctrl-C, or closing the terminal, says nothing to a process started this way."""


def start(
    home: Home,
    say: Callable[[str], object],
    *,
    reopen: Callable[[], bool],
    spawn: Callable[[Sequence[str], Home], object] | None = None,
) -> None:
    """Make sure that Scout runs in the background, then open its page.

    ``reopen`` opens the page of a dashboard that answers, and says False as long as none
    does. Already running: only the page is opened again. ``StoreError`` when a half does not
    start, with what it complains about. Interrupted: what was launched stops.
    """
    since = _ask_to_go_on(home)
    launched = False
    try:
        for _ in _instants(PATIENCE):
            if not launched and not is_held(home.watch_lock):  # perhaps the last one was stopping
                (spawn or _in_background)((*watcher(home), "--asked"), home)
                launched = True
            missing = [name for name, lock in _halves(home) if not is_held(lock)]
            if not missing and reopen():
                say(
                    "Scout est en marche. Vous pouvez fermer cette fenêtre : il continue tout"
                    " seul. Pour l'arrêter : scout stop"
                )
                return
            if why := [one for name in missing if (one := _complaint(home, name, since))]:
                if "dashboard" not in missing:
                    reopen()
                raise StoreError(" ".join(why))
    except KeyboardInterrupt:
        if launched:
            _forget(home)
        raise
    raise StoreError(
        "Scout n'a pas pu démarrer en entier. Tapez « scout stop », puis « scout start ». Si cela"
        f" continue, montrez le dossier « {home.logs} » à la personne qui vous aide."
    )


def stop(home: Home, say: Callable[[str], object]) -> None:
    """Ask the watcher to end, and wait for it. Nothing to stop is a success.

    What the user runs in a window of their own, ``scout run`` or ``scout dashboard``, is not
    touched: they are told to press Ctrl-C there.
    """
    _forget(home)
    if all(is_held(home.watch_lock) for _ in _instants(PATIENCE)):
        raise StoreError(
            "Scout ne s'est pas arrêté. Attendez une minute, puis réessayez. Si cela continue,"
            " redémarrez l'ordinateur."
        )
    # The halves of a watcher that was killed take a moment to notice.
    if all(any(is_held(lock) for _, lock in _halves(home)) for _ in _instants(3)):
        say("Scout tourne encore dans une autre fenêtre. Pour l'arrêter, faites-y Ctrl-C.")
    else:
        say("Scout est arrêté. Pour le relancer : scout start")


def what_is_wrong(home: Home) -> list[str]:
    """Why a half that the watcher keeps starting does not hold. Empty when nothing watches."""
    if not is_held(home.watch_lock):
        return []
    found = (_complaint(home, name) for name, lock in _halves(home) if not is_held(lock))
    return [one for one in found if one]


def watch(home: Home, halves: "Sequence[Half] | None" = None, *, asked: bool = False) -> None:
    """In the background, until ``scout stop``, a stop signal or the end of the session.

    ``asked``: ``scout start`` launched it, and may have been taken back since. Else it was the
    computer. ``AlreadyRunningError`` when another one watches this folder.
    """
    lock = FolderLock(home.watch_lock)
    with lock:
        if not asked:
            _ask_to_go_on(home)
        first = last = _Order.read(home)
        halves = halves or [Half(name, home, held) for name, held in _halves(home)]
        log.info("Watching over both halves")
        try:
            while last and last.name == first.name and lock.is_in_place():
                for half in halves:
                    half.look()
                time.sleep(0.5)
                before, last = last, _Order.read(home)
                if last != before:
                    for half in halves:
                        half.wake()
        finally:
            _end(halves)


@dataclass(frozen=True, slots=True)
class _Order:
    """What ``home.go_on`` says. Another name: Scout was stopped, then started again since."""

    name: str
    at: int  # when it was last asked, by the clock of the disk

    @classmethod
    def read(cls, home: Home) -> "_Order | None":
        """None once Scout was told to stop. A disk that hesitates says nothing of the kind."""
        for _ in _instants(PATIENCE):
            try:
                return cls(home.go_on.read_text("utf-8"), home.go_on.stat().st_mtime_ns)
            except (FileNotFoundError, NotADirectoryError):
                return None
            except OSError:
                log.warning("The order to go on can't be read", exc_info=True)
        return None


def _ask_to_go_on(home: Home) -> int:
    """Returns when, by the clock of the disk."""
    try:
        try:
            os.utime(home.go_on)
        except FileNotFoundError:
            home.go_on.write_text(secrets.token_hex(8), "utf-8")
        return home.go_on.stat().st_mtime_ns
    except OSError as error:
        raise StoreError(
            f"Scout ne peut rien écrire dans son dossier « {home.data} ». Le disque est"
            " peut-être plein : faites de la place, puis réessayez."
        ) from error


def _forget(home: Home) -> None:
    refused: OSError | None = None
    for _ in _instants(2):  # Windows refuses while the watcher reads it
        try:
            home.go_on.unlink(missing_ok=True)
            return
        except OSError as error:
            refused = error
    raise StoreError(
        f"Scout ne peut pas s'arrêter : son dossier « {home.data} » ne se laisse pas modifier."
        " Vérifiez que vous avez le droit d'y écrire, ou redémarrez l'ordinateur."
    ) from refused


def _halves(home: Home) -> tuple[tuple[str, Path], ...]:
    """The two commands, and the lock that each one holds while it runs."""
    return ("run", home.lock), ("dashboard", home.dashboard_lock)


def _complaint(home: Home, name: str, since: int = 0) -> str | None:
    """The last words of a half that has stopped, in French. What is not written for the user is
    left to the log."""
    try:
        file = home.logs / f"{name}.err"
        words = file.read_text("utf-8", errors="replace").strip()
        if not words or file.stat().st_mtime_ns < since:
            return None
    except OSError:
        return None
    if "Traceback" in words or "Fatal Python" in words:
        words = f"Montrez le dossier « {home.logs} » à la personne qui vous aide."
    return f"{_NAMES[name]} ne démarre pas. {' '.join(words.split())}"


@dataclass
class Half:
    """One command of Scout, started again when it falls."""

    name: str
    home: Home
    lock: Path
    command: Sequence[str] | None = None  # for the tests
    _process: subprocess.Popen[bytes] | None = field(default=None, init=False)
    _falls: int = field(default=0, init=False)
    _since: float = field(default=0, init=False)
    _not_before: float = field(default=0, init=False)

    def look(self) -> None:
        """Called twice a second."""
        now = time.monotonic()
        if self._process is not None:
            code = self._process.poll()
            if code is None:
                if now - self._since > SETTLED:
                    self._falls = 0
                return
            self.hang_up()
            self._process = None
            rest = RESTS[min(self._falls, len(RESTS) - 1)]
            self._falls += 1
            self._not_before = now + rest
            log.warning("« %s » ended with code %s, next try in %s s", self.name, code, rest)
        if now < self._not_before:
            return
        try:
            if is_held(self.lock):  # in a window of the user: theirs, until they close it
                self._not_before = now + ELSEWHERE
                return
            self._process = self._start()
            self._since = now
        except (OSError, ScoutError):
            log.exception("« %s » can't be started", self.name)
            self._not_before = now + RESTS[-1]

    def wake(self) -> None:
        """The user has just asked for Scout: no rest, whatever happened before."""
        self._falls, self._not_before = 0, 0

    def _start(self) -> subprocess.Popen[bytes]:
        complaints = self._open_complaints()
        try:
            return subprocess.Popen(  # noqa: S603 - our own command
                self.command or (sys.executable, "-P", "-m", "scout", self.name, "--watched"),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,  # the dashboard writes its ticket there
                stderr=complaints or subprocess.DEVNULL,
                cwd=self.home.empty,
                env=_environment(self.home),
                **_APART,
            )
        finally:
            if complaints:
                complaints.close()

    def _open_complaints(self) -> IO[bytes] | None:
        """What it says before it falls. Scout runs without its logs."""
        try:
            return (self.home.logs / f"{self.name}.err").open("wb")
        except OSError:
            log.warning("The complaints of « %s » can't be kept", self.name, exc_info=True)
            return None

    def hang_up(self) -> None:
        """It ends by itself, cleanly: see ``when_alone``."""
        if self._process and self._process.stdin:
            with suppress(OSError):
                self._process.stdin.close()

    def has_ended(self, within: float) -> bool:
        if self._process is None:
            return True
        with suppress(subprocess.TimeoutExpired):
            self._process.wait(max(within, 0))
        return self._process.returncode is not None

    def push(self, *, hard: bool) -> None:
        log.warning("« %s » does not end by itself", self.name)
        if self._process:
            (self._process.kill if hard else self._process.terminate)()


def _end(halves: Sequence[Half]) -> None:
    """Both at the same time: kindly, then less and less."""
    for half in halves:
        half.hang_up()
    for seconds, hard in ((GOODBYE, False), (LAST_WORDS, True)):
        end = time.monotonic() + seconds
        for half in [one for one in halves if not one.has_ended(end - time.monotonic())]:
            half.push(hard=hard)
    for half in halves:
        half.has_ended(LAST_WORDS)


def when_alone(end: Callable[[], object] | None = None, pipe: int = 0) -> None:
    """In a half: call ``end`` once the watcher has closed the pipe, or has died.

    By default, the half receives ``STOP``, and ends cleanly.
    The pipe is read below Python's own files: a thread that waits in one of those makes Python
    crash when the half ends by itself.
    """
    end = end or _ask_to_stop

    def listen() -> None:
        with suppress(OSError):
            while os.read(pipe, 4096):
                pass
        end()

    threading.Thread(target=listen, daemon=True, name="watcher").start()


def _ask_to_stop() -> None:
    if sys.platform == "win32":
        signal.raise_signal(STOP)
    else:  # the main thread, or its wait would go on
        signal.pthread_kill(threading.main_thread().ident, STOP)


def _in_background(command: Sequence[str], home: Home) -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # noqa: S603 - our own command
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=home.empty,  # not the folder of the terminal: it could not be deleted any more
        close_fds=True,
        **_APART,
    )


def _environment(home: Home) -> dict[str, str]:
    """The same Scout, on the same data. A checkout is not installed: its code has to be shown."""
    found = dict(os.environ) | {"SCOUT_HOME": str(home.root), "PYTHONIOENCODING": "utf-8"}
    code = Path(__file__).parents[1]
    if code.name not in ("site-packages", "dist-packages"):
        found["PYTHONPATH"] = os.pathsep.join(filter(None, [str(code), found.get("PYTHONPATH")]))
    return found


def _instants(seconds: float) -> Iterator[None]:
    """One now, then four a second."""
    end = time.monotonic() + seconds
    while True:
        yield
        if time.monotonic() > end:
            return
        time.sleep(0.25)
