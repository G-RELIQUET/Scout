"""What Scout used of the user's Claude plan."""

from datetime import datetime

from scout.core.state import BrainCall
from scout.store.database import Database


class BrainCalls:
    def __init__(self, database: Database) -> None:
        self._database = database

    def record(self, call: BrainCall, now: datetime) -> None:
        raise NotImplementedError

    def since(self, moment: datetime) -> list[BrainCall]:
        """Oldest first."""
        raise NotImplementedError
