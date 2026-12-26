"""What Scout concludes about each property, for each search."""

import json
import sqlite3
from collections.abc import Collection, Iterable, Mapping
from datetime import datetime

from scout.core.clock import to_text
from scout.core.codec import to_plain
from scout.core.decision import KEPT_CHOICES
from scout.core.listing import Listing
from scout.core.verdict import Judgment, Outcome, Verdict, shortcomings, wish_of
from scout.store.database import Database, decode

TRIES = 3
"""How many times Claude is asked about a listing in vain before Scout leaves it alone."""

KEPT = ", ".join(f"'{choice}'" for choice in KEPT_CHOICES)
"""The choices of the user that keep a property, for a query."""

ALONE_AGAINST = f"""
    SELECT min(json_extract(j.value, '$.key')) FROM json_each(judgments) AS j
    WHERE json_extract(j.value, '$.level') = 'required'
        AND json_extract(j.value, '$.finding') <> 'met'
        AND (json_extract(j.value, '$.finding') = 'not_met' OR json_extract(j.value, '$.strict'))
        AND outcome = '{Outcome.DISCARDED}'
    HAVING count(*) = 1
"""  # noqa: S608, only names from this program
"""For a line of ``matches``: the criterion without which the property would have been kept."""


_UNWEIGHED = f"""
    SELECT property_id FROM matches JOIN listings USING (property_id)
    WHERE search_id = ? AND (weighed_at IS NULL OR wishes_left > 0) AND weigh_tries < {TRIES}
        AND outcome <> '{Outcome.DISCARDED}' AND withdrawn_at IS NULL AND read_at IS NOT NULL
        AND property_id NOT IN (SELECT property_id FROM decisions WHERE choice NOT IN ({KEPT}))
    GROUP BY property_id
    ORDER BY weigh_tries, min(starting_stock), max(first_seen_at) DESC, property_id DESC LIMIT ?
"""  # noqa: S608, only names from this program

_GIVEN_UP = f"""
    SELECT property_id FROM matches JOIN listings USING (property_id)
    WHERE search_id = ? AND property_id IN (SELECT value FROM json_each(?))
        AND withdrawn_at IS NULL AND (weigh_tries >= {TRIES} OR read_tries >= {TRIES})
"""  # noqa: S608, only names from this program


