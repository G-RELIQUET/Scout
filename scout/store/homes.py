"""Which listings are about the same home. They share one property."""

import json
import sqlite3
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from itertools import product

from scout.core.clock import to_text
from scout.core.listing import Listing
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.verdict import Outcome
from scout.store.database import Database
from scout.store.listings import IS_KNOWN, read_listing
from scout.store.matches import KEPT, NO_LONGER_WANTED, TRIES, same_text
from scout.store.sources import GIVEN_TO_CLAUDE

_RANKS = {judge: rank for rank, judge in enumerate(Judge)}
_NOT_THE_SAME = (Likeness.UNLIKELY, Likeness.DIFFERENT)
_CLOSE = 0.85
"""The smaller of two prices, or of two areas, is at least this much of the larger one. Else two
agencies speak of two homes, whatever else they say."""

_ALIKE = f"""
    SELECT * FROM listings
    WHERE id IN (
            SELECT listing_id FROM listing_towns WHERE insee IN (SELECT value FROM json_each(:here))
            UNION SELECT facts.listing_id FROM facts JOIN listing_towns USING (listing_id)
                WHERE name = 'land_area' AND CAST(value AS REAL) = :plot
                    AND insee IN (SELECT value FROM json_each(:around))
        )
        AND EXISTS (
            SELECT 1 FROM prices WHERE listing_id = listings.id AND price BETWEEN :cheap AND :dear
        )
        AND {IS_KNOWN} AND property_id <> :home
        AND (
            :area IS NULL
            OR NOT EXISTS (SELECT 1 FROM facts WHERE listing_id = listings.id AND name = :area)
            OR EXISTS (
                SELECT 1 FROM facts WHERE listing_id = listings.id AND name = :area
                    AND CAST(value AS REAL) BETWEEN :small AND :large
            )
        )
    ORDER BY id
"""  # noqa: S608, only names from this program

_FOR_CLAUDE = f"""
    SELECT id FROM listings
    WHERE withdrawn_at IS NULL AND read_at IS NOT NULL AND description <> '' AND {GIVEN_TO_CLAUDE}
        AND property_id NOT IN ({NO_LONGER_WANTED}) AND property_id IN (
            SELECT property_id FROM decisions
            UNION SELECT matches.property_id FROM matches JOIN searches ON searches.id = search_id
                WHERE searches.active AND outcome <> '{Outcome.DISCARDED}'
        )
"""  # noqa: S608, only names from this program
_DOUBTS = f"""
    SELECT one, other FROM pairs
    JOIN listings AS a ON a.id = one JOIN listings AS b ON b.id = other
    WHERE likeness = '{Likeness.UNSURE}' AND judge = '{Judge.RULES}' AND tries < {TRIES}
        AND a.property_id <> b.property_id
        AND +one IN ({_FOR_CLAUDE}) AND +other IN ({_FOR_CLAUDE})
        AND NOT (
            a.property_id IN (SELECT property_id FROM decisions)
            AND b.property_id IN (SELECT property_id FROM decisions)
        )
    ORDER BY tries, odds DESC, one, other LIMIT ?
"""  # noqa: S608, only names from this program
"""Without the ``+``, SQLite tries each of these listings with all the others: 24 seconds for
12 000 of them, and the loop asks every ten seconds."""

_APART = """
    SELECT one, other FROM pairs
    JOIN listings AS a ON a.id = one JOIN listings AS b ON b.id = other
    WHERE likeness = :apart
        AND (a.property_id, b.property_id) IN (VALUES (:one, :other), (:other, :one))
"""
_TAKEN_APART = """
    WITH ours AS (SELECT id FROM listings WHERE property_id = :home)
    SELECT id, source, property_id FROM listings
    WHERE id IN (
        SELECT other FROM pairs WHERE one IN ours AND judge = :user AND likeness = :apart
        UNION SELECT one FROM pairs WHERE other IN ours AND judge = :user AND likeness = :apart
    )
    ORDER BY property_id, id
"""


@dataclass(frozen=True, slots=True)
class Joined:
    """Why a listing is shown with another one."""

    judge: Judge
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Apart:
    """Another home, that the user has told apart from one."""

    home: int  # its property
    sources: Mapping[int, str]  # of its listings that were with those of the first, by their id


