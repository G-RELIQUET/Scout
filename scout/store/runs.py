"""The journal of passes: one row each time a task runs."""

import json
import sqlite3
from datetime import datetime

from scout.core.clock import from_text, to_text
from scout.core.codec import to_plain
from scout.core.state import Run, RunOutcome, RunReport
from scout.store.database import Database, decode


class Runs:
    def __init__(self, database: Database) -> None:
        self._database = database

    def start(self, task: str, now: datetime) -> int:
        """Open a row and return its id."""
        with self._database.write() as connection:
            return connection.execute(
                "INSERT INTO runs (task, started_at, report) VALUES (?, ?, '{}')",
                (task, to_text(now)),
            ).lastrowid

    def finish(self, run_id: int, outcome: RunOutcome, report: RunReport, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE runs SET finished_at = ?, outcome = ?, report = ? WHERE id = ?",
                (to_text(now), outcome, json.dumps(to_plain(report)), run_id),
            )

    def close_interrupted(self, now: datetime) -> int:
        """Mark as ``INTERRUPTED`` the rows a crash left open. Returns how many.

        Only the loop calls it, at start, while it holds the lock.
        """
        with self._database.write() as connection:
            return connection.execute(
                "UPDATE runs SET finished_at = ?, outcome = ? WHERE finished_at IS NULL",
                (to_text(now), RunOutcome.INTERRUPTED),
            ).rowcount

    def latest(self, limit: int = 20, task: str | None = None) -> list[Run]:
        """Most recent first, unfinished ones included. ``task``: only those of this one."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM runs WHERE task = ifnull(?, task) ORDER BY id DESC LIMIT ?",
                (task, limit),
            ).fetchall()
        return [_run(row) for row in rows]

    def last_done_at(self, task: str) -> datetime | None:
        """When the last pass of this task that ended as ``DONE`` began."""
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT started_at FROM runs WHERE task = ? AND outcome = ?"
                " ORDER BY id DESC LIMIT 1",
                (task, RunOutcome.DONE),
            ).fetchone()
        return None if row is None else from_text(row["started_at"])

    def forget_before(self, moment: datetime) -> int:
        """Delete finished rows started before ``moment``. Returns how many.

        The last ``DONE`` row of each task always stays.
        """
        with self._database.write() as connection:
            return connection.execute(
                "DELETE FROM runs WHERE finished_at IS NOT NULL AND started_at < ?"
                " AND id NOT IN (SELECT max(id) FROM runs WHERE outcome = ? GROUP BY task)",
                (to_text(moment), RunOutcome.DONE),
            ).rowcount


def _run(row: sqlite3.Row) -> Run:
    return decode(Run, {**row, "report": json.loads(row["report"])})
