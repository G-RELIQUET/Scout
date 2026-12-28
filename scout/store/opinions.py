"""What Claude makes of the user's free wishes, listing by listing."""

import json
from collections.abc import Collection, Iterable
from datetime import datetime

from scout.core.clock import to_text
from scout.core.listing import Listing
from scout.core.verdict import Opinion
from scout.store.database import Database, decode
from scout.store.matches import same_text


class Opinions:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, listing: Listing, opinions: Iterable[Opinion], now: datetime) -> bool:
        """Keep them, in place of the earlier ones on the same wishes.

        False, and nothing is kept, when the text of the listing is no longer the one that
        Claude was shown.
        """
        with self._database.write() as connection:
            if not same_text(connection, listing):
                return False
            connection.executemany(
                "INSERT OR REPLACE INTO opinions (listing_id, wish, finding, quote, formed_at)"
                " VALUES (?, ?, ?, ?, ?)",
                [(listing.id, o.wish, o.finding, o.quote, to_text(now)) for o in opinions],
            )
        return True

    def of(self, listing_ids: Collection[int]) -> dict[int, dict[str, Opinion]]:
        """By listing, then by wish. A listing without any is left out."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT listing_id, wish, finding, quote FROM opinions"
                " WHERE listing_id IN (SELECT value FROM json_each(?))",
                (json.dumps(list(listing_ids)),),
            ).fetchall()
        found: dict[int, dict[str, Opinion]] = {}
        for listing_id, *opinion in rows:
            held = decode(Opinion, dict(zip(("wish", "finding", "quote"), opinion, strict=True)))
            found.setdefault(listing_id, {})[held.wish] = held
        return found
