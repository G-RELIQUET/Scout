"""What there is to tell the user on the screen of their computer, and what was told already."""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from scout.core.clock import from_text, to_text
from scout.core.listing import Channel
from scout.core.verdict import Outcome
from scout.store.database import Database
from scout.store.drops import LOWERED
from scout.store.listings import IS_KNOWN

_KNOWN = f"max(withdrawn_at IS NULL AND {IS_KNOWN})"

_NEW_HOMES = f"""
    WITH homes AS (
        SELECT property_id, {_KNOWN} AS known FROM listings GROUP BY property_id
        HAVING max(withdrawn_at IS NULL)
            AND NOT max(starting_stock OR channel IN ('{Channel.EXTENSION}', '{Channel.PASTE}'))
    ), kept AS (
        SELECT property_id, max(judged_at) AS came_at
        FROM matches JOIN searches ON searches.id = search_id
        WHERE searches.active AND outcome <> '{Outcome.DISCARDED}' GROUP BY property_id
    )
    SELECT property_id, came_at, known FROM homes JOIN kept USING (property_id)
    WHERE property_id NOT IN (
        SELECT property_id FROM told JOIN listings ON listings.id = listing_id
    )
"""  # noqa: S608, only names from this program
"""Those of the drawer « Nouvelles », whatever the search, that the user was not told of. Not one
that they have sent to Scout themselves, nor one that comes back under another number. One that
they have sorted is told: see ``no_news``."""

_NEW_DROPS = f"""
    SELECT property_id, noticed_at AS came_at,
        (SELECT {_KNOWN} FROM listings WHERE property_id = held.property_id) AS known
    FROM ({LOWERED}) AS held WHERE untold > 0
"""  # noqa: S608, only names from this program


@dataclass(frozen=True, slots=True)
class News:
    """A home that is worth a word."""

    home: int  # its property
    came_at: datetime  # when it became so
    is_drop: bool  # it costs less than before. Else, it is still to sort
    is_known: bool  # its page was read, or an alert said it all. Else, only its address is


class Notices:
    def __init__(self, database: Database) -> None:
        self._database = database

    def wanted_since(self) -> datetime | None:
        """None when nobody wants to know."""
        with self._database.read() as connection:
            row = _state(connection)
            return from_text(row["since"]) if row and row["enabled"] else None

    def enable(self, enabled: bool, now: datetime) -> None:
        """Turned on, what Scout already has is no news: the list may hold hundreds of homes."""
        with self._database.write() as connection:
            row = _state(connection)
            if row is not None and bool(row["enabled"]) is enabled:
                return
            connection.execute(
                "INSERT INTO notices (id, enabled, since) VALUES (1, ?1, ?2)"
                " ON CONFLICT DO UPDATE SET enabled = ?1, since = ?2",
                (enabled, to_text(now)),
            )
            if enabled:
                connection.execute("INSERT OR IGNORE INTO told SELECT id FROM listings")
                connection.execute("UPDATE drops SET told = 1 WHERE NOT told")

    def last(self) -> datetime | None:
        """When the last notice was given."""
        with self._database.read() as connection:
            row = _state(connection)
            return from_text(row["told_at"]) if row and row["told_at"] else None

    def news(self) -> list[News]:
        """Each home once: a new one whose price was lowered is a drop. Empty when nobody wants to
        know."""
        with self._database.read() as connection:
            row = _state(connection)
            if row is None or not row["enabled"]:
                return []
            homes = connection.execute(_NEW_HOMES).fetchall()
            drops = connection.execute(_NEW_DROPS).fetchall()
        lowered = {one["property_id"] for one in drops}
        return [
            News(
                home=one["property_id"],
                came_at=from_text(one["came_at"]),
                is_drop=one["property_id"] in lowered,
                is_known=bool(one["known"]),
            )
            for one in [*drops, *(one for one in homes if one["property_id"] not in lowered)]
        ]

    def told(self, news: Iterable[News], now: datetime) -> None:
        """What came since ``news`` was read is still to be told."""
        news = list(news)
        with self._database.write() as connection:
            for one in news:
                no_news(connection, one.home)
            connection.executemany(
                "UPDATE drops SET told = 1"
                " WHERE listing_id IN (SELECT id FROM listings WHERE property_id = ?)",
                [(one.home,) for one in news if one.is_drop],
            )
            connection.execute("UPDATE notices SET told_at = ?", (to_text(now),))

    def refused(self, now: datetime) -> None:
        """By the computer. Nothing was told: it is worth another try later."""
        with self._database.write() as connection:
            connection.execute("UPDATE notices SET told_at = ?", (to_text(now),))


def no_news(connection: sqlite3.Connection, property_id: int) -> None:
    """The user knows this home."""
    connection.execute(
        "INSERT OR IGNORE INTO told SELECT id FROM listings WHERE property_id = ?", (property_id,)
    )


def _state(connection: sqlite3.Connection) -> sqlite3.Row | None:
    return connection.execute("SELECT * FROM notices").fetchone()
