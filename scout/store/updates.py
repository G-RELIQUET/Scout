"""The last version of Scout that was published, as far as this computer knows."""

from datetime import datetime

from scout.core.clock import from_text, to_text
from scout.core.version import is_newer
from scout.store.database import Database

KEY = "updates"
"""Of its line in ``Store.sources``, where the user turns it off."""


class Updates:
    def __init__(self, database: Database) -> None:
        self._database = database

    def keep(self, version: str | None, now: datetime) -> None:
        """None: no version was ever published."""
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO updates (id, version, told_at) VALUES (1, ?1, ?2)"
                " ON CONFLICT DO UPDATE SET version = ?1, told_at = ?2",
                (version, to_text(now)),
            )

    def told_at(self) -> datetime | None:
        with self._database.read() as connection:
            row = connection.execute("SELECT told_at FROM updates").fetchone()
        return from_text(row["told_at"]) if row else None

    def after(self, version: str) -> str | None:
        """A version that comes after this one, if there is one, and if the user wants to know."""
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT version FROM updates"
                " WHERE NOT EXISTS (SELECT 1 FROM sources WHERE key = ? AND NOT enabled)",
                (KEY,),
            ).fetchone()
        found = row and row["version"]
        return found if found and is_newer(found, version) else None
