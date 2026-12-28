"""What the pages of the dashboard show: properties, with all that is known of them."""

import sqlite3
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from scout.core.decision import KEPT_CHOICES, Choice, Decision
from scout.core.home import as_one, in_order
from scout.core.listing import Listing
from scout.core.verdict import Outcome, Verdict
from scout.store.database import Database
from scout.store.decisions import read_decision
from scout.store.homes import Joined, read_joined, where_is
from scout.store.listings import read_listing
from scout.store.matches import ALONE_AGAINST, read_verdict


class Tab(StrEnum):
    """The three drawers of the inbox. None of them holds what the user already sorted."""

    NEW = "new"  # « Nouvelles »
    STOCK = "stock"  # « Déjà en ligne » : there before the search was
    DISCARDED = "discarded"  # « Écartées par Scout »


@dataclass(frozen=True, slots=True, kw_only=True)
class Estate:
    """One property as a page shows it."""

    id: int
    listings: tuple[Listing, ...]  # at least one, ``in_order``: the first speaks for the home
    verdicts: Mapping[int, Verdict]  # by search
    decision: Decision | None = None
    joined: Mapping[int, Joined] = field(default_factory=dict)  # by listing, when it has several

    @property
    def whole(self) -> Listing:
        """All that its listings say of the home."""
        return as_one(self.listings)

    def tab(self, search_id: int) -> Tab | None:
        """The drawer that holds it, or would without its decision: same rule as ``_INBOX``.
        None when it is no concern of this search, or no longer online."""
        verdict = self.verdicts.get(search_id)
        online = [listing for listing in self.listings if listing.withdrawn_at is None]
        if verdict is None or not online:
            return None
        if verdict.outcome is Outcome.DISCARDED:
            return Tab.DISCARDED
        return Tab.STOCK if any(listing.starting_stock for listing in online) else Tab.NEW


@dataclass(frozen=True, slots=True, kw_only=True)
class Drawer:
    estates: tuple[Estate, ...]
    total: int  # in this drawer, pages not shown included
    counts: Mapping[Tab, int]  # of the three drawers
    refusals: Mapping[str, int] = field(default_factory=dict)  # by criterion, for ``DISCARDED``


# One line per property still online, whatever the number of its listings. It arrived with the
# first of them: one more agency that sells a home doesn't make it new.
_INBOX = f"""
    WITH online AS (
        SELECT property_id, max(starting_stock) AS starting_stock, min(first_seen_at) AS arrived_at
        FROM listings WHERE withdrawn_at IS NULL GROUP BY property_id
    )
    SELECT m.property_id AS id, m.judgments, online.arrived_at, m.score, m.outcome,
        CASE WHEN m.outcome = '{Outcome.DISCARDED}' THEN '{Tab.DISCARDED}'
             WHEN online.starting_stock THEN '{Tab.STOCK}' ELSE '{Tab.NEW}' END AS tab
    FROM matches AS m JOIN online USING (property_id)
    WHERE m.search_id = ? AND m.property_id NOT IN (SELECT property_id FROM decisions)
"""  # noqa: S608, only names from this program

_IN_SIGHT = f"""
    WITH online AS (
        SELECT property_id, min(first_seen_at) AS arrived_at
        FROM listings WHERE withdrawn_at IS NULL GROUP BY property_id
    )
    SELECT property_id FROM (
        SELECT property_id, 0 AS place, decided_at AS moment
        FROM decisions WHERE choice IN ({", ".join("?" * len(KEPT_CHOICES))})
        UNION ALL
        SELECT m.property_id, iif(m.outcome = '{Outcome.KEPT}', 1, 2), online.arrived_at
        FROM matches AS m JOIN online USING (property_id)
        WHERE m.outcome <> '{Outcome.DISCARDED}'
            AND m.search_id IN (SELECT id FROM searches WHERE active)
            AND m.property_id NOT IN (SELECT property_id FROM decisions)
    )
    GROUP BY property_id ORDER BY min(place), max(moment) DESC, property_id DESC
"""  # noqa: S608, only names from this program


