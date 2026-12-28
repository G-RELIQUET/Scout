"""The user's own choices. Nothing the loop does may change or delete one.

A property may have been put with another one since its page was opened: what is decided there
goes to the one that shows this home now. Unless the user has sorted that one: nobody sees on an
old page what it would replace.
"""

import sqlite3

from scout.core.codec import to_plain
from scout.core.decision import CHOICE_LABELS, Decision
from scout.core.errors import SortedAlreadyError
from scout.store.database import Database, decode
from scout.store.homes import where_is
from scout.store.notices import no_news


class Decisions:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, property_id: int, decision: Decision) -> int | None:
        """Replaces the one before. Returns the property that holds it: from now on, that is the
        one to speak of. None when there is no such property. ``SortedAlreadyError`` when it
        leads to another one that the user has sorted."""
        with self._database.write() as connection:
            home = _to_decide(connection, property_id)
            if home is not None:
                connection.execute(
                    "INSERT INTO decisions (property_id, choice, reason, note, loved, decided_at)"
                    " VALUES (:home, :choice, :reason, :note, :loved, :decided_at)"
                    " ON CONFLICT DO UPDATE SET choice = excluded.choice,"
                    " reason = excluded.reason, note = excluded.note, loved = excluded.loved,"
                    " decided_at = excluded.decided_at",
                    {**to_plain(decision), "home": home},
                )
                no_news(connection, home)  # even once it is back in the inbox
            return home

    def get(self, property_id: int) -> Decision | None:
        with self._database.read() as connection:
            return read_decision(connection, where_is(connection, property_id))

    def delete(self, property_id: int) -> None:
        """Back to the inbox, as if nothing had been decided. ``SortedAlreadyError`` as for
        ``save``."""
        with self._database.write() as connection:
            home = _to_decide(connection, property_id)
            connection.execute("DELETE FROM decisions WHERE property_id = ?", (home,))


def _to_decide(connection: sqlite3.Connection, property_id: int) -> int | None:
    """The property that shows this home now, if what is decided here may go there."""
    home = where_is(connection, property_id)
    if home != property_id and (there := read_decision(connection, home)) is not None:
        raise SortedAlreadyError(
            "Vous avez déjà trié ce bien, vu dans une autre annonce :"
            f" « {CHOICE_LABELS[there.choice]} ». Rechargez la page."
        )
    return home


def read_decision(connection: sqlite3.Connection, property_id: int | None) -> Decision | None:
    row = connection.execute(
        "SELECT choice, reason, note, loved, decided_at FROM decisions WHERE property_id = ?",
        (property_id,),
    ).fetchone()
    return None if row is None else decode(Decision, {**row, "loved": bool(row["loved"])})
