"""The log file, for whoever helps the user. The user reads the screen instead."""

from scout.core.paths import Home


def start_logging(home: Home, *, verbose: bool = False) -> None:
    """Send every ``scout.*`` logger to ``logs/scout.log``.

    UTF-8, UTC times, five files of 1 MB at most. ``verbose`` also logs debug
    messages. Calling it twice does not double the lines. If the file can't be
    opened, Scout runs without it and says so once on stderr.

    Never logged, anywhere in Scout: the text of a listing or an e-mail, a
    password, a token, an e-mail address, the raw answer of ``claude``.
    """
    raise NotImplementedError
