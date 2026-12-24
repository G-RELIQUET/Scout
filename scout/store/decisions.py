"""The user's own choices. Nothing the loop does may change or delete one."""

import sqlite3

from scout.core.codec import to_plain
from scout.core.decision import Decision
from scout.store.database import Database, decode


class Decisions:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, property_id: int, decision: Decision) -> bool:
        """Replaces the one before. False when there is no such property."""
        row = {**to_plain(decision), "property_id": property_id}
        with self._database.write() as connection:
            return (
                connection.execute(
                    "INSERT INTO decisions (property_id, choice, reason, note, decided_at)"
                    " SELECT id, :choice, :reason, :note, :decided_at FROM properties"
                    " WHERE id = :property_id ON CONFLICT DO UPDATE SET choice = excluded.choice,"
                    " reason = excluded.reason, note = excluded.note,"
                    " decided_at = excluded.decided_at",
                    row,
                ).rowcount
                == 1
            )

    def get(self, property_id: int) -> Decision | None:
        with self._database.read() as connection:
            return read_decision(connection, property_id)

    def delete(self, property_id: int) -> None:
        """Back to the inbox, as if nothing had been decided."""
        with self._database.write() as connection:
            connection.execute("DELETE FROM decisions WHERE property_id = ?", (property_id,))


def read_decision(connection: sqlite3.Connection, property_id: int) -> Decision | None:
    row = connection.execute(
        "SELECT choice, reason, note, decided_at FROM decisions WHERE property_id = ?",
        (property_id,),
    ).fetchone()
    return None if row is None else decode(Decision, {**row})
