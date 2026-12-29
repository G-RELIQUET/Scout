"""Homes whose price was lowered, and which of them the user has not seen yet."""

import json
import sqlite3
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from scout.core.clock import from_text, to_text
from scout.core.pairs import Likeness
from scout.core.price_story import LEAST, Cause, Drop
from scout.core.verdict import Outcome
from scout.store.database import Database
from scout.store.matches import KEPT, TOO_DEAR

IS_WANTED = f"""
    SELECT property_id FROM decisions WHERE choice IN ({KEPT})
    UNION SELECT matches.property_id FROM matches JOIN searches ON searches.id = search_id
        LEFT JOIN decisions USING (property_id)
        WHERE searches.active AND outcome <> '{Outcome.DISCARDED}'
            AND (choice IS NULL OR {TOO_DEAR})
"""  # noqa: S608, only names from this program
"""The homes whose price matters to the user: those they keep, those they have to sort, and those
they found too dear. Never one that they set aside for another reason, nor one that no active
search would keep."""

_REFUSED_AT = """
    SELECT min(price) FROM (
        SELECT prices.price, max(prices.seen_at)
        FROM prices JOIN listings ON listings.id = prices.listing_id
        WHERE listings.property_id = held.property_id AND prices.seen_at <= decided_at
            AND (withdrawn_at IS NULL OR withdrawn_at > decided_at)
        GROUP BY prices.listing_id
    )
"""
"""What a home cost on the day when the user found it too dear: it has to cost less than that."""

LOWERED = f"""
    SELECT held.* FROM (
        SELECT asks.property_id, drops.*, max(dropped_at) AS latest,
            sum(seen_at IS NULL) AS unseen, sum(seen_at IS NULL AND NOT told) AS untold
        FROM drops
            JOIN listings AS asks ON asks.id = listing_id
            JOIN listings AS asked ON asked.id = was_id
        WHERE holds AND asks.property_id = asked.property_id
        GROUP BY asks.property_id
    ) AS held LEFT JOIN decisions USING (property_id)
    WHERE property_id IN ({IS_WANTED})
        AND EXISTS (
            SELECT 1 FROM listings
            WHERE listings.property_id = held.property_id AND withdrawn_at IS NULL
        )
        AND (choice IS NULL OR choice IN ({KEPT})
            OR coalesce(price <= ({_REFUSED_AT}) - {LEAST}, noticed_at > decided_at))
"""  # noqa: S608, only names from this program
"""One line for each home for sale whose price was lowered: its last drop, how many of them the
user has not seen, and how many of these they were not told of either. Two listings that are no
longer one home say nothing of each other: the drop from one to the other is gone as soon as the
user separates them."""

_LAST_PRICE = "SELECT price FROM prices WHERE listing_id = {} ORDER BY seen_at DESC LIMIT 1"

_MAYBE_BACK = f"""
    WITH apart AS MATERIALIZED (
        SELECT DISTINCT a.property_id AS this, b.property_id AS that
        FROM pairs JOIN listings AS a ON a.id = one JOIN listings AS b ON b.id = other
        WHERE likeness = '{Likeness.DIFFERENT}'
    )
    SELECT was.property_id AS gone, back.property_id AS back, other, reasons
    FROM pairs
        JOIN listings AS was ON was.id = one
        JOIN listings AS back ON back.id = other
    WHERE likeness = '{Likeness.UNSURE}'
        AND was.property_id <> back.property_id
        AND was.withdrawn_at IS NOT NULL AND was.first_seen_at < back.first_seen_at
        AND ({_LAST_PRICE.format("other")}) <= ({_LAST_PRICE.format("one")}) - {LEAST}
        AND NOT back.starting_stock AND back.withdrawn_at IS NULL
        AND NOT EXISTS (
            SELECT 1 FROM listings WHERE property_id = was.property_id AND withdrawn_at IS NULL
        )
        AND back.property_id IN ({IS_WANTED})
        AND was.property_id NOT IN (
            SELECT property_id FROM decisions WHERE choice NOT IN ({KEPT}) AND NOT ({TOO_DEAR})
        )
        AND NOT (
            was.property_id IN (SELECT property_id FROM decisions)
            AND back.property_id IN (SELECT property_id FROM decisions)
        )
        AND (was.property_id, back.property_id) NOT IN (SELECT this, that FROM apart)
        AND (back.property_id, was.property_id) NOT IN (SELECT this, that FROM apart)
    ORDER BY back.first_seen_at DESC, back.property_id DESC, odds DESC
"""  # noqa: S608, only names from this program
"""Homes put on sale for less that look like one that is gone, each with those it looks like, the
closest ahead. Only the user can tell: not when they have sorted both, a choice would be lost, nor
when any of their listings are known to be about two homes."""