class Homes:
    def __init__(self, database: Database) -> None:
        self._database = database

    def to_compare(self, limit: int) -> list[Listing]:
        """Those to hold against the others: online, their page read or known by an alert, and
        changed since the last time. The first that Scout knew ahead, for the same home to stay
        the same."""
        with self._database.read() as connection:
            rows = connection.execute(
                f"SELECT * FROM listings WHERE compared_at IS NULL AND {IS_KNOWN}"  # noqa: S608
                " AND withdrawn_at IS NULL ORDER BY id LIMIT ?",
                (limit,),
            ).fetchall()
            return [read_listing(connection, row) for row in rows]

    def compared(self, listing: Listing, towns: Collection[str], now: datetime) -> None:
        """It was held against all the others, as it is now. ``towns``: all those where it may
        be. From now on, the others that may be there too find it with ``alike``."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE listings SET compared_at = ? WHERE id = ?", (to_text(now), listing.id)
            )
            connection.execute("DELETE FROM listing_towns WHERE listing_id = ?", (listing.id,))
            connection.executemany(
                "INSERT INTO listing_towns (listing_id, insee) VALUES (?, ?)",
                [(listing.id, insee) for insee in sorted(towns)],
            )

    def forget(self, listing: Listing) -> None:
        """What rules thought of it beside those of other homes, before they look again."""
        with self._database.write() as connection:
            connection.execute(
                "DELETE FROM pairs WHERE (one = :id OR other = :id) AND judge = :rules"
                " AND (SELECT property_id FROM listings WHERE id = one)"
                " <> (SELECT property_id FROM listings WHERE id = other)",
                {"id": listing.id, "rules": Judge.RULES},
            )

    def alike(
        self, listing: Listing, here: Collection[str], around: Collection[str]
    ) -> list[Listing]:
        """Those of other homes that may be about the same one: already ``compared``, in one of
        these towns ``here``, about the same price now or before, about the same area. Or in a
        town ``around``, when its plot is the same too.

        Withdrawn ones included: an agency often lists again what it has just taken down, and
        the user has sorted it already. A listing without a price looks like none.
        """
        known = listing.known
        if known.price is None:
            return []
        name, area = ("living_area", known.living_area)
        if area is None:
            name, area = ("land_area", known.land_area)
        with self._database.read() as connection:
            rows = connection.execute(
                _ALIKE,
                {
                    "home": listing.property_id,
                    "here": json.dumps(sorted(here)),
                    "around": json.dumps(sorted(around)),
                    "plot": known.land_area,
                    "cheap": known.price * _CLOSE,
                    "dear": known.price / _CLOSE,
                    "area": None if area is None else name,
                    "small": (area or 0) * _CLOSE,
                    "large": (area or 0) / _CLOSE,
                },
            ).fetchall()
            return [read_listing(connection, row) for row in rows]

    def are_linked(self, one: Listing, other: Listing) -> bool:
        """Whether rules, Claude or the user have found that these two are the same home. Else,
        when they are shown together, it is because of a third listing."""
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT 1 FROM pairs WHERE one = ? AND other = ? AND likeness = ?",
                (min(one.id, other.id), max(one.id, other.id), Likeness.SAME),
            ).fetchone()
        return row is not None

    def settle(
        self, one: Listing, other: Listing, found: Comparison, judge: Judge, now: datetime
    ) -> set[int]:
        """Keep what ``judge``, rules or Claude, found of two listings, and draw the consequence.

        - ``SAME``: they are put under one property, with all those already there. The one
          that carries a choice of the user stays, else the oldest. They stay apart all the
          same when somebody said that two of these listings are two homes, or when the user
          has sorted both: no choice is ever dropped. Nor does Claude alone put a listing
          behind a home that the user no longer wants: it would go out of their sight.
        - ``DIFFERENT``: one of them leaves the property that they shared, the last to have
          come there, with those that were only there through it. The choice of the user stays
          where it was made.
        - ``UNLIKELY``: the same, unless others still link them.
        - ``UNSURE``: they are left as they are, and Claude may be asked: see ``doubts``.

        What the user says is never questioned. What Claude says holds against the rules,
        unless a fact found since sets the two homes apart: a doubt keeps two listings apart.
        Nothing is kept when the text of one of them is no longer the one that was compared.

        Returns the properties to judge again. None of them: nothing has moved.
        """
        with self._database.write() as connection:
            if not (same_text(connection, one) and same_text(connection, other)):
                return set()
            homes = _homes_of(connection, (one.id, other.id))
            home, together = homes[one.id], len(set(homes.values())) == 1
            joins = found.likeness is Likeness.SAME and not together
            if joins and judge is Judge.CLAUDE and _is_beyond_claude(connection, *homes.values()):
                return set()  # nothing kept: to be asked again, if the user changes their mind
            if not _keep(connection, one.id, other.id, found, judge, now):
                return set()
            if joins:
                stays = _join(connection, *homes.values(), judge)
                return set() if stays is None else {stays}
            if found.likeness in _NOT_THE_SAME and together:
                leaving = _who_leaves(connection, home, one.id, other.id, found.likeness)
                return {home, _take_out(connection, leaving, home, now)} if leaving else set()
        return set()

    def separate(self, listing_id: int, home: int, now: datetime) -> int | None:
        """The user says that this listing is about another home than those it is shown with.

        Returns the property where it is now: the one it had at first, or a new one. The choice
        of the user stays with the others. None, and nothing changes, when it is not in this
        ``home`` with others, or no longer: the page that they look at is too old. Until the
        loop judges both homes again, the new one has the same verdicts.
        """
        with self._database.write() as connection:
            if _homes_of(connection, (listing_id,)).get(listing_id) != home:
                return None
            rows = connection.execute(
                "SELECT id FROM listings WHERE property_id = ? AND id <> ?", (home, listing_id)
            ).fetchall()
            if not rows:
                return None
            for row in rows:
                apart = Comparison(Likeness.DIFFERENT)
                _keep(connection, listing_id, row["id"], apart, Judge.USER, now)
            return _take_out(connection, [listing_id], home, now)

    def taken_apart(self, home: int) -> list[Apart]:
        """The homes that the user has separated from this one, wherever they did it: a click
        too fast is seen and taken back from either page, days later."""
        with self._database.read() as connection:
            rows = connection.execute(
                _TAKEN_APART,
                {"home": home, "user": Judge.USER, "apart": Likeness.DIFFERENT},
            ).fetchall()
        found: dict[int, dict[int, str]] = {}
        for row in rows:
            found.setdefault(row["property_id"], {})[row["id"]] = row["source"]
        return [Apart(other, sources) for other, sources in found.items()]

    def put_back(self, listing_id: int, home: int, now: datetime) -> int | None:
        """The user takes ``separate`` back: this listing is about that home after all, with
        all those that it is shown with.

        Returns the property where all of them are now. None, and nothing changes, when one of
        them is not there, or when the user has sorted both since: a choice would be dropped.
        """
        with self._database.write() as connection:
            now_at = _homes_of(connection, (listing_id,)).get(listing_id)
            home = where_is(connection, home)
            rows = connection.execute(
                "SELECT id FROM listings WHERE property_id = ?", (home,)
            ).fetchall()
            if now_at is None or not rows:
                return None
            if now_at == home:
                return home
            if _both_sorted(connection, now_at, home):
                return None
            told_apart = connection.execute(
                f"{_APART} AND judge = :user",
                {"apart": Likeness.DIFFERENT, "one": now_at, "other": home, "user": Judge.USER},
            )
            same = {(listing_id, row["id"]) for row in rows} | set(map(tuple, told_apart))
            for one, other in same:
                _keep(connection, one, other, Comparison(Likeness.SAME), Judge.USER, now)
            return _join(connection, now_at, home, Judge.USER)

    def tell_apart(self, one: int, other: int, now: datetime) -> bool:
        """The user says that these two, which Scout wondered about, are not the same home.

        False, and nothing changes, when one of them is not there, or when they are together by
        now: ``separate`` is for that.
        """
        with self._database.write() as connection:
            homes = [where_is(connection, home) for home in (one, other)]
            if None in homes or homes[0] == homes[1]:
                return False
            query = "SELECT id FROM listings WHERE property_id = ?"
            ours, theirs = (connection.execute(query, (home,)).fetchall() for home in homes)
            for mine, his in product(ours, theirs):
                apart = Comparison(Likeness.DIFFERENT)
                _keep(connection, mine["id"], his["id"], apart, Judge.USER, now)
            return True

    def doubts(self, limit: int) -> list[tuple[Listing, Listing]]:
        """Pairs that only their texts can tell apart, the most promising ahead.

        Both online, read by Claude, from sites that let it, and of interest to the user: two
        listings that nobody will look at are not worth a question. Nor is one that looks like
        a home that the user no longer wants: ``settle`` would leave it apart.
        """
        with self._database.read() as connection:
            rows = connection.execute(_DOUBTS, (limit,)).fetchall()
            query = "SELECT * FROM listings WHERE id = ?"
            return [
                tuple(
                    read_listing(connection, connection.execute(query, (listing_id,)).fetchone())
                    for listing_id in (row["one"], row["other"])
                )
                for row in rows
            ]

    def not_compared(self, one: int, other: int) -> None:
        """Claude was asked about these two, and gave nothing back."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE pairs SET tries = tries + 1 WHERE one = ? AND other = ?",
                (min(one, other), max(one, other)),
            )


