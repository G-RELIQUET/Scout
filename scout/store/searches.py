"""The user's searches."""

import json
import sqlite3
from dataclasses import replace
from datetime import datetime

from scout.core.clock import from_text, to_text
from scout.core.criteria import Search
from scout.core.errors import CriteriaError
from scout.store.database import Database


class Searches:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, search: Search, now: datetime) -> Search:
        """Create it when ``search.id`` is None, else replace it. Returns it with its id.

        ``CriteriaError`` with ``search.problems()`` when it can't run, or when the id
        no longer exists.
        """
        problems = search.problems()
        if problems:
            raise CriteriaError(problems[0].text, problems)
        plain = search.to_plain()
        row = {
            "id": search.id,
            "name": plain["name"],
            "active": plain["active"],
            "criteria": json.dumps(plain["criteria"]),
            "wishes": json.dumps(plain["wishes"]),
            "trips": json.dumps(plain["trips"]),
            "now": to_text(now),
        }
        with self._database.write() as connection:
            if search.id is None:
                created = connection.execute(
                    "INSERT INTO searches"
                    " (name, active, criteria, wishes, trips, created_at, updated_at)"
                    " VALUES (:name, :active, :criteria, :wishes, :trips, :now, :now)",
                    row,
                )
                return replace(search, id=created.lastrowid)
            changed = connection.execute(
                "UPDATE searches SET name = :name, active = :active, criteria = :criteria,"
                " wishes = :wishes, trips = :trips, updated_at = :now WHERE id = :id",
                row,
            )
            if changed.rowcount == 0:
                raise CriteriaError(
                    "Cette recherche n'existe plus. Recréez-la dans « Ma recherche »."
                )
            return search

    def get(self, search_id: int) -> Search | None:
        with self._database.read() as connection:
            row = connection.execute("SELECT * FROM searches WHERE id = ?", (search_id,)).fetchone()
        return None if row is None else _search(row)

    def all(self, *, active_only: bool = False) -> list[Search]:
        """In the order they were created."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM searches WHERE active OR NOT ? ORDER BY id", (active_only,)
            ).fetchall()
        return [_search(row) for row in rows]

    def active_since(self) -> datetime | None:
        """When the oldest of the active ones was created. None: Scout has nothing to look for.

        Asked by every page, every ten seconds.
        """
        with self._database.read() as connection:
            query = "SELECT min(created_at) FROM searches WHERE active"
            (first,) = connection.execute(query).fetchone()
        return from_text(first) if first else None

    def changed_at(self) -> datetime | None:
        """When one of them was last created or modified. None when there is none."""
        with self._database.read() as connection:
            (last,) = connection.execute("SELECT max(updated_at) FROM searches").fetchone()
        return from_text(last) if last else None

    def delete(self, search_id: int) -> None:
        """Its matches go with it. Listings and the user's decisions stay."""
        with self._database.write() as connection:
            connection.execute("DELETE FROM searches WHERE id = ?", (search_id,))


def _search(row: sqlite3.Row) -> Search:
    return Search.from_plain(
        {
            "name": row["name"],
            "active": bool(row["active"]),
            "criteria": json.loads(row["criteria"]),
            "wishes": json.loads(row["wishes"]),
            "trips": json.loads(row["trips"]),
        },
        id=row["id"],
    )
