"""What Scout concludes about each property, for each search."""

import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime

from scout.core.clock import to_text
from scout.core.codec import to_plain
from scout.core.verdict import Outcome, Verdict
from scout.store.database import Database, decode

ALONE_AGAINST = f"""
    SELECT min(json_extract(j.value, '$.key')) FROM json_each(judgments) AS j
    WHERE json_extract(j.value, '$.level') = 'required'
        AND json_extract(j.value, '$.finding') <> 'met'
        AND (json_extract(j.value, '$.finding') = 'not_met' OR json_extract(j.value, '$.strict'))
        AND outcome = '{Outcome.DISCARDED}'
    HAVING count(*) = 1
"""  # noqa: S608, only names from this program
"""For a line of ``matches``: the criterion without which the property would have been kept."""


class Matches:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, search_id: int, verdicts: Mapping[int, Verdict | None], now: datetime) -> int:
        """Keep these conclusions, by property. Returns how many were not already there.

        None means that the property is no concern of this search, and removes the
        conclusion it had. ``judged_at`` moves only when the conclusion changes, and
        a verdict without a score leaves the one already given. A search deleted
        meanwhile is left alone.
        """
        with self._database.write() as connection:
            held = connection.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,))
            if held.fetchone() is None:
                return 0
            before = {
                row["property_id"]: (row["outcome"], row["judgments"])
                for row in connection.execute(
                    "SELECT property_id, outcome, judgments FROM matches WHERE search_id = ?"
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
                conclusion = (verdict.outcome.value, json.dumps(to_plain(verdict.judgments)))
                if before.get(home) != conclusion:
                    changed += 1
                    connection.execute(
                        "INSERT INTO matches"
                        " (search_id, property_id, outcome, judgments, judged_at)"
                        " VALUES (?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET"
                        " outcome = excluded.outcome, judgments = excluded.judgments,"
                        " judged_at = excluded.judged_at",
                        (search_id, home, *conclusion, to_text(now)),
                    )
                if verdict.score is not None:
                    connection.execute(
                        "UPDATE matches SET score = ?, summary = ?, scored_at = ?"
                        " WHERE search_id = ? AND property_id = ?",
                        (verdict.score, verdict.summary, to_text(now), search_id, home),
                    )
            return changed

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
