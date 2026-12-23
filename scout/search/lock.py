"""One loop per data folder."""

from pathlib import Path
from types import TracebackType
from typing import Self


class LoopLock:
    """Held for as long as the loop runs.

    A lock of the operating system on an open file, not the mere presence of a
    file: it goes away with the process, even killed or after a power cut.
    """

    def __init__(self, path: Path) -> None:
        self._path = path

    def __enter__(self) -> Self:
        """``AlreadyRunningError`` at once when another loop holds it."""
        raise NotImplementedError

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        raise NotImplementedError
