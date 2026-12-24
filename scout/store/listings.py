"""Listings, their facts and their price history."""

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from scout.core.clock import to_text
from scout.core.codec import to_plain
from scout.core.decision import KEPT_CHOICES
from scout.core.listing import Listing, ListingDraft, Origin
from scout.core.privacy import scrub
from scout.core.verdict import Outcome
from scout.store.database import Database, decode
from scout.store.matches import ALONE_AGAINST

CLOSED_FOR = timedelta(days=7)
"""How long a page that says « sold » is believed, against the list of its own site."""

_BY_ID = "SELECT * FROM listings WHERE id = ?"
_BY_SOURCE = "SELECT * FROM listings WHERE source = ? AND external_id = ?"
_KEPT = ", ".join(f"'{choice}'" for choice in KEPT_CHOICES)
_STILL_ONLINE = f"""
    UPDATE listings SET last_seen_at = ?, withdrawn_at = NULL, closed_at = NULL,
        opened_at = iif(closed_at IS NULL, opened_at, NULL)
    WHERE id = ? AND (
        closed_at IS NULL OR closed_at < ? AND property_id NOT IN (
            SELECT property_id FROM decisions WHERE choice NOT IN ({_KEPT})
        )
    )
"""  # noqa: S608, only names from this program
_TO_FOLLOW = f"""
    SELECT * FROM listings
    WHERE source = ? AND withdrawn_at IS NULL AND opened_at < ? AND (
        property_id IN (
            SELECT property_id FROM decisions WHERE choice IN ({_KEPT})
        )
        OR property_id IN (
            SELECT matches.property_id FROM matches JOIN searches ON searches.id = search_id
            WHERE searches.active AND (
                outcome <> '{Outcome.DISCARDED}'
                OR instr(judgments, 'price_drop') AND ({ALONE_AGAINST}) = 'price_drop'
            )
        )
        AND property_id NOT IN (SELECT property_id FROM decisions)
    )
    ORDER BY opened_at, id
"""  # noqa: S608, only names from this program
_TOO_DEAR = f"""
    SELECT * FROM listings
    WHERE source = ? AND withdrawn_at IS NULL AND opened_at < ?
        AND property_id IN (
            SELECT matches.property_id FROM matches JOIN searches ON searches.id = search_id
            WHERE searches.active AND ({ALONE_AGAINST}) = 'price'
        )
        AND property_id NOT IN (SELECT property_id FROM decisions)
    ORDER BY opened_at, id
"""  # noqa: S608, only names from this program


@dataclass(frozen=True, slots=True)
class Saved:
    listing: Listing
    is_new: bool


@dataclass(frozen=True, slots=True)
class Known:
    """What a new survey is compared with."""

    id: int
    url: str | None
    online: bool


