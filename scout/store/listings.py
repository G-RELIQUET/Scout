"""Listings, their facts and their price history."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from scout.core.clock import from_text, to_text
from scout.core.codec import from_plain, to_plain
from scout.core.listing import Listing, ListingDraft, Origin
from scout.store.database import Database

_BY_ID = "SELECT * FROM listings WHERE id = ?"
_BY_SOURCE = "SELECT * FROM listings WHERE source = ? AND external_id = ?"


@dataclass(frozen=True, slots=True)
class Saved:
    listing: Listing
    is_new: bool
    previous_price: int | None = None  # set only when this save changed the price


@dataclass(frozen=True, slots=True)
class PricePoint:
    price: int
    seen_at: datetime


class Listings:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, draft: ListingDraft, now: datetime, *, starting_stock: bool = False) -> Saved:
        """Create the listing, or complete the one with the same source and external id.

        First time: it gets its own property, and ``starting_stock`` is recorded.

        After that:

        - ``last_seen_at`` moves on and ``withdrawn_at`` is cleared: it is online;
        - the channel, address, title, description and publication date change
          only when the draft carries one, so a bare address erases nothing;
        - for each origin present in the draft, its facts replace all the facts
          of that origin. Other origins are left alone;
        - a different description drops the facts read in the old one
          (``Origin.TEXT``) and clears ``read_at``, unless the draft brings its own;
        - a price different from the last one adds a row to the history.
        """
        moment = to_text(now)
        with self._database.write() as connection:
            before = _read(connection, _BY_SOURCE, draft.source, draft.external_id)
            if before is None:
                listing_id = _create(connection, draft, moment, starting_stock)
            else:
                listing_id = before.id
                _complete(connection, before, draft, moment)
            _replace_facts(connection, listing_id, draft, moment)
            listing = _read(connection, _BY_ID, listing_id)
            previous_price = _follow_price(connection, listing, moment)
        return Saved(listing, is_new=before is None, previous_price=previous_price)

    def get(self, listing_id: int) -> Listing | None:
        """With all its facts, every origin included."""
        with self._database.read() as connection:
            return _read(connection, _BY_ID, listing_id)

    def find(self, source: str, external_id: str) -> Listing | None:
        with self._database.read() as connection:
            return _read(connection, _BY_SOURCE, source, external_id)

    def prices(self, listing_id: int) -> list[PricePoint]:
        """Oldest first."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT price, seen_at FROM prices WHERE listing_id = ? ORDER BY id", (listing_id,)
            ).fetchall()
        return [PricePoint(row["price"], from_text(row["seen_at"])) for row in rows]


def _read(connection: sqlite3.Connection, query: str, *values: object) -> Listing | None:
    row = connection.execute(query, values).fetchone()
    if row is None:
        return None
    facts = connection.execute(
        "SELECT name, value, origin, quote FROM facts WHERE listing_id = ? ORDER BY name, origin",
        (row["id"],),
    )
    return from_plain(
        Listing,
        {
            **row,
            "starting_stock": bool(row["starting_stock"]),
            "facts": [{**fact, "value": json.loads(fact["value"])} for fact in facts],
        },
    )


def _create(
    connection: sqlite3.Connection, draft: ListingDraft, moment: str, starting_stock: bool
) -> int:
    home = connection.execute("INSERT INTO properties (created_at) VALUES (?)", (moment,))
    return connection.execute(
        "INSERT INTO listings (property_id, source, external_id, channel, url, title, description,"
        " published_at, first_seen_at, last_seen_at, starting_stock)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            home.lastrowid,
            draft.source,
            draft.external_id,
            draft.channel,
            draft.url,
            draft.title,
            draft.description,
            to_plain(draft.published_at),
            moment,
            moment,
            starting_stock,
        ),
    ).lastrowid


def _complete(
    connection: sqlite3.Connection, before: Listing, draft: ListingDraft, moment: str
) -> None:
    already_read = any(fact.origin is Origin.TEXT for fact in draft.facts)
    if draft.description not in ("", before.description) and not already_read:
        connection.execute("UPDATE listings SET read_at = NULL WHERE id = ?", (before.id,))
        _drop_facts(connection, before.id, Origin.TEXT)
    connection.execute(
        "UPDATE listings SET channel = ?, url = ?, title = ?, description = ?, published_at = ?,"
        " last_seen_at = ?, withdrawn_at = NULL WHERE id = ?",
        (
            draft.channel,
            draft.url or before.url,
            draft.title or before.title,
            draft.description or before.description,
            to_plain(draft.published_at or before.published_at),
            moment,
            before.id,
        ),
    )


def _replace_facts(
    connection: sqlite3.Connection, listing_id: int, draft: ListingDraft, moment: str
) -> None:
    for origin in {fact.origin for fact in draft.facts}:
        _drop_facts(connection, listing_id, origin)
    # OR REPLACE: a fact given twice keeps its last value, as in ``merge``.
    connection.executemany(
        "INSERT OR REPLACE INTO facts (listing_id, name, origin, value, quote, seen_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                listing_id,
                fact.name,
                fact.origin,
                json.dumps(to_plain(fact.value)),
                fact.quote,
                moment,
            )
            for fact in draft.facts
        ],
    )


def _drop_facts(connection: sqlite3.Connection, listing_id: int, origin: Origin) -> None:
    connection.execute(
        "DELETE FROM facts WHERE listing_id = ? AND origin = ?", (listing_id, origin)
    )


def _follow_price(connection: sqlite3.Connection, listing: Listing, moment: str) -> int | None:
    """Add the price to the history if it moved, and return the one before.

    The price of the listing, not of the draft: a rougher figure from a less
    trusted origin would otherwise look like a drop.
    """
    price = listing.known.price
    last = connection.execute(
        "SELECT price FROM prices WHERE listing_id = ? ORDER BY id DESC LIMIT 1", (listing.id,)
    ).fetchone()
    previous = None if last is None else last["price"]
    if price in (None, previous):
        return None
    connection.execute(
        "INSERT INTO prices (listing_id, price, seen_at) VALUES (?, ?, ?)",
        (listing.id, price, moment),
    )
    return previous
