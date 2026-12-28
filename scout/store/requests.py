"""Every request Scout sends to a site."""

import json
import sqlite3
from collections.abc import Collection
from datetime import datetime, timedelta

from scout.core.clock import from_text, to_text
from scout.core.state import PAGES, Request, RequestPurpose
from scout.store.database import Database, decode


class Requests:
    def __init__(self, database: Database) -> None:
        self._database = database

    def start(self, site: str, purpose: RequestPurpose, url: str, now: datetime) -> int:
        """Written before it leaves: a crash can't make Scout forget that it asked."""
        with self._database.write() as connection:
            return connection.execute(
                "INSERT INTO requests (site, purpose, url, sent_at) VALUES (?, ?, ?, ?)",
                (site, purpose, url, to_text(now)),
            ).lastrowid

    def end(self, request_id: int, status: int | None, now: datetime) -> None:
        """``status`` is the HTTP code, or None when nothing came back."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE requests SET ended_at = ?, status = ? WHERE id = ?",
                (to_text(now), status, request_id),
            )

    def last_moment(self, site: str) -> datetime | None:
        """When the last one ended, or started when nobody knows. The pace counts from there."""
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT max(coalesce(ended_at, sent_at)) AS moment FROM requests WHERE site = ?",
                (site,),
            ).fetchone()
        return None if row["moment"] is None else from_text(row["moment"])

    def pages_in_a_day(
        self, site: str, now: datetime, purposes: Collection[RequestPurpose] = PAGES
    ) -> int:
        """How many pages were asked for in the 24 hours before ``now``, whatever came back.

        One dated later left while the clock of the computer was wrong.
        """
        a_day_ago = to_text(now - timedelta(days=1))
        with self._database.read() as connection:
            (count,) = connection.execute(
                "SELECT count(*) FROM requests WHERE site = ? AND sent_at > ? AND sent_at <= ?"
                " AND purpose IN (SELECT value FROM json_each(?))",
                (site, a_day_ago, to_text(now), json.dumps(sorted(purposes))),
            ).fetchone()
        return count

    def latest(self, limit: int, site: str | None = None) -> list[Request]:
        """The most recent first."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM requests WHERE site = coalesce(?, site) ORDER BY id DESC LIMIT ?",
                (site, limit),
            ).fetchall()
        return [_request(row) for row in rows]

    def forget_before(self, moment: datetime) -> int:
        """Delete those sent before ``moment``. Returns how many."""
        with self._database.write() as connection:
            return connection.execute(
                "DELETE FROM requests WHERE sent_at < ?", (to_text(moment),)
            ).rowcount


def _request(row: sqlite3.Row) -> Request:
    return decode(Request, {**row})