class Listings:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(
        self,
        draft: ListingDraft,
        now: datetime,
        *,
        starting_stock: bool = False,
        whole_page: bool = False,
    ) -> Saved:
        """Create the listing, or complete the one with the same source and external id.

        First time: it gets its own property, and ``starting_stock`` is recorded.

        After that:

        - ``last_seen_at`` moves on and ``withdrawn_at`` is cleared: it is online. Not for a
          listing that was closed, unless its page says otherwise: see ``still_online``;
        - the channel, address, title, description, photos and publication date
          change only when the draft carries one, so a bare address erases nothing;
        - a fact replaces the one with the same name and origin;
        - a different description drops the facts read in the old one (``Origin.TEXT``
          and ``WORDS``). ``read_at`` is cleared too, unless the draft brings a reading
          of the new one by Claude;
        - a price different from the last one adds a row to the history.

        ``whole_page`` means that the draft holds all the page states, not just an
        address or an alert. ``opened_at`` is set, and the facts of the same origins
        that the page no longer states are dropped. Those read in a title or a
        description stay with it, when the page shows none this time.

        Phone numbers and e-mail addresses are taken out of every text, and half an emoji
        too, that no answer of the dashboard could hold: no reader has to think of it, and
        there is no other way into the database.
        """
        draft = _cleaned(draft)
        moment = to_text(now)
        with self._database.write() as connection:
            before = _read(connection, _BY_SOURCE, draft.source, draft.external_id)
            if before is None:
                listing_id = _create(connection, draft, moment, starting_stock)
            else:
                listing_id = before.id
                _complete(connection, before, draft, moment, whole_page)
            if whole_page:
                connection.execute(
                    "UPDATE listings SET opened_at = ? WHERE id = ?", (moment, listing_id)
                )
                origins = {fact.origin for fact in draft.facts}
                if before is None or _says_as_much(draft, before):
                    origins.add(Origin.WORDS)
                for origin in origins:
                    _drop_facts(connection, listing_id, origin)
            _add_facts(connection, listing_id, draft, moment)
            _follow_price(connection, listing_id, moment)
            listing = _read(connection, _BY_ID, listing_id)
        return Saved(listing, is_new=before is None)

    def get(self, listing_id: int) -> Listing | None:
        """With all its facts, every origin included."""
        with self._database.read() as connection:
            return _read(connection, _BY_ID, listing_id)

    def find(self, source: str, external_id: str) -> Listing | None:
        with self._database.read() as connection:
            return _read(connection, _BY_SOURCE, source, external_id)

    def known(self, source: str) -> dict[str, Known]:
        """Everything a source ever gave, by external id."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT external_id, id, url, withdrawn_at IS NULL AS online FROM listings"
                " WHERE source = ?",
                (source,),
            ).fetchall()
        return {r["external_id"]: Known(r["id"], r["url"], bool(r["online"])) for r in rows}

    def still_online(self, ids: Iterable[int], now: datetime) -> None:
        """Seen in the list of their site. A listing withdrawn by mistake comes back.

        One that was closed stays withdrawn for ``CLOSED_FOR``: many sites leave what is
        sold in their list. After that, it comes back as if it had never been opened, unless
        the user no longer wants it: nobody would open it, nor see again that it is sold.
        """
        with self._database.write() as connection:
            connection.executemany(
                _STILL_ONLINE,
                [(to_text(now), listing_id, to_text(now - CLOSED_FOR)) for listing_id in ids],
            )

    def close(self, listing_id: int, now: datetime) -> None:
        """Its own page says that it is sold, under offer or gone."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE listings SET closed_at = :now, withdrawn_at = coalesce(withdrawn_at, :now)"
                " WHERE id = :id",
                {"id": listing_id, "now": to_text(now)},
            )

    def withdraw(self, ids: Iterable[int], now: datetime) -> None:
        """No longer in the list. They keep the date of the first time it was noticed."""
        with self._database.write() as connection:
            connection.executemany(
                "UPDATE listings SET withdrawn_at = ? WHERE id = ? AND withdrawn_at IS NULL",
                [(to_text(now), listing_id) for listing_id in ids],
            )

    def unopened(self, source: str) -> list[Listing]:
        """Online, and known by their address only. News first, the most recent ahead."""
        return self._all(
            "SELECT * FROM listings WHERE source = ? AND withdrawn_at IS NULL AND opened_at IS NULL"
            " ORDER BY starting_stock, first_seen_at DESC, id DESC",
            source,
        )

    def to_follow(self, source: str, opened_before: datetime) -> list[Listing]:
        """Those still of interest whose page was last read before then, the oldest ahead.

        Of interest: kept by the user, or not discarded by an active search nor by the user.
        For a user who only wants prices that have dropped, those that lack nothing else
        count as well: nobody would see the drop otherwise.
        """
        return self._all(_TO_FOLLOW, source, to_text(opened_before))

    def too_dear(self, source: str, opened_before: datetime) -> list[Listing]:
        """Those that an active search would keep but for their price, read before then."""
        return self._all(_TOO_DEAR, source, to_text(opened_before))

    def online(self, after: int = 0, limit: int = 500) -> list[Listing]:
        """All sources together, by id. For the next batch, ``after`` is the last id."""
        return self._all(
            "SELECT * FROM listings WHERE withdrawn_at IS NULL AND id > ? ORDER BY id LIMIT ?",
            after,
            limit,
        )

    def online_by_source(self) -> dict[str, int]:
        """How many listings of each source are online, among those that Scout looked at."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT source, count(*) AS online FROM listings WHERE withdrawn_at IS NULL"
                " GROUP BY source"
            ).fetchall()
        return {row["source"]: row["online"] for row in rows}

    def _all(self, query: str, *values: object) -> list[Listing]:
        with self._database.read() as connection:
            rows = connection.execute(query, values).fetchall()
            return [read_listing(connection, row) for row in rows]


def read_listing(connection: sqlite3.Connection, row: sqlite3.Row) -> Listing:
    """A row of ``listings`` with its facts and its prices."""
    facts = connection.execute(
        "SELECT name, value, origin, quote FROM facts WHERE listing_id = ? ORDER BY name, origin",
        (row["id"],),
    )
    prices = connection.execute(
        "SELECT price, seen_at FROM prices WHERE listing_id = ? ORDER BY id", (row["id"],)
    )
    return decode(
        Listing,
        {
            **{name: row[name] for name in row.keys() if name != "closed_at"},  # noqa: SIM118
            "starting_stock": bool(row["starting_stock"]),
            "photos": json.loads(row["photos"]),
            "facts": [{**fact, "value": json.loads(fact["value"])} for fact in facts],
            "prices": [{**price} for price in prices],
        },
    )


def _read(connection: sqlite3.Connection, query: str, *values: object) -> Listing | None:
    row = connection.execute(query, values).fetchone()
    return None if row is None else read_listing(connection, row)


def _cleaned(draft: ListingDraft) -> ListingDraft:
    return replace(
        draft,
        title=_clean(draft.title),
        description=_clean(draft.description),
        photos=tuple(map(_whole, draft.photos)),
        facts=tuple(
            replace(fact, value=_clean(fact.value), quote=_clean(fact.quote))
            for fact in draft.facts
        ),
    )


def _clean(value: Any) -> Any:
    return scrub(_whole(value)) if type(value) is str else value


def _whole(text: str) -> str:
    return text.encode(errors="ignore").decode()


def _create(
    connection: sqlite3.Connection, draft: ListingDraft, moment: str, starting_stock: bool
) -> int:
    home = connection.execute("INSERT INTO properties (created_at) VALUES (?)", (moment,))
    return connection.execute(
        "INSERT INTO listings (property_id, source, external_id, channel, url, title, description,"
        " published_at, photos, first_seen_at, last_seen_at, starting_stock)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            home.lastrowid,
            draft.source,
            draft.external_id,
            draft.channel,
            draft.url,
            draft.title,
            draft.description,
            to_plain(draft.published_at),
            json.dumps(draft.photos),
            moment,
            moment,
            starting_stock,
        ),
    ).lastrowid


def _says_as_much(draft: ListingDraft, before: Listing) -> bool:
    """No text is left over from before: what the draft doesn't find is no longer written."""
    return bool((draft.title or not before.title) and (draft.description or not before.description))