def where_is(connection: sqlite3.Connection, home: int) -> int | None:
    """The property that shows this home now: itself, or the one its listing was put with."""
    row = connection.execute(
        "SELECT CASE WHEN EXISTS (SELECT 1 FROM listings WHERE property_id = p.id) THEN p.id"
        " ELSE (SELECT property_id FROM listings WHERE id = p.listing_id) END AS id"
        " FROM properties AS p WHERE p.id = ?",
        (home,),
    ).fetchone()
    return None if row is None else row["id"]


def read_joined(connection: sqlite3.Connection, listing_ids: Iterable[int]) -> dict[int, Joined]:
    """For each of these listings of one home, why it is there. The best reason of all."""
    rows = connection.execute(
        "WITH ours AS (SELECT value AS id FROM json_each(?))"
        " SELECT one, other, judge, reasons FROM pairs"
        " WHERE likeness = ? AND one IN ours AND other IN ours",
        (json.dumps(list(listing_ids)), Likeness.SAME),
    ).fetchall()
    found: dict[int, Joined] = {}
    for row in rows:
        why = Joined(Judge(row["judge"]), tuple(json.loads(row["reasons"])))
        for listing_id in (row["one"], row["other"]):
            held = found.get(listing_id)
            if held is None or _worth(why) > _worth(held):
                found[listing_id] = why
    return found


