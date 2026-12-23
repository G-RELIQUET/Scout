"""One loop per data folder."""

import sys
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


class LoopLock:
    """Held for as long as the loop runs.

    A lock of the operating system on an open file, not the mere presence of a
    file: it goes away with the process, even killed or after a power cut.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._file: IO[bytes] | None = None

    def __enter__(self) -> Self:
        """``AlreadyRunningError`` at once when another loop holds it."""
        try:
            file = self._path.open("ab")
        except OSError as error:
            raise self._unusable() from error
        try:
            _take(file)
        except OSError as error:
            file.close()
            if isinstance(error, _HELD):
                raise AlreadyRunningError(
                    "Scout est déjà en marche sur cet ordinateur : inutile de le lancer deux fois."
                    " Pour savoir où il en est, tapez « scout status »."
                ) from error
            raise self._unusable() from error
        self._file = file
        return self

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

    def _unusable(self) -> StoreError:
        return StoreError(
            f"Scout ne peut pas utiliser son dossier « {self._path.parent} ». Vérifiez qu'il se"
            " trouve sur le disque de cet ordinateur et que vous avez le droit d'y écrire."
        )