def _complete(
    connection: sqlite3.Connection,
    before: Listing,
    draft: ListingDraft,
    moment: str,
    whole_page: bool,
) -> None:
    if draft.description not in ("", before.description):
        _drop_facts(connection, before.id, Origin.TEXT)
        _drop_facts(connection, before.id, Origin.WORDS)
        if not any(fact.origin is Origin.TEXT for fact in draft.facts):
            connection.execute("UPDATE listings SET read_at = NULL WHERE id = ?", (before.id,))
    connection.execute(
        "UPDATE listings SET channel = ?, url = ?, title = ?, description = ?, published_at = ?,"
        " photos = ?, last_seen_at = ?,"
        " withdrawn_at = iif(closed_at IS NULL OR ?, NULL, withdrawn_at),"
        " closed_at = iif(?, NULL, closed_at) WHERE id = ?",
        (
            draft.channel,
            draft.url or before.url,
            draft.title or before.title,
            draft.description or before.description,
            to_plain(draft.published_at or before.published_at),
            json.dumps(draft.photos or before.photos),
            moment,
            whole_page,
            whole_page,
            before.id,
        ),
    )


def _add_facts(
    connection: sqlite3.Connection, listing_id: int, draft: ListingDraft, moment: str
) -> None:
    # A fact given twice keeps its last value, as in ``merge``.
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


def _follow_price(connection: sqlite3.Connection, listing_id: int, moment: str) -> None:
    """Add the price to the history if it moved.

    The price of the listing, not of the draft: a rougher figure from a less
    trusted origin would otherwise look like a drop.
    """
    listing = _read(connection, _BY_ID, listing_id)
    price = listing.known.price
    previous = listing.prices[-1].price if listing.prices else None
    if price not in (None, previous):
        connection.execute(
            "INSERT INTO prices (listing_id, price, seen_at) VALUES (?, ?, ?)",
            (listing_id, price, moment),
        )