class Board:
    def __init__(self, database: Database) -> None:
        self._database = database

    def inbox(
        self,
        search_id: int,
        tab: Tab,
        *,
        because: str | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> Drawer:
        """One drawer of a search: the last day ahead, and in each day what suits best:
        nothing left to check, then the best score. A day is the one of this computer's
        clock, as on the pages.

        ``refusals`` counts, for each criterion, the properties that it alone
        discarded: that is how a criterion too strict shows. ``because`` keeps only
        the ones of that criterion.
        """
        with self._database.read() as connection:
            rows = connection.execute(
                f"SELECT tab, count(*) FROM ({_INBOX}) GROUP BY tab",  # noqa: S608
                (search_id,),
            )
            counts = dict.fromkeys(Tab, 0) | {Tab(name): count for name, count in rows}
            refusals = {}
            if tab is Tab.DISCARDED:
                rows = connection.execute(
                    f"SELECT ({ALONE_AGAINST}) AS key, count(*) AS estates FROM ({_INBOX})"  # noqa: S608
                    " WHERE key IS NOT NULL GROUP BY key ORDER BY estates DESC, key",
                    (search_id,),
                )
                refusals = {row["key"]: row["estates"] for row in rows}
            rows = connection.execute(
                f"SELECT id FROM ({_INBOX})"  # noqa: S608
                f" WHERE tab = ? AND (? IS NULL OR ({ALONE_AGAINST}) = ?)"
                f" ORDER BY date(arrived_at, 'localtime') DESC, outcome <> '{Outcome.KEPT}',"
                " score DESC NULLS LAST, arrived_at DESC, id DESC"
                " LIMIT ? OFFSET ?",
                (search_id, tab, because, because, limit, offset),
            ).fetchall()
            return Drawer(
                estates=tuple(_estate(connection, row["id"]) for row in rows),
                total=counts[tab] if because is None else refusals.get(because, 0),
                counts=counts,
                refusals=refusals,
            )

    def decided(
        self,
        choices: Collection[Choice],
        *,
        loved: bool = False,
        limit: int = 30,
        offset: int = 0,
    ) -> list[Estate]:
        """Properties the user sorted this way, the last sorted ahead. Withdrawn ones included.
        ``loved``: only those with a heart."""
        with self._database.read() as connection:
            rows = connection.execute(
                f"SELECT property_id FROM decisions WHERE choice IN ({_marks(choices)})"  # noqa: S608
                " AND loved >= ? ORDER BY decided_at DESC, property_id DESC LIMIT ? OFFSET ?",
                (*choices, loved, limit, offset),
            ).fetchall()
            return [_estate(connection, row["property_id"]) for row in rows]

    def choices(self) -> Mapping[Choice, int]:
        """How many properties the user sorted each way."""
        with self._database.read() as connection:
            rows = connection.execute("SELECT choice, count(*) FROM decisions GROUP BY choice")
            return dict.fromkeys(Choice, 0) | {Choice(name): count for name, count in rows}

    def hearts(self) -> int:
        """How many properties have one, whatever their step."""
        with self._database.read() as connection:
            return connection.execute("SELECT count(*) FROM decisions WHERE loved").fetchone()[0]

    def estate(self, property_id: int) -> Estate | None:
        """This property, or the one that shows its home now: ``id`` says which."""
        with self._database.read() as connection:
            home = where_is(connection, property_id)
            return None if home is None else _estate(connection, home)

    def in_sight(self, limit: int = 200, offset: int = 0) -> list[tuple[Listing, ...]]:
        """The listings of each home worth knowing more of, ``in_order``: those that the user
        follows, then those that an active search keeps, then those that it leaves to check.
        The last to come first."""
        with self._database.read() as connection:
            rows = connection.execute(
                f"{_IN_SIGHT} LIMIT ? OFFSET ?", (*KEPT_CHOICES, limit, offset)
            ).fetchall()
            return [_listings(connection, row["property_id"]) for row in rows]

    def for_sale(self, after: int = 0, limit: int = 500) -> list[tuple[Listing, ...]]:
        """The listings of each home that has one online, ``in_order``, by property. For the
        next batch, ``after`` is the last property."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT DISTINCT property_id FROM listings WHERE withdrawn_at IS NULL"
                " AND property_id > ? ORDER BY property_id LIMIT ?",
                (after, limit),
            ).fetchall()
            return [_listings(connection, row["property_id"]) for row in rows]


def _estate(connection: sqlite3.Connection, property_id: int) -> Estate:
    listings = _listings(connection, property_id)
    verdicts = connection.execute(
        "SELECT * FROM matches WHERE property_id = ? ORDER BY search_id", (property_id,)
    ).fetchall()
    several = len(listings) > 1
    return Estate(
        id=property_id,
        listings=listings,
        verdicts={row["search_id"]: read_verdict(row) for row in verdicts},
        decision=read_decision(connection, property_id),
        joined=read_joined(connection, [one.id for one in listings]) if several else {},
    )


def _listings(connection: sqlite3.Connection, property_id: int) -> tuple[Listing, ...]:
    rows = connection.execute("SELECT * FROM listings WHERE property_id = ?", (property_id,))
    return in_order([read_listing(connection, row) for row in rows.fetchall()])


def _marks(values: Collection[object]) -> str:
    return ", ".join("?" * len(values))
