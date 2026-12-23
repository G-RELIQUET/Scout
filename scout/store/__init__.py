"""SQLite database: schema, migrations, reads and writes.

The only module allowed to open the database, and the only point of contact
between ``scout.search`` and ``scout.dashboard``.
"""

from pathlib import Path

from scout.store.brain_calls import BrainCalls
from scout.store.controls import Controls
from scout.store.database import Database, is_empty, upgrade
from scout.store.listings import Listings
from scout.store.loop_state import LoopState
from scout.store.runs import Runs
from scout.store.searches import Searches


class Store:
    """Everything Scout remembers. Safe to use from several threads and processes."""

    def __init__(self, database: Database) -> None:
        self.searches = Searches(database)
        self.listings = Listings(database)
        self.controls = Controls(database)
        self.loop = LoopState(database)
        self.runs = Runs(database)
        self.brain_calls = BrainCalls(database)

    @classmethod
    def open(cls, path: Path) -> "Store":
        """Create or upgrade the database, then give access to it."""
        upgrade(path)
        return cls(Database(path))

    @classmethod
    def existing(cls, path: Path) -> "Store | None":
        """For whoever only looks: creates and upgrades nothing. None when there is no data yet."""
        return None if is_empty(path) else cls(Database(path))
