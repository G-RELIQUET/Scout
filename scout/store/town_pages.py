"""The searches made town by town on the sites whose addresses say no town."""

import json
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime

from scout.core.clock import to_text
from scout.store.database import Database, decode


@dataclass(frozen=True, slots=True)
class TownMemory:
    """What Scout remembers of one search on a site."""

    tried_at: datetime | None = None  # the last time, whatever came of it
    read_at: datetime | None = None  # the last time that all its results were read
    address: str | None = None  # where they were. None after ``read_at``: the site has none
    found: int = 0  # how many listings it showed then


class TownPages:
    def __init__(self, database: Database) -> None:
        self._database = database

    def want(self, source: str, names: Collection[str]) -> dict[str, TownMemory]:
        """The searches that this site is now asked for, and what is known of each one.

        One that comes back after the user had given it up starts anew: what it shows was
        already online. Those given up are kept: what they showed is still for sale.
        """
        with self._database.write() as connection:
            rows = connection.execute("SELECT * FROM town_pages WHERE source = ?", (source,))
            known = {row["name"]: row for row in rows.fetchall()}
            before = {name for name, row in known.items() if row["wanted"]}
            connection.executemany(
                "UPDATE town_pages SET wanted = 0 WHERE source = ? AND name = ?",
                [(source, name) for name in before.difference(names)],
            )
            connection.executemany(
                "INSERT INTO town_pages (source, name, wanted) VALUES (?, ?, 1)"
                " ON CONFLICT DO UPDATE SET wanted = 1, tried_at = NULL, read_at = NULL",
                [(source, name) for name in names if name not in before],
            )
        return {
            name: decode(
                TownMemory,
                {key: known[name][key] for key in ("tried_at", "read_at", "address", "found")},
            )
            if name in before
            else TownMemory()
            for name in names
        }

    def read(
        self,
        source: str,
        name: str,
        now: datetime,
        *,
        address: str | None,
        found: int,
        unplaced: int = 0,
        unlisted: Iterable[str] = (),
    ) -> None:
        """All its results were read. To be saved after the listings found there.

        ``unplaced``: how many are in a town that was not recognised, and are left aside.
        ``unlisted``: the external ids of those that the whole list of the site doesn't hold.
        """
        with self._database.write() as connection:
            connection.execute(
                "UPDATE town_pages SET tried_at = :now, read_at = :now, address = :address,"
                " found = :found, unplaced = :unplaced, unlisted = :unlisted"
                " WHERE source = :source AND name = :name",
                {
                    "source": source,
                    "name": name,
                    "now": to_text(now),
                    "address": address,
                    "found": found,
                    "unplaced": unplaced,
                    "unlisted": json.dumps(sorted(unlisted)),
                },
            )

    def failed(self, source: str, name: str, now: datetime) -> None:
        """Its results could not be read this time. What it showed before is still believed."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE town_pages SET tried_at = ? WHERE source = ? AND name = ?",
                (to_text(now), source, name),
            )

    def unlisted(self, source: str) -> frozenset[str]:
        """The listings that only a search on this site showed, the last time it was made."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT DISTINCT value FROM town_pages, json_each(unlisted) WHERE source = ?",
                (source,),
            ).fetchall()
        return frozenset(row["value"] for row in rows)

    def unplaced(self, source: str) -> int:
        """How many listings of the wanted searches are in a town that Scout doesn't know."""
        with self._database.read() as connection:
            (count,) = connection.execute(
                "SELECT coalesce(sum(unplaced), 0) FROM town_pages WHERE source = ? AND wanted",
                (source,),
            ).fetchone()
        return count

    def progress(self) -> dict[str, tuple[int, int]]:
        """For each site read town by town: the searches read, among those that are wanted.

        One whose last try failed counts as not read. A site read in one go isn't there.
        """
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT source, count(*) AS wanted, count(iif(read_at = tried_at, 1, NULL)) AS read"
                " FROM town_pages WHERE wanted GROUP BY source"
            ).fetchall()
        return {row["source"]: (row["read"], row["wanted"]) for row in rows}