def _worth(why: Joined) -> tuple[bool, int]:
    return bool(why.reasons), _RANKS[why.judge]


def _homes_of(connection: sqlite3.Connection, listing_ids: Iterable[int]) -> Mapping[int, int]:
    rows = connection.execute(
        "SELECT id, property_id FROM listings WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(list(listing_ids)),),
    )
    return {row["id"]: row["property_id"] for row in rows}


def _keep(
    connection: sqlite3.Connection,
    one: int,
    other: int,
    found: Comparison,
    judge: Judge,
    now: datetime,
) -> bool:
    """Write it down, unless somebody more trusted has already settled it. False: they have.

    Rules only write what may bring two listings together: there would be thousands of others,
    and they find them again.
    """
    first, second = min(one, other), max(one, other)
    held = connection.execute(
        "SELECT likeness, judge FROM pairs WHERE one = ? AND other = ?", (first, second)
    ).fetchone()
    if held is not None and _RANKS[Judge(held["judge"])] > _RANKS[judge]:
        was = Likeness(held["likeness"])
        # Claude could not tell, or a fact found since speaks against what it thought.
        proven = found.likeness in (Likeness.SAME, Likeness.DIFFERENT)
        moves = proven and was not in (found.likeness, Likeness.DIFFERENT)
        if held["judge"] == Judge.USER or not moves:
            return False
    if judge is Judge.RULES and found.likeness in _NOT_THE_SAME:
        connection.execute("DELETE FROM pairs WHERE one = ? AND other = ?", (first, second))
        return True
    connection.execute(
        "INSERT INTO pairs (one, other, likeness, judge, reasons, odds, judged_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET likeness = excluded.likeness,"
        " judge = excluded.judge, reasons = excluded.reasons, odds = excluded.odds,"
        " judged_at = excluded.judged_at",
        (first, second, found.likeness, judge, json.dumps(found.reasons), found.odds, to_text(now)),
    )
    return True


def _who_leaves(
    connection: sqlite3.Connection, home: int, one: int, other: int, found: Likeness
) -> list[int]:
    """One of these two, that no longer go together, and those that it alone links to the home.

    Nobody when nothing sets them apart, and others still link them. The listing that the
    property was made for stays, with all that it holds.
    """
    links = connection.execute(
        "SELECT one, other FROM pairs WHERE likeness = :same"
        " AND one IN (SELECT id FROM listings WHERE property_id = :home)"
        " AND other IN (SELECT id FROM listings WHERE property_id = :home)",
        {"same": Likeness.SAME, "home": home},
    ).fetchall()
    if found is Likeness.UNLIKELY and other in _linked(links, one):
        return []
    (first,) = connection.execute(
        "SELECT listing_id FROM properties WHERE id = ?", (home,)
    ).fetchone()
    stays, leaves = (one, other) if first in _linked(links, one, {other}) else (other, one)
    return sorted(_linked(links, leaves, _linked(links, stays, {leaves})))


def _linked(
    links: Collection[sqlite3.Row], listing_id: int, without: Collection[int] = ()
) -> set[int]:
    """All those that go with this one, from one link to the next. Itself included."""
    found, ahead = {listing_id}, [listing_id]
    while ahead:
        here = ahead.pop()
        for one, other in links:
            if here in (one, other):
                there = other if one == here else one
                if there not in found and there not in without:
                    found.add(there)
                    ahead.append(there)
    return found


