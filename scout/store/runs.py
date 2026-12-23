"""The journal of passes: one row each time a task runs."""

from datetime import datetime

from scout.core.state import Run, RunOutcome, RunReport
from scout.store.database import Database


class Runs:
    def __init__(self, database: Database) -> None:
        self._database = database

    def start(self, task: str, now: datetime) -> int:
        """Open a row and return its id."""
        raise NotImplementedError

    def finish(self, run_id: int, outcome: RunOutcome, report: RunReport, now: datetime) -> None:
        raise NotImplementedError

    def close_interrupted(self, now: datetime) -> int:
        """Mark as ``INTERRUPTED`` the rows a crash left open. Returns how many.

        Only the loop calls it, at start, while it holds the lock.
        """
        raise NotImplementedError

    def latest(self, limit: int = 20) -> list[Run]:
        """Most recent first, unfinished ones included."""
        raise NotImplementedError

    def last_done(self, task: str) -> Run | None:
        """The last pass of this task that ended as ``DONE``."""
        raise NotImplementedError

    def forget_before(self, moment: datetime) -> int:
        """Delete finished rows started before ``moment``. Returns how many.

        The last ``DONE`` row of each task always stays.
        """
        raise NotImplementedError
