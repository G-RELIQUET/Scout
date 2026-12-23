"""Puts the loop together and runs it. The only place that knows every part."""

from scout.core.paths import Home
from scout.core.settings import Settings


def serve(home: Home, settings: Settings) -> None:
    """Hold the lock, open the database, run the loop until it is asked to stop.

    Ctrl-C and the system's stop signal are normal ends. ``ScoutError`` for what
    the user can fix, ``AlreadyRunningError`` included.
    """
    raise NotImplementedError
