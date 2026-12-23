"""What Scout used of the user's Claude plan."""

from datetime import datetime

from scout.core.clock import to_text
from scout.core.codec import to_plain
from scout.core.state import BrainCall
from scout.store.database import Database


class BrainCalls:
    def __init__(self, database: Database) -> None:
        self._database = database

    def record(self, call: BrainCall, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO brain_calls (called_at, task, model, input_tokens, output_tokens,"
                " duration_ms, succeeded) VALUES (:called_at, :task, :model, :input_tokens,"
                " :output_tokens, :duration_ms, :succeeded)",
                {**to_plain(call), "called_at": to_text(now)},
            )

    def since(self, moment: datetime) -> list[BrainCall]:
        """Oldest first."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT task, model, input_tokens, output_tokens, duration_ms, succeeded"
                " FROM brain_calls WHERE called_at >= ? ORDER BY called_at, id",
                (to_text(moment),),
            ).fetchall()
        return [BrainCall(**{**row, "succeeded": bool(row["succeeded"])}) for row in rows]
