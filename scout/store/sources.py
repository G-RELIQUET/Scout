"""The sites Scout can read, and how each of them is doing."""

import json
import sqlite3
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from scout.core.codec import to_plain
from scout.core.scope import Scope
from scout.core.state import SourceInfo, SourceState, SourceStatus
from scout.store.database import Database, decode

_INFO = ("key", "label", "home", "kinds")


class Sources:
    def __init__(self, database: Database) -> None:
        self._database = database

    def register(self, infos: Iterable[SourceInfo]) -> None:
        """Make the list match what this version of Scout can read.

        A new site is enabled. A known one keeps its state and the user's choice. One
        that this version no longer reads goes away, and its listings stay.
        """
        rows = [
            {**to_plain(info), "kinds": json.dumps(to_plain(info.kinds))}
            | {"status": SourceStatus.NEW}
            for info in infos
        ]
        with self._database.write() as connection:
            known = {row["key"] for row in connection.execute("SELECT key FROM sources")}
            gone = known - {row["key"] for row in rows}
            connection.executemany("DELETE FROM sources WHERE key = ?", [(key,) for key in gone])
            connection.executemany(
                "INSERT INTO sources (key, label, home, kinds, status)"
                " VALUES (:key, :label, :home, :kinds, :status) ON CONFLICT (key) DO UPDATE"
                " SET label = excluded.label, home = excluded.home, kinds = excluded.kinds",
                rows,
            )

    def all(self) -> list[SourceState]:
        """In the order of their names."""
        with self._database.read() as connection:
            rows = connection.execute("SELECT * FROM sources ORDER BY label").fetchall()
        return [_state(row) for row in rows]

    def get(self, key: str) -> SourceState | None:
        with self._database.read() as connection:
            row = connection.execute("SELECT * FROM sources WHERE key = ?", (key,)).fetchone()
        return None if row is None else _state(row)

    def enable(self, key: str, enabled: bool) -> bool:
        """The user's choice. False when there is no such site."""
        return self._update(key, enabled=enabled)

    def coverage(self, key: str) -> Scope:
        """What the last complete survey was asked for. Empty before the first one.

        A listing seen for the first time is news only when that survey would have
        shown it: a town added since brings listings that were already online.
        """
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT coverage FROM sources WHERE key = ?", (key,)
            ).fetchone()
        return Scope() if row is None else decode(Scope, json.loads(row["coverage"]))

    def surveyed(
        self, key: str, now: datetime, *, listed: int | None, unplaced: int, coverage: Scope
    ) -> None:
        """Its whole list was read. To be saved together with the listings found in it."""
        self._update(
            key,
            tried_at=now,
            surveyed_at=now,
            listed=listed,
            unplaced=unplaced,
            coverage=json.dumps(to_plain(coverage)),
        )

    def worked(self, key: str, now: datetime) -> None:
        """A whole turn without a problem: past refusals are forgotten."""
        self._update(
            key,
            status=SourceStatus.WORKING,
            problem=None,
            paused_until=None,
            refusals=0,
            tried_at=now,
        )

    def refused(self, key: str, now: datetime, until: datetime, problem: str) -> None:
        """The site said no: left alone until then."""
        with self._database.write() as connection:
            connection.execute("UPDATE sources SET refusals = refusals + 1 WHERE key = ?", (key,))
            _set(
                connection,
                key,
                status=SourceStatus.PAUSED,
                problem=problem,
                paused_until=until,
                tried_at=now,
            )

    def closed(self, key: str, now: datetime, until: datetime, problem: str) -> None:
        """Out of order, until a time that the site gives: left alone too, but not a refusal."""
        self._update(
            key,
            status=SourceStatus.UNREACHABLE,
            problem=problem,
            paused_until=until,
            tried_at=now,
        )

    def unreadable(self, key: str, in_a_row: int) -> None:
        """How many of its last pages Scout could not read. 0 as soon as one can be."""
        self._update(key, unreadable=in_a_row)

    def failed(self, key: str, now: datetime, status: SourceStatus, problem: str) -> None:
        """``UNREACHABLE`` or ``CHANGED``. What it gave before stays, and is not updated."""
        self._update(key, status=status, problem=problem, tried_at=now)

    def _update(self, key: str, **columns: Any) -> bool:
        with self._database.write() as connection:
            return _set(connection, key, **columns)


def _set(connection: sqlite3.Connection, key: str, **columns: Any) -> bool:
    assignments = ", ".join(f"{name} = ?" for name in columns)
    values = [to_plain(value) for value in columns.values()]
    return (
        connection.execute(
            f"UPDATE sources SET {assignments} WHERE key = ?",  # noqa: S608, names from this file
            (*values, key),
        ).rowcount
        == 1
    )


def _state(row: sqlite3.Row) -> SourceState:
    plain = dict(row)
    info = {name: plain.pop(name) for name in _INFO}
    del plain["coverage"]
    return decode(
        SourceState,
        {
            **plain,
            "enabled": bool(plain["enabled"]),
            "info": {**info, "kinds": json.loads(info["kinds"])},
        },
    )
