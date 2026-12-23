"""Requests left by the dashboard for the loop."""

import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from scout.core.clock import to_text
from scout.core.codec import from_plain, to_plain
from scout.core.state import Control, ControlKind
from scout.store.database import Database


class Controls:
    def __init__(self, database: Database) -> None:
        self._database = database

    def ask(
        self, kind: ControlKind, now: datetime, payload: Mapping[str, Any] | None = None
    ) -> int:
        """Leave a request and return its id.

        The same kind and payload still waiting is not left twice: its id comes back.
        """
        wanted = (kind, json.dumps(to_plain(payload or {}), sort_keys=True))
        with self._database.write() as connection:
            same = connection.execute(
                "SELECT id FROM controls WHERE answered_at IS NULL AND kind = ? AND payload = ?",
                wanted,
            ).fetchone()
            if same is not None:
                return same["id"]
            return connection.execute(
                "INSERT INTO controls (kind, payload, asked_at) VALUES (?, ?, ?)",
                (*wanted, to_text(now)),
            ).lastrowid

    def waiting(self) -> list[Control]:
        """Unanswered requests, oldest first."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM controls WHERE answered_at IS NULL ORDER BY id"
            ).fetchall()
        return [_control(row) for row in rows]

    def answer(self, control_id: int, answer: str, now: datetime) -> None:
        """Close a request. Already closed: the first answer stays."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE controls SET answered_at = ?, answer = ?"
                " WHERE id = ? AND answered_at IS NULL",
                (to_text(now), answer, control_id),
            )

    def get(self, control_id: int) -> Control | None:
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM controls WHERE id = ?", (control_id,)
            ).fetchone()
        return None if row is None else _control(row)

    def forget_before(self, moment: datetime) -> int:
        """Delete requests answered before ``moment``. Returns how many."""
        with self._database.write() as connection:
            return connection.execute(
                "DELETE FROM controls WHERE answered_at < ?", (to_text(moment),)
            ).rowcount


def _control(row: sqlite3.Row) -> Control:
    return from_plain(Control, {**row, "payload": json.loads(row["payload"])})
