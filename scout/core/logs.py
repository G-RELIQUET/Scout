"""The log file, for whoever helps the user. The user reads the screen instead."""

import logging
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from scout.core.paths import Home
from scout.core.privacy import scrub

_scout = logging.getLogger("scout")
_scout.addHandler(logging.NullHandler())  # else warnings land on the screen while there is no file


def start_logging(home: Home, *, verbose: bool = False, name: str = "scout.log") -> None:
    """Send every ``scout.*`` logger to ``logs/scout.log``, or to another file of that folder.

    Two programs never share a file: each would rename it under the feet of the other.

    UTF-8, UTC times, five files of 1 MB at most. ``verbose`` also logs debug
    messages. Calling it twice does not double the lines. If the file can't be
    opened, Scout runs without it and says so once on stderr.

    Never logged, anywhere in Scout: the text of a listing or an e-mail, a
    password, a token, an e-mail address, the raw answer of ``claude``. A log may end in
    a public ticket: phone numbers and addresses that an error quotes are removed.
    """
    stop_logging()
    _scout.setLevel(logging.DEBUG if verbose else logging.INFO)
    file = home.logs / name
    try:
        _scout.addHandler(_LogFile(file))
    except OSError:
        _say_there_is_no_log(file)


def stop_logging() -> None:
    """Close the file: Windows removes no folder that holds an open one."""
    for handler in [h for h in _scout.handlers if isinstance(h, _LogFile)]:
        _scout.removeHandler(handler)
        handler.close()


class _Line(logging.Formatter):
    converter = time.gmtime

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        # Some file names are not even text. ``scrub`` would drop their odd signs: show them.
        return scrub(line.encode(errors="backslashreplace").decode())


class _LogFile(RotatingFileHandler):
    def __init__(self, file: Path) -> None:
        super().__init__(
            file,
            maxBytes=1_000_000,
            backupCount=4,
            encoding="utf-8",
            errors="backslashreplace",  # some file names are not even text
        )
        self.setFormatter(
            _Line("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%dT%H:%M:%SZ")
        )
        self._said = False

    def handleError(self, record: logging.LogRecord) -> None:
        """Full disk, for one. The default is a traceback on the screen for every message."""
        if not self._said:
            self._said = True
            _say_there_is_no_log(Path(self.baseFilename))


def _say_there_is_no_log(file: Path) -> None:
    print(
        f"Scout ne peut pas écrire dans son journal « {file} ». Il continue sans. Pour le "
        "retrouver, vérifiez la place sur le disque et vos droits sur ce dossier.",
        file=sys.stderr,
    )
