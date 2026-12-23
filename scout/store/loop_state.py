"""The last sign of life of the loop."""

import json

from scout.core.codec import from_plain, to_plain
from scout.core.state import LoopSnapshot
from scout.store.database import Database


class LoopState:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, snapshot: LoopSnapshot) -> None:
        """Replace the previous one. Called every ten seconds: must stay cheap."""
        with self._database.write() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO loop_state (id, snapshot) VALUES (1, ?)",
                (json.dumps(to_plain(snapshot)),),
            )

    def read(self) -> LoopSnapshot | None:
        """None when the loop has never run on this data."""
        with self._database.read() as connection:
            row = connection.execute("SELECT snapshot FROM loop_state").fetchone()
        return None if row is None else from_plain(LoopSnapshot, json.loads(row["snapshot"]))
