"""What the user sends, until the loop has read it, and the browsers that may send it."""

import hashlib
import hmac
import json
import sqlite3
from collections.abc import Sequence
from datetime import datetime
from itertools import chain, count

from scout.core.capture import Browser, Capture, CaptureStatus
from scout.core.clock import from_text, to_text
from scout.core.errors import StoreError
from scout.core.listing import Channel
from scout.core.privacy import scrub
from scout.store.database import Database, decode

MOST_WAITING = 200
"""Beyond, nothing more is taken: the loop is not there to read them, or a browser went mad."""
BROWSERS = 5


class Captures:
    def __init__(self, database: Database) -> None:
        self._database = database

    def add(
        self,
        channel: Channel,
        content: str,
        now: datetime,
        *,
        url: str | None = None,
        title: str = "",
    ) -> int:
        """Keep what the user sends, and return its id.

        Phone numbers and e-mail addresses are taken out first: there is no other way in. The
        same thing sent again while the first one waits takes its place. Anything else at this
        address does not: a site may have a single one for all its homes. ``StoreError`` when
        ``MOST_WAITING`` are there already.
        """
        words = scrub(content)
        kept = (channel, url, scrub(title), words, to_text(now))
        with self._database.write() as connection:
            _drop_the_same(connection, kept[:2], words)
            (waiting,) = connection.execute(
                "SELECT count(*) FROM captures WHERE status = ?", (CaptureStatus.WAITING,)
            ).fetchone()
            if waiting >= MOST_WAITING:
                raise StoreError(
                    f"{MOST_WAITING} envois attendent déjà d'être lus. Vérifiez que Scout est en"
                    " marche, sur la page « État », puis recommencez."
                )
            return connection.execute(
                "INSERT INTO captures (channel, url, title, content, sent_at)"
                " VALUES (?, ?, ?, ?, ?)",
                kept,
            ).lastrowid

    def waiting(self, limit: int, *, for_claude: bool) -> list[Capture]:
        """Those that nobody has read yet, or that only Claude can read: the ones already asked
        about in vain come last."""
        return self._all(
            "SELECT * FROM captures WHERE status = ? AND for_claude = ? ORDER BY tries, id LIMIT ?",
            CaptureStatus.WAITING,
            for_claude,
            limit,
        )

    def leave_to_claude(self, capture_id: int, text: str, photos: Sequence[str] = ()) -> None:
        """No rule could read it. ``text`` is what a reader sees there, in place of its HTML.
        Claude is not asked twice about the same words: the ones sent before leave their place."""
        words = scrub(text)
        with self._database.write() as connection:
            sent = connection.execute(
                "SELECT channel, url FROM captures WHERE id = ? AND status = ?",
                (capture_id, CaptureStatus.WAITING),
            ).fetchone()
            if sent is None:
                return
            _drop_the_same(connection, tuple(sent), words, but=capture_id)
            connection.execute(
                "UPDATE captures SET for_claude = 1, content = ?, photos = ? WHERE id = ?",
                (words, json.dumps(photos), capture_id),
            )

    def latest(self, limit: int) -> list[Capture]:
        """The last ones sent, the latest ahead, without what they hold. Then those before them that
        still wait or were refused: nothing else tells of them."""
        columns = (
            "id, channel, url, title, photos, status, sent_at, read_at, for_claude, tries,"
            " listing_id, problem"
        )
        return self._all(
            f"SELECT {columns} FROM captures WHERE status <> 'read' OR id IN"  # noqa: S608, names from this program
            " (SELECT id FROM captures ORDER BY id DESC LIMIT ?) ORDER BY id DESC",
            limit,
        )

    def get(self, capture_id: int) -> Capture | None:
        found = self._all("SELECT * FROM captures WHERE id = ?", capture_id)
        return found[0] if found else None

    def in_vain(self, capture_id: int) -> int:
        """Claude gave no answer about it. Returns how many times that makes."""
        with self._database.write() as connection:
            connection.execute("UPDATE captures SET tries = tries + 1 WHERE id = ?", (capture_id,))
            row = connection.execute("SELECT tries FROM captures WHERE id = ?", (capture_id,))
            found = row.fetchone()
        return found["tries"] if found else 0

    def became(self, capture_id: int, listing_id: int, now: datetime) -> None:
        """It was read: nothing is kept of the page but its listing."""
        self._close(capture_id, now, CaptureStatus.READ, listing_id=listing_id)

    def refuse(self, capture_id: int, problem: str, now: datetime) -> None:
        """No home for sale came out of it. ``problem`` says why, in French."""
        self._close(capture_id, now, CaptureStatus.FAILED, problem=problem)

    def forget_before(self, moment: datetime) -> int:
        """Delete those read before then: their listings stay. Returns how many."""
        with self._database.write() as connection:
            return connection.execute(
                "DELETE FROM captures WHERE read_at < ?", (to_text(moment),)
            ).rowcount

    def _close(
        self,
        capture_id: int,
        now: datetime,
        status: CaptureStatus,
        *,
        listing_id: int | None = None,
        problem: str | None = None,
    ) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE captures SET status = ?, listing_id = ?, problem = ?, read_at = ?,"
                " content = '', photos = '[]' WHERE id = ?",
                (status, listing_id, problem, to_text(now), capture_id),
            )

    def _all(self, query: str, *values: object) -> list[Capture]:
        with self._database.read() as connection:
            rows = connection.execute(query, values).fetchall()
        return [_capture(row) for row in rows]


