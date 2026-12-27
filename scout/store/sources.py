"""The sites Scout can read, and how each of them is doing.

Those of the networks, each with a file of its own in Scout, and those of the local agencies
found near the searches: see ``agencies``. Both have a line here.
"""

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import fields
from datetime import datetime
from typing import Any

from scout.core.codec import to_plain
from scout.core.scope import Scope
from scout.core.state import SourceInfo, SourceState, SourceStatus, Texts
from scout.store.database import Database, decode

_INFO = ("key", "label", "home", "kinds")
_STATE = frozenset(field.name for field in fields(SourceState)) - {"info"}
_NETWORKS = (
    "FROM sources WHERE NOT retired AND NOT public AND key NOT IN (SELECT source FROM agencies)"
)
SAVED = f"""
    INSERT INTO sources (key, label, home, kinds, status)
    VALUES (:key, :label, :home, :kinds, '{SourceStatus.NEW}') ON CONFLICT (key) DO UPDATE
    SET label = excluded.label, home = excluded.home, kinds = excluded.kinds, retired = FALSE
"""  # noqa: S608, only names from this program
"""A known site keeps its state and the user's choice."""

GIVEN_TO_CLAUDE = f"source NOT IN (SELECT key FROM sources WHERE texts <> '{Texts.FREE}')"  # noqa: S608
"""For a line of ``listings``: its site doesn't ask that no AI reads its texts."""


class Sources:
    def __init__(self, database: Database) -> None:
        self._database = database

    def register(self, infos: Iterable[SourceInfo], services: Iterable[SourceInfo] = ()) -> None:
        """Make the list of networks match what this version of Scout can read.

        A new site is enabled. A known one keeps its state and the user's choice. One
        that this version no longer reads is out of the list, but not forgotten: its
        listings stay until they are ``out_of_sight``, and what it asks about their texts
        still holds.

        ``services``: the public ones, which have no listing. They are in none of the lists.
        """
        rows, public = [saved(info) for info in infos], [saved(info) for info in services]
        with self._database.write() as connection:
            connection.execute(
                f"UPDATE sources SET retired = TRUE WHERE key IN (SELECT key {_NETWORKS})"  # noqa: S608
            )
            connection.executemany(SAVED, [*rows, *public])
            connection.executemany("UPDATE sources SET public = TRUE WHERE key = :key", public)

    def all(self) -> list[SourceState]:
        """The networks, in the order of their names. Neither the agencies, see ``Agencies``,
        nor the public services."""
        with self._database.read() as connection:
            rows = connection.execute(f"SELECT * {_NETWORKS} ORDER BY label").fetchall()
        return [read_state(row) for row in rows]

    def services(self) -> dict[str, SourceState]:
        """The sites of the public services, by key."""
        with self._database.read() as connection:
            rows = connection.execute("SELECT * FROM sources WHERE public").fetchall()
        return {row["key"]: read_state(row) for row in rows}

    def reserved(self) -> set[str]:
        """The sites, agencies included, that ask something about their texts: see ``Texts``."""
        with self._database.read() as connection:
            rows = connection.execute("SELECT key FROM sources WHERE texts <> ?", (Texts.FREE,))
            return {row["key"] for row in rows}

    def known(self) -> dict[str, tuple[str, Texts]]:
        """The label of each site, agencies included, and what it lets be done with its texts."""
        with self._database.read() as connection:
            rows = connection.execute("SELECT key, label, texts FROM sources").fetchall()
        return {row["key"]: (row["label"], Texts(row["texts"])) for row in rows}

    def get(self, key: str) -> SourceState | None:
        """A network or an agency. None: this version of Scout reads no such site."""
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM sources WHERE key = ? AND NOT retired", (key,)
            ).fetchone()
        return None if row is None else read_state(row)

    def enable(self, key: str, enabled: bool) -> bool:
        """The user's choice. False when there is no such site."""
        return self._update(key, enabled=enabled)

    def lets(self, key: str, texts: Texts) -> None:
        """What may be done with its texts, as its ``robots.txt`` says today.

        It counts at once for all its listings, those found before included.
        """
        self._update(key, texts=texts)

    def coverage(self, key: str) -> Scope:
        """What the last complete survey was asked for. Empty before the first one.

        A listing seen for the first time is news only when that survey would have
        shown it: a town added since brings listings that were already online.
        """
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT coverage FROM sources WHERE key = ?", (key,)
            ).fetchone()
        return Scope() if row is None else read_coverage(row)

    def surveyed(
        self, key: str, began: datetime, *, listed: int | None, unplaced: int, coverage: Scope
    ) -> None:
        """Its whole list was read. To be saved together with the listings found in it.

        ``began``: before the first of them was marked as seen.
        """
        self._update(
            key,
            tried_at=began,
            surveyed_at=began,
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


def saved(info: SourceInfo) -> dict[str, Any]:
    """The values of ``SAVED``."""
    return {**to_plain(info), "kinds": json.dumps(to_plain(info.kinds))}


def read_coverage(row: sqlite3.Row) -> Scope:
    """What the last complete survey of a site looked for."""
    return decode(Scope, json.loads(row["coverage"]))


def read_state(row: sqlite3.Row) -> SourceState:
    """From a line that holds all the columns of ``sources``, and maybe others."""
    plain = {name: row[name] for name in row.keys() if name in _STATE}  # noqa: SIM118, no dict
    info = {name: row[name] for name in _INFO}
    return decode(
        SourceState,
        {
            **plain,
            "enabled": bool(plain["enabled"]),
            "info": {**info, "kinds": json.loads(info["kinds"])},
        },
    )