def _join(connection: sqlite3.Connection, one: int, other: int, judge: Judge) -> int | None:
    """Returns the property where all of them are now. None: they have to stay apart."""
    if _both_sorted(connection, one, other):
        return None
    if judge is not Judge.USER and _set_apart(connection, one, other):
        return None
    sorted_one = connection.execute(
        "SELECT property_id FROM decisions WHERE property_id IN (?, ?)", (one, other)
    ).fetchone()
    stays = min(one, other) if sorted_one is None else sorted_one["property_id"]
    leaves = other if stays == one else one
    # What the search makes of the one for sale: the other one may have been too dear.
    if _is_for_sale(connection, leaves) and not _is_for_sale(connection, stays):
        connection.execute("DELETE FROM matches WHERE property_id = ?", (stays,))
        connection.execute(
            "UPDATE matches SET property_id = ? WHERE property_id = ?", (stays, leaves)
        )
    connection.execute("UPDATE listings SET property_id = ? WHERE property_id = ?", (stays, leaves))
    connection.execute("DELETE FROM matches WHERE property_id = ?", (leaves,))
    # Its sentence and what Claude made of the wishes came from some of its texts only.
    connection.execute(
        "UPDATE matches SET weighed_at = NULL, weigh_tries = 0 WHERE property_id = ?", (stays,)
    )
    return stays


def _is_for_sale(connection: sqlite3.Connection, home: int) -> bool:
    query = "SELECT 1 FROM listings WHERE property_id = ? AND withdrawn_at IS NULL LIMIT 1"
    return connection.execute(query, (home,)).fetchone() is not None


def _both_sorted(connection: sqlite3.Connection, one: int, other: int) -> bool:
    (choices,) = connection.execute(
        "SELECT count(*) FROM decisions WHERE property_id IN (?, ?)", (one, other)
    ).fetchone()
    return choices == 2


def _is_beyond_claude(connection: sqlite3.Connection, one: int, other: int) -> bool:
    """Whether the user has sorted both homes, or no longer wants one of them. Claude was asked
    before: such a pair is not in ``_DOUBTS``."""
    choices, unwanted = connection.execute(
        f"SELECT count(*), max(choice NOT IN ({KEPT})) FROM decisions WHERE property_id IN (?, ?)",  # noqa: S608, only names from this program
        (one, other),
    ).fetchone()
    return choices == 2 or bool(unwanted)


def _set_apart(connection: sqlite3.Connection, one: int, other: int) -> bool:
    """Whether a listing of one home was said to be about another home than one of the other."""
    row = connection.execute(
        f"{_APART} LIMIT 1", {"apart": Likeness.DIFFERENT, "one": one, "other": other}
    ).fetchone()
    return row is not None


def _take_out(
    connection: sqlite3.Connection, leaving: Collection[int], home: int, now: datetime
) -> int:
    """Give these listings a property of their own: the one that the first had, unless others
    are in it."""
    listing_id, *_ = leaving
    row = connection.execute(
        "SELECT id FROM properties WHERE listing_id = ? AND id NOT IN"
        " (SELECT property_id FROM listings) AND id NOT IN (SELECT property_id FROM decisions)"
        " ORDER BY id LIMIT 1",
        (listing_id,),
    ).fetchone()
    if row is not None:
        alone = row["id"]
    else:
        alone = connection.execute(
            "INSERT INTO properties (created_at, listing_id) VALUES (?, ?)",
            (to_text(now), listing_id),
        ).lastrowid
    connection.executemany(
        "UPDATE listings SET property_id = ? WHERE id = ?", [(alone, one) for one in leaving]
    )
    # From now on, the oldest that is left stands for the home: its address leads there, and the
    # choice of the user stays with it.
    connection.execute(
        "UPDATE properties SET listing_id ="
        " (SELECT min(id) FROM listings WHERE property_id = :home) WHERE id = :home"
        " AND listing_id NOT IN (SELECT id FROM listings WHERE property_id = :home)",
        {"home": home},
    )
    # What Claude wrote of the home came from texts that no longer go together.
    connection.execute(
        "UPDATE matches SET summary = NULL, weighed_at = NULL, weigh_tries = 0"
        " WHERE property_id = ?",
        (home,),
    )
    connection.execute(
        "INSERT OR REPLACE INTO matches"
        " (search_id, property_id, outcome, judgments, score, judged_at, wishes_left)"
        " SELECT search_id, ?, outcome, judgments, score, judged_at, wishes_left"
        " FROM matches WHERE property_id = ?",
        (alone, home),
    )
    return alone