@dataclass(frozen=True, slots=True)
class Noted:
    """The last drop of a home."""

    home: int  # its property
    drop: Drop
    is_new: bool  # the user has not seen it, or one before it


@dataclass(frozen=True, slots=True)
class MaybeBack:
    """A home that may be one that was for sale before."""

    home: int  # the property of the one for sale
    listing_id: int  # the one of its listings that looks like the other home
    was: int  # the property of the one that is gone
    reasons: tuple[str, ...]  # what they have in common, in French


class Drops:
    def __init__(self, database: Database) -> None:
        self._database = database

    def note(self, found: Mapping[Collection[int], Iterable[Drop]], now: datetime) -> int:
        """Keep the drops of these homes, each one by the ids of all its listings.

        ``found`` is all that holds today. The others are no longer shown, but not forgotten: a
        price that goes up for a day is no news when it is back. One already there keeps the
        moment it was noticed, and whether the user has seen it, even when its cause is better
        known by now. Returns how many are new.
        """
        ours = [listing_id for listings in found for listing_id in listings]
        with self._database.write() as connection:
            before = {
                (row["listing_id"], row["dropped_at"]): _read(row) if row["holds"] else None
                for row in connection.execute(
                    "SELECT * FROM drops WHERE listing_id IN (SELECT value FROM json_each(?))",
                    (json.dumps(ours),),
                )
            }
            every = (one for lowered in found.values() for one in lowered)
            holds = {(one.listing_id, to_text(one.at)): one for one in every}
            connection.executemany(
                "UPDATE drops SET holds = 0 WHERE listing_id = ? AND dropped_at = ?",
                [key for key in before.keys() - holds.keys() if before[key]],
            )
            connection.executemany(
                "INSERT INTO drops"
                " (listing_id, dropped_at, was_id, before, price, cause, noticed_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET was_id = excluded.was_id,"
                " before = excluded.before, price = excluded.price, cause = excluded.cause,"
                " holds = 1",
                [
                    (*key, one.was_id, one.before, one.price, one.cause, to_text(now))
                    for key, one in holds.items()
                    if before.get(key) != one
                ],
            )
        return len(holds.keys() - before.keys())

    def lowered(self, limit: int, offset: int = 0) -> tuple[list[Noted], int]:
        """The homes that cost less than before and that matter to the user, the last noticed
        ahead, and how many there are in all."""
        with self._database.read() as connection:
            rows = connection.execute(
                f"SELECT *, count(*) OVER () AS total FROM ({LOWERED})"  # noqa: S608
                " ORDER BY noticed_at DESC, latest DESC, property_id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            if not rows and offset:
                return [], self._count(connection, "1")
        found = [Noted(row["property_id"], _read(row), row["unseen"] > 0) for row in rows]
        return found, rows[0]["total"] if rows else 0

    def news(self) -> int:
        """How many of these homes have a drop that the user has not seen."""
        with self._database.read() as connection:
            return self._count(connection, "unseen > 0")

    def maybe_back(self) -> list[MaybeBack]:
        """What Scout can't tell by itself, the last put on sale ahead. A home may come several
        times, with the one it looks like most first: ``story`` says whether it is back after
        that one, and for less."""
        with self._database.read() as connection:
            rows = connection.execute(_MAYBE_BACK).fetchall()
        return [
            MaybeBack(row["back"], row["other"], row["gone"], tuple(json.loads(row["reasons"])))
            for row in rows
        ]

    def seen(self, homes: Mapping[int, datetime], now: datetime) -> None:
        """The user has these homes on the screen, each with its drops until that moment. One that
        came since is still news: the page does not show it yet."""
        with self._database.write() as connection:
            connection.executemany(
                "UPDATE drops SET seen_at = ? WHERE seen_at IS NULL AND dropped_at <= ?"
                " AND listing_id IN (SELECT id FROM listings WHERE property_id = ?)",
                [(to_text(now), to_text(until), home) for home, until in homes.items()],
            )

    @staticmethod
    def _count(connection: sqlite3.Connection, condition: str) -> int:
        query = f"SELECT count(*) FROM ({LOWERED}) WHERE {condition}"  # noqa: S608
        (count,) = connection.execute(query).fetchone()
        return count


def _read(row: sqlite3.Row) -> Drop:
    return Drop(
        listing_id=row["listing_id"],
        was_id=row["was_id"],
        before=row["before"],
        price=row["price"],
        at=from_text(row["dropped_at"]),
        cause=Cause(row["cause"]),
    )
