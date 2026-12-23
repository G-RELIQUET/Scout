"""The last sign of life of the loop."""

from scout.core.state import LoopSnapshot
from scout.store.database import Database


class LoopState:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, snapshot: LoopSnapshot) -> None:
        """Replace the previous one. Called every ten seconds: must stay cheap."""
        raise NotImplementedError

    def read(self) -> LoopSnapshot | None:
        """None when the loop has never run on this data."""
        raise NotImplementedError