class Matches:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, search_id: int, verdicts: Mapping[int, Verdict | None], now: datetime) -> int:
        """Keep these conclusions, by property. Returns how many were not already there.

        None means that the property is no concern of this search, and removes the
        conclusion it had. ``judged_at`` moves only when the conclusion changes. A search
        deleted meanwhile is left alone.

        The sentence of Claude is not in ``verdicts``: see ``weighed``. The one already there
        stays for as long as the home has the same ``shortcomings``. Otherwise, it would speak
        of what is no longer so, and the property is to be weighed again. It is as well when
        the search has a wish on which Claude has no opinion yet.
        """
        with self._database.write() as connection:
            held = connection.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,))
            if held.fetchone() is None:
                return 0
            before = {
                row["property_id"]: row
                for row in connection.execute(
                    "SELECT property_id, outcome, judgments, score FROM matches WHERE search_id = ?"
                    " AND property_id IN (SELECT value FROM json_each(?))",
                    (search_id, json.dumps(list(verdicts))),
                )
            }
            connection.executemany(
                "DELETE FROM matches WHERE search_id = ? AND property_id = ?",
                [(search_id, home) for home in before if verdicts[home] is None],
            )
            changed = 0
            for home, verdict in verdicts.items():
                if verdict is None:
                    continue
                conclusion = (
                    verdict.outcome.value,
                    json.dumps(to_plain(verdict.judgments)),
                    verdict.score,
                )
                last = before.get(home)
                if last is not None and tuple(last)[1:] == conclusion:
                    continue
                changed += 1
                wishes = _wishes(verdict.judgments)
                connection.execute(
                    "INSERT INTO matches"
                    " (search_id, property_id, outcome, judgments, score, judged_at, wishes_left)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET"
                    " outcome = excluded.outcome, judgments = excluded.judgments,"
                    " score = excluded.score, judged_at = excluded.judged_at,"
                    " wishes_left = excluded.wishes_left",
                    (
                        search_id,
                        home,
                        *conclusion,
                        to_text(now),
                        _wishes_left(connection, home, wishes),
                    ),
                )
                was = _judgments(last) if last is not None else verdict.judgments
                again = None
                if shortcomings(was) != shortcomings(verdict.judgments):
                    again = "summary = NULL, weighed_at = NULL, weigh_tries = 0"
                elif wishes - _wishes(was):
                    again = "weigh_tries = 0"
                if again:
                    connection.execute(
                        f"UPDATE matches SET {again} WHERE search_id = ? AND property_id = ?",  # noqa: S608, only words from this program
                        (search_id, home),
                    )
            return changed

    def unweighed(self, search_id: int, limit: int) -> list[int]:
        """The properties that Claude has yet to weigh for this search, the news first, and
        last those already asked about in vain: they have no sentence, or a wish without an
        opinion.

        Online, already read, not discarded by the search nor by the user. One that Claude
        left without an answer ``TRIES`` times is left alone, until something changes.
        """
        with self._database.read() as connection:
            rows = connection.execute(_UNWEIGHED, (search_id, limit)).fetchall()
        return [row["property_id"] for row in rows]

    def weighed(
        self,
        search_id: int,
        listing: Listing,
        judgments: Iterable[Judgment],
        summary: str | None,
        now: datetime,
    ) -> bool:
        """Keep the sentence of Claude. None: it gave none that can be shown, and the one
        already there stays. ``save`` removes it as soon as it is no longer true.

        ``listing`` and ``judgments`` are what it was shown. False, and nothing is kept, when
        the text of this listing or the ``shortcomings`` of the home are others by now: it is
        to be weighed again. The opinions of Claude are to be saved first.
        """
        home = listing.property_id
        with self._database.write() as connection:
            row = connection.execute(
                "SELECT judgments FROM matches WHERE search_id = ? AND property_id = ?",
                (search_id, home),
            ).fetchone()
            if row is None or not same_text(connection, listing):
                return False
            judged = _judgments(row)
            if shortcomings(judged) != shortcomings(judgments):
                return False
            connection.execute(
                "UPDATE matches SET summary = coalesce(?, summary), weighed_at = ?,"
                " weigh_tries = 0, wishes_left = ? WHERE search_id = ? AND property_id = ?",
                (
                    summary,
                    to_text(now),
                    _wishes_left(connection, home, _wishes(judged)),
                    search_id,
                    home,
                ),
            )
        return True

    def not_weighed(self, search_id: int, properties: Iterable[int]) -> None:
        """Claude was asked about these, and gave nothing back."""
        with self._database.write() as connection:
            connection.executemany(
                "UPDATE matches SET weigh_tries = weigh_tries + 1"
                " WHERE search_id = ? AND property_id = ?",
                [(search_id, home) for home in properties],
            )

    def given_up(self, search_id: int, properties: Iterable[int]) -> set[int]:
        """Those that Claude failed too often to read, or to weigh for this search."""
        with self._database.read() as connection:
            rows = connection.execute(_GIVEN_UP, (search_id, json.dumps(list(properties))))
            return {row["property_id"] for row in rows}

    def one_more_try(self) -> None:
        """For what was given up, to be read or to be weighed: Scout may have been updated."""
        with self._database.write() as connection:
            for table, tries in (("listings", "read_tries"), ("matches", "weigh_tries")):
                connection.execute(
                    f"UPDATE {table} SET {tries} = {TRIES - 1} WHERE {tries} >= {TRIES}"  # noqa: S608, only names from this program
                )

    def of(self, property_id: int) -> dict[int, Verdict]:
        """By search, active or not."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM matches WHERE property_id = ? ORDER BY search_id", (property_id,)
            ).fetchall()
        return {row["search_id"]: read_verdict(row) for row in rows}


def read_verdict(row: sqlite3.Row) -> Verdict:
    return decode(
        Verdict,
        {
            "outcome": row["outcome"],
            "judgments": json.loads(row["judgments"]),
            "score": row["score"],
            "summary": row["summary"],
        },
    )


def same_text(connection: sqlite3.Connection, listing: Listing) -> bool:
    """Whether the stored one still says what this one says: Claude takes its time."""
    query = "SELECT title, description FROM listings WHERE id = ?"
    row = connection.execute(query, (listing.id,)).fetchone()
    return row is not None and tuple(row) == (listing.title, listing.description)


def _judgments(row: sqlite3.Row) -> tuple[Judgment, ...]:
    return decode(tuple[Judgment, ...], json.loads(row["judgments"]))


def _wishes(judgments: Iterable[Judgment]) -> set[str]:
    return {wish for one in judgments if (wish := wish_of(one.key)) is not None}


def _wishes_left(connection: sqlite3.Connection, home: int, wishes: Collection[str]) -> int:
    """How many of these Claude has yet to give an opinion on, for this property."""
    query = (
        "SELECT count(DISTINCT wish) FROM opinions JOIN listings ON listings.id = listing_id"
        " WHERE property_id = ? AND wish IN (SELECT value FROM json_each(?))"
    )
    (known,) = connection.execute(query, (home, json.dumps(list(wishes)))).fetchone()
    return len(wishes) - known
