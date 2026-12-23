"""The log file, for whoever helps the user. The user reads the screen instead."""

import logging
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from scout.core.paths import Home

_scout = logging.getLogger("scout")
_scout.addHandler(logging.NullHandler())  # else warnings land on the screen while there is no file


def start_logging(home: Home, *, verbose: bool = False) -> None:
    """Send every ``scout.*`` logger to ``logs/scout.log``.

    UTF-8, UTC times, five files of 1 MB at most. ``verbose`` also logs debug
    messages. Calling it twice does not double the lines. If the file can't be
    opened, Scout runs without it and says so once on stderr.

    Never logged, anywhere in Scout: the text of a listing or an e-mail, a
    password, a token, an e-mail address, the raw answer of ``claude``.
    """
    for handler in [h for h in _scout.handlers if isinstance(h, _LogFile)]:
        _scout.removeHandler(handler)
        handler.close()
    _scout.setLevel(logging.DEBUG if verbose else logging.INFO)
    file = home.logs / "scout.log"
    try:
        _scout.addHandler(_LogFile(file))
    except OSError:
        _say_there_is_no_log(file)


class _LogFile(RotatingFileHandler):
    def __init__(self, file: Path) -> None:
        super().__init__(
            file,
            maxBytes=1_000_000,
            backupCount=4,
            encoding="utf-8",
            errors="backslashreplace",  # some file names are not even text
        )
        formatter = logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%dT%H:%M:%SZ"
        )
        formatter.converter = time.gmtime
        self.setFormatter(formatter)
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
