"""The local agencies near the searches, and what Scout made of their sites."""

import json
import sqlite3
from collections.abc import Sequence
from datetime import datetime, timedelta

from scout.core.agency import Agency, AgencyState, Look, Standing
from scout.core.clock import to_text
from scout.core.codec import to_plain
from scout.core.listing import Kind
from scout.core.scope import Scope
from scout.core.state import SourceInfo, SourceStatus
from scout.store.database import Database, decode
from scout.store.sources import SAVED, read_coverage, read_state, saved

LOOK_AGAIN = timedelta(days=30)
"""After how long a site is looked at again: its conditions may have changed."""
SOON = timedelta(days=7)
"""The same, when it didn't answer, no longer showed its legal notice, or had nothing that
Scout could read: it may be under repair, and a small agency may have sold all that it had."""
REDONE = timedelta(days=1)
"""A site that Scout no longer understands has maybe been made again: another look may do."""
REST = timedelta(hours=6)
"""Between two looks, when nothing came of the first one."""
VISITED_EVERY = timedelta(hours=12)
"""An agency has a new home for sale every few days."""
VISITED_AGAIN = timedelta(hours=1)
"""After a visit where the site didn't answer: the user's own connection may be at fault."""

SOLD_THERE = frozenset(Kind) - {Kind.OTHER}

_FOLLOWED = "FROM agencies JOIN sources ON key = source WHERE rank IS NOT NULL"
_WELCOME = f"{_FOLLOWED} AND enabled AND (paused_until IS NULL OR paused_until <= :now)"
_TO_LOOK_AT = f"""
    {_WELCOME} AND (tried_at IS NULL OR tried_at <= :rested) AND (
        looked_at IS NULL OR looked_at <= :old
        OR standing IN ('{Standing.SILENT}', '{Standing.UNREADABLE}') AND looked_at <= :soon
        OR standing IN ('{Standing.CONDITIONS}', '{Standing.READ}') AND notice IS NULL
            AND looked_at <= :soon
        OR standing = '{Standing.READ}' AND status = '{SourceStatus.CHANGED}'
            AND looked_at <= :redone
    )
"""
_TO_VISIT = f"""
    {_WELCOME} AND standing = '{Standing.READ}' AND (
        visited_at IS NULL OR visited_at <= :visited
        OR status = '{SourceStatus.UNREACHABLE}' AND visited_at <= :missed
    )
"""
_SWITCH = "agencies"


class Agencies:
    """A line of ``sources`` for each, with its state and the user's choice: see ``Sources``."""

    def __init__(self, database: Database) -> None:
        self._database = database

    def are_wanted(self) -> bool:
        """The user's choice for all of them at once. On at first."""
        with self._database.read() as connection:
            row = connection.execute("SELECT enabled FROM switches WHERE name = ?", (_SWITCH,))
            enabled = row.fetchone()
        return enabled is None or bool(enabled["enabled"])

    def want(self, wanted: bool) -> None:
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO switches (name, enabled) VALUES (?, ?)"
                " ON CONFLICT (name) DO UPDATE SET enabled = excluded.enabled",
                (_SWITCH, wanted),
            )

    def follow(self, near: Sequence[Agency], scope: Scope) -> None:
        """These from now on, the nearest first. The others rest, and nothing of them is lost.

        ``scope``: where the searches look. A site whose last survey left some of it out is to
        be visited at once.
        """
        infos = [
            SourceInfo(key=one.site, label=one.name, home=one.home, kinds=SOLD_THERE)
            for one in near
        ]
        with self._database.write() as connection:
            connection.execute("UPDATE agencies SET rank = NULL")
            connection.executemany(SAVED, [saved(info) for info in infos])
            connection.executemany(
                "INSERT INTO agencies (source, rank, town) VALUES (?, ?, ?)"
                " ON CONFLICT (source) DO UPDATE SET rank = excluded.rank, town = excluded.town",
                [(one.site, rank, one.town) for rank, one in enumerate(near)],
            )
            rows = connection.execute(
                f"SELECT key, coverage {_FOLLOWED} AND standing = ?", (Standing.READ,)
            ).fetchall()
            connection.executemany(
                "UPDATE agencies SET visited_at = NULL WHERE source = ?",
                [(row["key"],) for row in rows if not read_coverage(row).covers(scope)],
            )

    def all(self) -> list[AgencyState]:
        """Those that are followed, the nearest first."""
        return self._some(_FOLLOWED)

    def get(self, key: str) -> AgencyState | None:
        """None when it isn't followed."""
        return next(iter(self._some(f"{_FOLLOWED} AND key = :key", key=key)), None)

    def closed(self) -> set[str]:
        """The sites whose legal notice forbids to take anything there, followed or not. Not those
        that Scout leaves alone because it found no notice: nobody has forbidden anything."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT source FROM agencies WHERE standing = ? AND clause IS NOT NULL",
                (Standing.CONDITIONS,),
            )
            return {row["source"] for row in rows}

    def to_look_at(self, now: datetime, most: int = 1_000) -> list[AgencyState]:
        """Those whose site is unknown, or known for too long, the nearest first.

        Here and below, not the ones that the user turned off, nor those that asked to be left
        alone for a while.
        """
        times = {
            "now": now,
            "rested": now - REST,
            "old": now - LOOK_AGAIN,
            "soon": now - SOON,
            "redone": now - REDONE,
        }
        return self._some(_TO_LOOK_AT, most, **times)

    def to_visit(self, now: datetime, most: int = 1_000) -> list[AgencyState]:
        """Those that can be read, and that nobody visited lately, the nearest first."""
        times = {"now": now, "visited": now - VISITED_EVERY, "missed": now - VISITED_AGAIN}
        return self._some(_TO_VISIT, most, **times)

    def looked(self, key: str, look: Look, now: datetime) -> None:
        """What came of a look. The site of an agency that can be read is then a new one."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE agencies SET standing = ?, looked_at = ?, reader = ?, clues = ?,"
                " notice = ?, clause = ?, visited_at = NULL WHERE source = ?",
                (
                    look.standing,
                    to_text(now),
                    look.reader,
                    json.dumps(to_plain(look.clues)),
                    look.notice,
                    look.clause,
                    key,
                ),
            )
            if look.standing is Standing.READ:
                connection.execute(
                    "UPDATE sources SET status = ?, problem = NULL, tried_at = NULL,"
                    " unreadable = 0 WHERE key = ?",
                    (SourceStatus.NEW, key),
                )

    def visited(self, key: str, now: datetime) -> None:
        """A whole visit is over, whatever came of it. One that was cut is to be made again."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE agencies SET visited_at = ? WHERE source = ?", (to_text(now), key)
            )

    def _some(self, which: str, most: int = 1_000, **values: str | datetime) -> list[AgencyState]:
        texts = {k: to_text(v) if isinstance(v, datetime) else v for k, v in values.items()}
        with self._database.read() as connection:
            rows = connection.execute(
                f"SELECT * {which} ORDER BY rank LIMIT :most", texts | {"most": most}
            ).fetchall()
        return [_agency(row) for row in rows]


def _agency(row: sqlite3.Row) -> AgencyState:
    look = {name: row[name] for name in ("standing", "reader", "notice", "clause")}
    return AgencyState(
        state=read_state(row),
        town=row["town"],
        look=decode(Look, look | {"clues": json.loads(row["clues"])}),
        looked_at=decode(datetime | None, row["looked_at"]),
    )