def _drop_the_same(
    connection: sqlite3.Connection, of: tuple[str, str | None], words: str, *, but: int = 0
) -> None:
    connection.execute(
        "DELETE FROM captures WHERE status = ? AND channel = ? AND url IS ? AND content = ?"
        " AND id <> ?",
        (CaptureStatus.WAITING, *of, words, but),
    )


class Browsers:
    """Those whose extension may send a page. A token is kept as its SHA-256 alone."""

    def __init__(self, database: Database) -> None:
        self._database = database

    def pair(self, name: str, extension: str, token: str, now: datetime) -> Browser:
        """The token that this ``extension`` had, if any, is worth nothing any more.

        Beyond ``BROWSERS``, the one that has been silent for longest leaves its place, and never
        this one, even when the clock went back. A name already taken gets a number: the user
        has to know which of the two to unpair.
        """
        names = chain([name], (f"{name} ({number})" for number in count(2)))
        with self._database.write() as connection:
            connection.execute("DELETE FROM browsers WHERE extension = ?", (extension,))
            taken = {row["name"] for row in connection.execute("SELECT name FROM browsers")}
            own = next(one for one in names if one not in taken)
            row = connection.execute(
                "INSERT INTO browsers (name, extension, token, paired_at) VALUES (?, ?, ?, ?)"
                " RETURNING *",
                (own, extension, _hashed(token), to_text(now)),
            ).fetchone()
            connection.execute(
                "DELETE FROM browsers WHERE id NOT IN (SELECT id FROM browsers"
                " ORDER BY id = ? DESC, coalesce(last_sent_at, paired_at) DESC, id DESC LIMIT ?)",
                (row["id"], BROWSERS),
            )
        return _browser(row)

    def all(self) -> list[Browser]:
        with self._database.read() as connection:
            rows = connection.execute("SELECT * FROM browsers ORDER BY id").fetchall()
        return [_browser(row) for row in rows]

    def unpair(self, browser_id: int) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM browsers WHERE id = ?", (browser_id,))

    def holds(self, token: str) -> int | None:
        """The browser of this token. None: it was never given, or its browser was unpaired.

        Looking for a hash tells nothing of the token by the time that it takes.
        """
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT id FROM browsers WHERE token = ?", (_hashed(token),)
            ).fetchone()
        return row["id"] if row else None

    def proofs(self, asked: str) -> list[str]:
        """One for each browser: what its token makes of these words. Whoever holds the token can
        do it too, and so knows that the one who answers is the one who gave it."""
        with self._database.read() as connection:
            rows = connection.execute("SELECT token FROM browsers ORDER BY id").fetchall()
        words = asked.encode(errors="replace")
        return [hmac.new(bytes.fromhex(row["token"]), words, "sha256").hexdigest() for row in rows]

    def has_sent(self, browser_id: int, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE browsers SET last_sent_at = ? WHERE id = ?", (to_text(now), browser_id)
            )


def _capture(row: sqlite3.Row) -> Capture:
    kept = {"for_claude": bool(row["for_claude"]), "photos": json.loads(row["photos"])}
    return decode(Capture, dict(row) | kept)


def _hashed(token: str) -> str:
    return hashlib.sha256(token.encode(errors="replace")).hexdigest()


def _browser(row: sqlite3.Row) -> Browser:
    last = row["last_sent_at"]
    return Browser(
        id=row["id"],
        name=row["name"],
        paired_at=from_text(row["paired_at"]),
        last_sent_at=from_text(last) if last else None,
    )
