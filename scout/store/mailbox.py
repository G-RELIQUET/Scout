"""The mailbox of the alerts, how far it was read, and the alerts met there."""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, fields
from datetime import datetime
from typing import Any

from scout.core.clock import to_text
from scout.core.mailbox import AlertSeen, Card, CardToRead, Mailbox, MailboxState, MailboxStatus
from scout.core.privacy import scrub
from scout.store.database import Database, decode

TRIES = 3
"""A listing of an alert that Claude leaves without an answer that many times is given up."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Progress:
    """How far the folder was read. A number only counts for the same ``validity``."""

    validity: int | None = None
    last_uid: int = 0
    stops: int = 0  # how many passes in a row have gone no further


class Mailboxes:
    """There is one at most. The user may change it while the last one is being read: what is
    said of a mailbox that is no longer there changes nothing."""

    def __init__(self, database: Database) -> None:
        self._database = database

    def connect(self, mailbox: Mailbox, now: datetime) -> None:
        """Read this one from now on. The same address again keeps how far it was read: only its
        password, or its server, was wrong. Another one: the last is forgotten."""
        values = _named(mailbox)
        with self._database.write() as connection:
            connection.execute(
                "DELETE FROM mailbox WHERE address <> :address OR folder <> :folder", values
            )
            connection.execute("DELETE FROM alerts WHERE NOT EXISTS (SELECT 1 FROM mailbox)")
            connection.execute(
                "INSERT INTO mailbox (only, address, server, port, folder, connected_at)"
                " VALUES (1, :address, :server, :port, :folder, :now)"
                " ON CONFLICT (only) DO UPDATE SET server = :server, port = :port, stops = 0,"
                " status = 'new', problem = NULL, tried_at = NULL",
                values | {"now": to_text(now)},
            )

    def disconnect(self) -> None:
        """Forget it. What its alerts have brought stays."""
        with self._database.write() as connection:
            connection.execute("DELETE FROM mailbox")
            connection.execute("DELETE FROM alerts")

    def state(self) -> MailboxState | None:
        """None: no mailbox is connected."""
        with self._database.read() as connection:
            row = connection.execute("SELECT * FROM mailbox").fetchone()
        if row is None:
            return None
        values = dict(row)
        mailbox = {name.name: values.pop(name.name) for name in fields(Mailbox)}
        for name in ("only", "validity", "last_uid", "stops"):
            del values[name]
        return decode(MailboxState, values | {"mailbox": mailbox})

    def progress(self) -> Progress:
        with self._database.read() as connection:
            row = connection.execute("SELECT validity, last_uid, stops FROM mailbox").fetchone()
        return Progress(**row) if row else Progress()

    def advance(self, mailbox: Mailbox, progress: Progress) -> None:
        """All the messages until this one were looked at. Never backwards, unless the numbers of
        the folder started again: its alerts are then read again, and none is counted twice."""
        values = {"validity": progress.validity, "uid": progress.last_uid}
        with self._database.write() as connection:
            is_there = connection.execute(
                "UPDATE mailbox SET validity = :validity,"  # noqa: S608
                " last_uid = iif(validity IS :validity, max(last_uid, :uid), :uid),"
                " stops = iif(validity IS :validity AND last_uid >= :uid, stops, 0)"
                f" WHERE {_THIS_ONE}",
                _named(mailbox) | values,
            ).rowcount
            if is_there:
                connection.execute("DELETE FROM alerts WHERE validity <> :validity", values)

    def begins(self, mailbox: Mailbox) -> int:
        """A pass is about to ask for the message that follows. Returns how many in a row have, with
        this one: all the others have stopped there."""
        with self._database.write() as connection:
            row = connection.execute(
                f"UPDATE mailbox SET stops = stops + 1 WHERE {_THIS_ONE} RETURNING stops",  # noqa: S608
                _named(mailbox),
            ).fetchone()
        return row["stops"] if row else 0

    def forgive(self, mailbox: Mailbox) -> None:
        """It has stopped, and this message is not to blame."""
        with self._database.write() as connection:
            connection.execute(
                f"UPDATE mailbox SET stops = max(stops - 1, 0) WHERE {_THIS_ONE}",  # noqa: S608
                _named(mailbox),
            )

    def let_in(self, mailbox: Mailbox) -> None:
        """It has just opened: what kept Scout out is over, and it is read at once."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE mailbox SET status = 'new', problem = NULL, tried_at = NULL"  # noqa: S608
                f" WHERE problem IS NOT NULL AND {_THIS_ONE}",
                _named(mailbox),
            )

    def answered(self, mailbox: Mailbox, now: datetime) -> None:
        """All of it was read."""
        self._mark(mailbox, MailboxStatus.WORKING, None, now)

    def failed(self, mailbox: Mailbox, status: MailboxStatus, problem: str, now: datetime) -> None:
        """``problem``: in French, shown to the user as it is."""
        self._mark(mailbox, status, problem, now)

    def saw(
        self,
        mailbox: Mailbox,
        validity: int,
        uid: int,
        *,
        portal: str,
        sent_at: datetime,
        found: int = 0,
        unread: int = 0,
        shown: int | None = None,
        cards: Sequence[Card] = (),
    ) -> None:
        """Note this alert, and what came of it.

        ``shown``: all the listings that it shows, those that are no home for sale included. None
        when it was not opened: see ``opened``.

        ``cards``: its listings that no rule could read. Claude is to read them. They are kept
        until then, without phone numbers nor e-mail addresses, and nothing of them after that.
        The same alert again takes the place of the first.
        """
        with self._database.write() as connection:
            is_there = f"SELECT 1 FROM mailbox WHERE {_THIS_ONE}"  # noqa: S608
            if connection.execute(is_there, _named(mailbox)).fetchone() is None:
                return
            connection.execute("DELETE FROM alerts WHERE validity = ? AND uid = ?", (validity, uid))
            connection.execute(
                "INSERT INTO alerts (validity, uid, portal, sent_at, found, unread, shown)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (validity, uid, portal, to_text(sent_at), found, unread, shown),
            )
            connection.executemany(
                "INSERT INTO alert_cards (validity, uid, text, url, photos) VALUES (?, ?, ?, ?, ?)",
                [
                    (validity, uid, scrub(card.text), card.url, json.dumps(card.photos))
                    for card in cards
                ],
            )

    def opened(self, portal: str, since: datetime, until: datetime) -> tuple[int, int]:
        """How many alerts of this site that were received then have been opened, and how many
        listings they showed."""
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT count(shown), coalesce(sum(shown), 0) FROM alerts"
                " WHERE portal = ? AND sent_at > ? AND sent_at <= ?",
                (portal, to_text(since), to_text(until)),
            ).fetchone()
        return tuple(row)

    def waiting(self, limit: int) -> list[CardToRead]:
        """The listings that Claude has yet to read, the oldest first, and last those already
        asked about in vain."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT id, portal, sent_at, text, url, photos FROM alert_cards"
                " JOIN alerts USING (validity, uid) ORDER BY tries, sent_at, id LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            decode(
                CardToRead,
                {
                    **{name: row[name] for name in ("id", "portal", "sent_at")},
                    "card": {
                        "text": row["text"],
                        "url": row["url"],
                        "photos": json.loads(row["photos"]),
                    },
                },
            )
            for row in rows
        ]

    def card_read(self, card_id: int, *, found: bool) -> None:
        """Claude has read it, and a listing came of it or not. Nothing of its words is left."""
        with self._database.write() as connection:
            _count(connection, card_id, "found" if found else "unread")

    def no_home(self, card_id: int) -> None:
        """It is a rental, a garage, an advertisement: nothing is missing."""
        with self._database.write() as connection:
            connection.execute("DELETE FROM alert_cards WHERE id = ?", (card_id,))

    def in_vain(self, card_id: int) -> None:
        """Claude gave no answer about it. After ``TRIES``, it is one that nobody could read."""
        with self._database.write() as connection:
            row = connection.execute(
                "UPDATE alert_cards SET tries = tries + 1 WHERE id = ? RETURNING tries", (card_id,)
            ).fetchone()
            if row is not None and row["tries"] >= TRIES:
                _count(connection, card_id, "unread")

    def alerts(self, since: datetime) -> list[AlertSeen]:
        """Those received since then, the latest ahead."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT portal, sent_at, found, unread, (SELECT count(*) FROM alert_cards AS card"
                " WHERE card.validity = alerts.validity AND card.uid = alerts.uid) AS waiting"
                " FROM alerts WHERE sent_at >= ? ORDER BY sent_at DESC, uid DESC",
                (to_text(since),),
            ).fetchall()
        return [decode(AlertSeen, dict(row)) for row in rows]

    def forget_before(self, moment: datetime) -> int:
        with self._database.write() as connection:
            return connection.execute(
                "DELETE FROM alerts WHERE sent_at < ?", (to_text(moment),)
            ).rowcount

    def _mark(
        self, mailbox: Mailbox, status: MailboxStatus, problem: str | None, now: datetime
    ) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE mailbox SET status = :status, problem = :problem, tried_at = :now,"  # noqa: S608
                f" read_at = iif(:status = '{MailboxStatus.WORKING}', :now, read_at),"
                f" stops = iif(:status = '{MailboxStatus.WORKING}', 0, stops)"
                f" WHERE {_THIS_ONE}",
                _named(mailbox) | {"status": status, "problem": problem, "now": to_text(now)},
            )


_THIS_ONE = "address = :address AND server = :server AND port = :port AND folder = :folder"


def _named(mailbox: Mailbox) -> dict[str, Any]:
    return {field.name: getattr(mailbox, field.name) for field in fields(Mailbox)}


def _count(connection: sqlite3.Connection, card_id: int, column: str) -> None:
    """In what came of its alert, and take it away: it waits for nobody any more."""
    row = connection.execute(
        "DELETE FROM alert_cards WHERE id = ? RETURNING validity, uid", (card_id,)
    ).fetchone()
    if row is not None:
        connection.execute(
            f"UPDATE alerts SET {column} = {column} + 1 WHERE validity = ? AND uid = ?",  # noqa: S608
            tuple(row),
        )
