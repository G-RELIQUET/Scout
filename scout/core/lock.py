"""One loop per data folder, and one dashboard. Each has its own file."""

import os
import sys
import time
from contextlib import suppress
from pathlib import Path
from types import TracebackType
from typing import IO, Self

from scout.core.errors import AlreadyRunningError, StoreError

if sys.platform == "win32":
    import msvcrt

    def _take(file: IO[bytes]) -> None:
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)

    def _give_back(file: IO[bytes]) -> None:
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _take(file: IO[bytes]) -> None:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _give_back(file: IO[bytes]) -> None:
        fcntl.flock(file, fcntl.LOCK_UN)


_HELD = (BlockingIOError, PermissionError)  # the second one is how Windows says it


def is_held(path: Path) -> bool:
    """Whether a loop, or a dashboard, works on this data folder at the moment. Creates nothing.

    More reliable than its last sign of life: a loop that can no longer save
    anything still holds its lock. ``StoreError`` when nobody can tell.
    """
    try:
        file = path.open("rb")
    except FileNotFoundError:
        return False
    except OSError as error:
        raise _unusable(path) from error
    with file:
        try:
            _take(file)
        except _HELD:
            return True
        except OSError as error:
            raise _unusable(path) from error
        _give_back(file)
    return False


def _take_soon(file: IO[bytes]) -> None:
    """``is_held`` takes it for an instant: one refusal proves nothing."""
    for _ in range(4):
        with suppress(*_HELD):
            return _take(file)
        time.sleep(0.05)
    return _take(file)


def _unusable(path: Path) -> StoreError:
    return StoreError(
        f"Scout ne peut pas utiliser son dossier « {path.parent} ». Vérifiez qu'il se trouve"
        " sur le disque de cet ordinateur et que vous avez le droit d'y écrire."
    )


class FolderLock:
    """Held for as long as the loop, or the dashboard, runs.

    A lock of the operating system on an open file, not the mere presence of a
    file: it goes away with the process, even killed or after a power cut.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._file: IO[bytes] | None = None

    def __enter__(self) -> Self:
        """``AlreadyRunningError`` within a second when another one holds it."""
        try:
            file = self._path.open("ab")
        except OSError as error:
            raise _unusable(self._path) from error
        try:
            _take_soon(file)
        except OSError as error:
            file.close()
            if isinstance(error, _HELD):
                raise AlreadyRunningError(
                    "Scout est déjà en marche sur cet ordinateur : inutile de le lancer deux fois."
                    " Pour savoir où il en est, tapez « scout status »."
                ) from error
            raise _unusable(self._path) from error
        self._file = file
        return self

    def is_in_place(self) -> bool:
        """False once the data folder has been moved, deleted or replaced.

        A loop that went on would then write nowhere, or into the data of another
        loop. In doubt, as when a disk takes time to wake up, the answer is True.
        """
        if self._file is None or sys.platform == "win32":  # it refuses to move an open file
            return True
        try:
            return os.path.samestat(os.fstat(self._file.fileno()), self._path.stat())
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError:
            return True

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        file, self._file = self._file, None
        if file is not None:
            with file:
                _give_back(file)
