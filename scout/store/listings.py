"""Listings, their facts and their price history."""

import json
import sqlite3
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Self
from urllib.parse import urlsplit, urlunsplit

from scout.core.clock import from_text, to_text
from scout.core.codec import to_plain
from scout.core.geo import is_same_blur
from scout.core.listing import (
    READ_FACTS,
    Channel,
    Fact,
    Listing,
    ListingDraft,
    Origin,
    listed_price,
    strongest,
)
from scout.core.pairs import Judge, Likeness
from scout.core.privacy import scrub
from scout.core.state import RunOutcome
from scout.core.verdict import Outcome
from scout.store.database import Database, decode
from scout.store.matches import (
    ALONE_AGAINST,
    KEPT,
    NO_LONGER_WANTED,
    TOO_DEAR,
    TRIES,
    same_text,
)
from scout.store.sources import GIVEN_TO_CLAUDE

CLOSED_FOR = timedelta(days=7)
"""How long a page that says « sold » is believed, against the list of its own site."""
NEVER_FOR_SALE = timedelta(days=30)
"""The same, when it has said so since the first time that Scout opened it: some sites leave
what they sold in their list for years, and each look costs them a page."""
LOST_FOR = timedelta(days=1)
"""How long a page that led nowhere is believed the first time: see ``Listings.lost``."""
OUT_OF_SIGHT = timedelta(days=30)
"""After that long without a sign of a listing, nobody can say that it is still for sale."""

_POSITION = ("latitude", "longitude")
IS_KNOWN = f"(opened_at IS NOT NULL OR channel = '{Channel.MAIL}')"
"""For a query. Enough is known of a listing to read it, and to hold it against another one: its
page was read, or it is all that an alert will ever say."""

_BY_ID = "SELECT * FROM listings WHERE id = ?"
_BY_SOURCE = "SELECT * FROM listings WHERE source = ? AND external_id = ?"
_OF_SITE = f"source = ? AND channel = '{Channel.SITE}' AND withdrawn_at IS NULL"
"""Those that Scout may open. What the user sent, or an alert, it never does."""
_STILL_ONLINE = f"""
    UPDATE listings SET last_seen_at = ?, withdrawn_at = NULL, closed_at = NULL,
        opened_at = iif(closed_at IS NULL OR channel <> '{Channel.SITE}', opened_at, NULL),
        compared_at = iif(withdrawn_at IS NULL, compared_at, NULL)
    WHERE id = ? AND (
        closed_at IS NULL
        OR closed_at < CASE
                WHEN closed_at = lost_at THEN ?
                WHEN opened_at IS NULL AND channel = '{Channel.SITE}' THEN ?
                ELSE ?
            END
            AND property_id NOT IN ({NO_LONGER_WANTED})
    )
"""  # noqa: S608, only names from this program
_DAYS_AT_WORK = 7
_LOSE_SIGHT = f"""
    UPDATE listings SET withdrawn_at = ? WHERE withdrawn_at IS NULL AND last_seen_at < ?
        AND last_seen_at < (
            SELECT min(day) FROM (
                SELECT DISTINCT substr(started_at, 1, 10) AS day FROM runs
                WHERE outcome = '{RunOutcome.DONE}' ORDER BY day DESC LIMIT {_DAYS_AT_WORK}
            ) HAVING count(*) = {_DAYS_AT_WORK}
        )
"""  # noqa: S608, only names from this program
_LAST_READ = f"""
    SELECT * FROM listings
    WHERE {_OF_SITE} AND opened_at IS NOT NULL AND silent_at IS NULL AND lost_at IS NULL
      AND EXISTS (SELECT 1 FROM facts WHERE listing_id = listings.id AND origin = ?)
    ORDER BY opened_at DESC, id DESC LIMIT ?
"""  # noqa: S608, only names from this program
_TO_FOLLOW = f"""
    SELECT * FROM listings
    WHERE {_OF_SITE} AND opened_at < ? AND (
        property_id IN (
            SELECT property_id FROM decisions WHERE choice IN ({KEPT})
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
_UNREAD = f"""
    SELECT * FROM listings
    WHERE withdrawn_at IS NULL AND {IS_KNOWN} AND read_at IS NULL
        AND description <> '' AND read_tries < {TRIES} AND {GIVEN_TO_CLAUDE}
        AND (
            property_id IN (SELECT property_id FROM decisions WHERE choice IN ({KEPT}))
            OR property_id IN (
                SELECT matches.property_id FROM matches JOIN searches ON searches.id = search_id
                WHERE searches.active AND outcome <> '{Outcome.DISCARDED}'
            )
            AND property_id NOT IN (SELECT property_id FROM decisions)
        )
    ORDER BY read_tries, starting_stock, first_seen_at DESC, id DESC LIMIT ?
"""  # noqa: S608, only names from this program
_TOO_DEAR = f"""
    SELECT * FROM listings
    WHERE {_OF_SITE} AND opened_at < ?
        AND property_id IN (
            SELECT matches.property_id FROM matches JOIN searches ON searches.id = search_id
            WHERE searches.active AND ({ALONE_AGAINST}) = 'price'
        )
        AND property_id NOT IN (SELECT property_id FROM decisions)
    ORDER BY opened_at, id
"""  # noqa: S608, only names from this program
_REFUSED_FOR_ITS_PRICE = f"""
    SELECT * FROM listings
    WHERE {_OF_SITE} AND opened_at < ?
        AND property_id IN (SELECT property_id FROM decisions WHERE {TOO_DEAR})
        AND property_id IN (
            SELECT matches.property_id FROM matches JOIN searches ON searches.id = search_id
            WHERE searches.active
                AND (outcome <> '{Outcome.DISCARDED}' OR ({ALONE_AGAINST}) = 'price')
        )
    ORDER BY opened_at, id
"""  # noqa: S608, only names from this program


@dataclass(frozen=True, slots=True)
class Saved:
    listing: Listing
    is_new: bool
    has_changed: bool = True  # it says something else than before, or it is new


@dataclass(frozen=True, slots=True)
class Known:
    """What a new survey is compared with."""

    id: int
    url: str | None
    online: bool
    last_seen_at: datetime
    listed_price: int | None = None  # the one that the list of its site gave
    channel: Channel = Channel.SITE

    @classmethod
    def of(cls, listing: Listing) -> Self:
        return cls(
            id=listing.id,
            url=listing.url,
            online=listing.withdrawn_at is None,
            last_seen_at=listing.last_seen_at,
            listed_price=listed_price(listing.facts),
            channel=listing.channel,
        )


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

        First time: it gets its own property, and ``starting_stock`` is recorded. Unless the
        user had sent its page before Scout read this site: it then takes the name that its site
        gives it, and the choice of the user stays.

        After that:

        - ``last_seen_at`` moves on and ``withdrawn_at`` is cleared: it is online. Not for a
          listing that was closed, unless its page says otherwise: see ``still_online``;
        - the address, title, description, photos and publication date change only when the
          draft carries one, so a bare address erases nothing;
        - the channel is that of whoever says the most: an alert about a page that the user has
          sent leaves it as it is. The list of its own site has the last word: Scout may then
          open it, and follow it;
        - a fact replaces the one with the same name and origin;
        - a position that its site hides, and draws again at each visit, stays where it was: a
          home at the edge of the area searched would come and go. See ``is_same_blur``;
        - a price that has changed in the list of the site (``Origin.ADDRESS``) replaces the
          one of its page too, which was read before;
        - a different title or description drops what Claude read in the old one, and what it
          made of it for the user's wishes. ``read_at`` is cleared too, unless the draft brings
          a reading of the new one by Claude. The expressions found in a description
          (``Origin.WORDS``) go with it;
        - a price different from the last one adds a row to the history;
        - as soon as it says something else, it is to be held against the others again, to
          find which are about the same home: see ``Homes.to_compare``. With a new text, what
          Claude made of the old one there is forgotten, unless it joined them.

        ``whole_page`` means that the draft holds all the page states, not just an
        address or an alert. ``opened_at`` is set, and the facts of the same origins
        that the page no longer states are dropped. Those read in a title or a
        description stay with it, when the page shows none this time. When a field is gone
        that a description may stand for, ``read_at`` is cleared: Claude was told not to look
        for what this field said.

        Phone numbers and e-mail addresses are taken out of every text, and half an emoji
        too, that no answer of the dashboard could hold: no reader has to think of it, and
        there is no other way into the database.
        """
        draft = _cleaned(draft)
        moment = to_text(now)
        with self._database.write() as connection:
            before = _read(connection, _BY_SOURCE, draft.source, draft.external_id)
            if before is None and draft.channel is Channel.SITE and draft.url:
                before = _named_by_its_site(connection, draft)
            if before is None:
                listing_id = _create(connection, draft, moment, starting_stock)
            else:
                listing_id = before.id
                draft = _where_it_was(draft, before)
                _complete(connection, before, draft, moment, whole_page)
                last = listed_price(before.facts)
                if last is not None and listed_price(draft.facts) not in (None, last):
                    _drop_facts(connection, listing_id, Origin.FIELD, "price")
            if whole_page:
                connection.execute(
                    "UPDATE listings SET opened_at = ?, silent_at = NULL, lost_at = NULL"
                    " WHERE id = ?",
                    (moment, listing_id),
                )
                origins = {fact.origin for fact in draft.facts}
                if before is None or _says_as_much(draft, before):
                    origins.add(Origin.WORDS)
                for origin in origins:
                    _drop_facts(connection, listing_id, origin)
            _add_facts(connection, listing_id, draft.facts, moment)
            _follow_price(connection, listing_id, moment)
            listing = _read(connection, _BY_ID, listing_id)
            loses = whole_page and before is not None and _a_field_is_gone(before, listing)
            if loses and not _is_read(draft):
                _to_be_read(connection, listing_id)
                listing = _read(connection, _BY_ID, listing_id)
            has_changed = before is None or _to_be_compared(connection, before, listing)
        return Saved(listing, is_new=before is None, has_changed=has_changed)

    def get(self, listing_id: int) -> Listing | None:
        """With all its facts, every origin included."""
        with self._database.read() as connection:
            return _read(connection, _BY_ID, listing_id)

    def find(self, source: str, external_id: str) -> Listing | None:
        with self._database.read() as connection:
            return _read(connection, _BY_SOURCE, source, external_id)

    def at_the_price(self, source: str, price: int) -> list[Listing]:
        """Those of a site that are still for sale, and for this very amount."""
        found = self._all(
            "SELECT * FROM listings WHERE source = ? AND withdrawn_at IS NULL AND EXISTS"
            " (SELECT 1 FROM facts WHERE listing_id = id AND name = 'price' AND value = ?)"
            " ORDER BY id",
            source,
            json.dumps(price),
        )
        return [one for one in found if one.known.price == price]

    def rename(self, listing_id: int, external_id: str) -> None:
        """Its site calls it otherwise now. No other listing of this site may have this name."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE listings SET external_id = ? WHERE id = ?", (external_id, listing_id)
            )

    def at(self, url: str) -> list[Listing]:
        """Those whose page is at this address, however it is written: « http » or « https », with
        « www. » or without, with a last « / » or without. The ones online come first, then those
        that say the most. Several: a site may have a single address for all its homes."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM listings WHERE url IN (SELECT value FROM json_each(?))"
                " ORDER BY withdrawn_at IS NOT NULL, opened_at IS NULL, id",
                (json.dumps(_ways_to_write(url)),),
            ).fetchall()
            return [read_listing(connection, row) for row in rows]

    def known(self, source: str) -> dict[str, Known]:
        """Everything a source ever gave, by external id."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT external_id, id, url, channel, last_seen_at,"
                " withdrawn_at IS NULL AS online, value AS price FROM listings LEFT JOIN facts"
                " ON listing_id = id AND name = 'price' AND origin = ? WHERE source = ?",
                (Origin.ADDRESS, source),
            ).fetchall()
        return {
            row["external_id"]: Known(
                id=row["id"],
                url=row["url"],
                online=bool(row["online"]),
                last_seen_at=from_text(row["last_seen_at"]),
                listed_price=json.loads(row["price"] or "null"),
                channel=Channel(row["channel"]),
            )
            for row in rows
        }

    def still_online(self, ids: Iterable[int], now: datetime) -> None:
        """Seen in the list of their site. A listing withdrawn by mistake comes back.

        It is then compared with the others again: one that its site has sold since may have
        taken its place in a home.

        One that was closed stays withdrawn for ``CLOSED_FOR``: many sites leave what is
        sold in their list. After that, it comes back as if it had never been opened, unless
        the user no longer wants it: nobody would open it, nor see again that it is sold.
        Sold when it was first opened, or again once it had come back: ``NEVER_FOR_SALE``.
        One whose page has led nowhere a single time comes back after ``LOST_FOR``.
        One that Scout never opens, sent by the user or told by an alert, comes back after
        ``CLOSED_FOR`` with all that is known of it.
        """
        ends = [to_text(now - one) for one in (LOST_FOR, NEVER_FOR_SALE, CLOSED_FOR)]
        with self._database.write() as connection:
            connection.executemany(
                _STILL_ONLINE, [(to_text(now), listing_id, *ends) for listing_id in ids]
            )

    def close(self, listing_id: int, now: datetime) -> None:
        """Its own page says that it is sold or under offer. So that page is there."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE listings SET closed_at = :now, lost_at = NULL,"
                " withdrawn_at = coalesce(withdrawn_at, :now) WHERE id = :id",
                {"id": listing_id, "now": to_text(now)},
            )
            _leave_room(connection, [listing_id])

    def for_sale_again(self, listing_id: int, now: datetime) -> None:
        """The user has sent its page then, which no longer says that it is sold."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE listings SET closed_at = NULL, withdrawn_at = NULL, compared_at = NULL"
                " WHERE id = ? AND closed_at <= ?",
                (listing_id, to_text(now)),
            )

    def silent(self, listing_id: int, now: datetime) -> bool:
        """Its site gave no answer for its page. True when it gave none the last time either."""
        with self._database.write() as connection:
            row = connection.execute("SELECT silent_at FROM listings WHERE id = ?", (listing_id,))
            was_silent = row.fetchone()[0] is not None
            connection.execute(
                "UPDATE listings SET silent_at = ? WHERE id = ?", (to_text(now), listing_id)
            )
        return was_silent

    def withdraw(self, ids: Iterable[int], now: datetime) -> None:
        """No longer in the list. They keep the date of the first time it was noticed."""
        gone = list(ids)
        with self._database.write() as connection:
            connection.executemany(
                "UPDATE listings SET withdrawn_at = ? WHERE id = ? AND withdrawn_at IS NULL",
                [(to_text(now), listing_id) for listing_id in gone],
            )
            _leave_room(connection, gone)

    def lose_sight(self, now: datetime) -> None:
        """Take for withdrawn those that no list has shown for ``OUT_OF_SIGHT``.

        Their site refuses Scout, or can't be read, or is no longer among its sources: nobody
        can say that they are still for sale. They come back as soon as a list shows them.

        Nor on any of the last ``_DAYS_AT_WORK`` when a pass was made: back from a month away,
        Scout has asked nobody yet, and a site may well not answer the first day.
        """
        with self._database.write() as connection:
            connection.execute(_LOSE_SIGHT, (to_text(now), to_text(now - OUT_OF_SIGHT)))

    def lost(self, listing_id: int, now: datetime) -> None:
        """Its page led nowhere, although its site still lists it. A site may send that of a home
        still for sale somewhere else, for a moment: it is closed for good the second time only,
        a day later at least.

        The first time, one that was read before stays as it is, and counts as just opened:
        ``to_follow`` gives it back the day after. For any other, nothing but an address says that
        it is for sale, and that address leads nowhere: it is put away for ``LOST_FOR``.
        """
        with self._database.write() as connection:
            known = {"id": listing_id, "now": to_text(now)}
            stays = connection.execute(
                "UPDATE listings SET opened_at = :now, lost_at = :now"
                " WHERE id = :id AND opened_at IS NOT NULL AND lost_at IS NULL",
                known,
            )
            if stays.rowcount:
                return
            connection.execute(
                "UPDATE listings SET closed_at = :now, lost_at = coalesce(lost_at, :now),"
                " withdrawn_at = coalesce(withdrawn_at, :now) WHERE id = :id",
                known,
            )
            _leave_room(connection, [listing_id])

    def unopened(self, source: str) -> list[Listing]:
        """Online, and known by their address only. News first, the most recent ahead, and last
        those whose page gave no answer: they must not hold the others up."""
        return self._all(
            f"SELECT * FROM listings WHERE {_OF_SITE} AND opened_at IS NULL"  # noqa: S608
            " ORDER BY starting_stock, silent_at IS NOT NULL, first_seen_at DESC, id DESC",
            source,
        )

    def last_read(self, source: str, limit: int) -> list[Listing]:
        """Online, and whose page was read: the last ones to have been opened, the latest ahead."""
        return self._all(_LAST_READ, source, Origin.FIELD, limit)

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

    def refused_for_its_price(self, source: str, opened_before: datetime) -> list[Listing]:
        """Those that the user found too dear, read before then, and that an active search would
        keep, but for their price perhaps."""
        return self._all(_REFUSED_FOR_ITS_PRICE, source, to_text(opened_before))

    def unread(self, limit: int) -> list[Listing]:
        """Those that Claude has yet to read, the news first, and last those already asked
        about in vain: they must not hold the others up.

        Online, opened or told by an alert, with a description, and of interest: kept by the
        user, or not discarded by an active search nor by the user. One that Claude left without an
        answer ``TRIES`` times is left alone, until its page changes. So are those of a site
        that asks for its texts not to be given to an AI.
        """
        return self._all(_UNREAD, limit)

    def read(self, listing: Listing, facts: Sequence[Fact], now: datetime) -> Listing | None:
        """Keep what Claude found in this listing, beside what it had found in the same text: a
        second reading is for what the page no longer says.

        ``facts`` are all ``Origin.TEXT``, and never a price. None, and nothing is kept, when
        its text is no longer the one that Claude was shown: it is still to be read. So is one
        that has lost a field meanwhile, but what was found is kept.
        """
        moment = to_text(now)
        with self._database.write() as connection:
            if not same_text(connection, listing):
                return None
            _add_facts(connection, listing.id, map(_clean_fact, facts), moment)
            again = _a_field_is_gone(listing, _read(connection, _BY_ID, listing.id))
            connection.execute(
                "UPDATE listings SET read_at = ?, read_tries = 0 WHERE id = ?",
                (None if again else moment, listing.id),
            )
            read = _read(connection, _BY_ID, listing.id)
            _to_be_compared(connection, listing, read)
            return read

    def not_read(self, ids: Iterable[int]) -> None:
        """Claude was asked about these, and gave nothing back."""
        with self._database.write() as connection:
            connection.executemany(
                "UPDATE listings SET read_tries = read_tries + 1 WHERE id = ?",
                [(listing_id,) for listing_id in ids],
            )

    def read_since(self, moment: datetime) -> int:
        """How many Claude has read since then."""
        with self._database.read() as connection:
            query = "SELECT count(*) FROM listings WHERE read_at >= ?"
            (count,) = connection.execute(query, (to_text(moment),)).fetchone()
        return count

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


# Columns that only the store needs.
_NOT_SHOWN = ("read_tries", "compared_at", "silent_at", "lost_at")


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
            **{name: row[name] for name in row.keys() if name not in _NOT_SHOWN},  # noqa: SIM118
            "starting_stock": bool(row["starting_stock"]),
            "photos": json.loads(row["photos"]),
            "facts": [{**fact, "value": json.loads(fact["value"])} for fact in facts],
            "prices": [{**price} for price in prices],
        },
    )


def _read(connection: sqlite3.Connection, query: str, *values: object) -> Listing | None:
    row = connection.execute(query, values).fetchone()
    return None if row is None else read_listing(connection, row)


def _named_by_its_site(connection: sqlite3.Connection, draft: ListingDraft) -> Listing | None:
    """The one that the user had sent from this address, once it has this name. None when there
    is none, or several: the address is not that of a single home."""
    sent = connection.execute(
        "SELECT id FROM listings WHERE url IN (SELECT value FROM json_each(?))"
        " AND source = ? AND channel <> ?",
        (json.dumps(_ways_to_write(draft.url)), draft.source, Channel.SITE),
    ).fetchall()
    if len(sent) != 1:
        return None
    listing_id = sent[0]["id"]
    connection.execute(
        "UPDATE listings SET external_id = ? WHERE id = ?", (draft.external_id, listing_id)
    )
    return _read(connection, _BY_ID, listing_id)


def _ways_to_write(url: str) -> list[str]:
    """Every way in which a site may write this address. None for what is no address."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return []
    host, path = parts.netloc.lower().removeprefix("www."), parts.path.rstrip("/")
    return [
        urlunsplit((scheme, f"{www}{host}", f"{path}{end}", parts.query, parts.fragment))
        for scheme in ("https", "http")
        for www in ("", "www.")
        for end in ("", "/")
    ]


def _cleaned(draft: ListingDraft) -> ListingDraft:
    return replace(
        draft,
        title=_clean(draft.title),
        description=_clean(draft.description),
        photos=tuple(map(_whole, draft.photos)),
        facts=tuple(map(_clean_fact, draft.facts)),
    )


def _where_it_was(draft: ListingDraft, before: Listing) -> ListingDraft:
    old, new = _position(before.facts), _position(draft.facts)
    if None in (*old, *new) or not is_same_blur(old, new):
        return draft
    others = (fact for fact in draft.facts if fact.name not in _POSITION)
    kept = (Fact(name, value, Origin.FIELD) for name, value in zip(_POSITION, old, strict=True))
    return replace(draft, facts=(*others, *kept))


def _position(facts: Iterable[Fact]) -> tuple[Any, ...]:
    stated = {fact.name: fact.value for fact in facts if fact.origin is Origin.FIELD}
    return tuple(map(stated.get, _POSITION))


def _clean_fact(fact: Fact) -> Fact:
    return replace(fact, value=_clean(fact.value), quote=_clean(fact.quote))


def _clean(value: Any) -> Any:
    return scrub(value) if type(value) is str else value


def _whole(text: str) -> str:
    return text.encode(errors="ignore").decode()


def _create(
    connection: sqlite3.Connection, draft: ListingDraft, moment: str, starting_stock: bool
) -> int:
    home = connection.execute("INSERT INTO properties (created_at) VALUES (?)", (moment,))
    listing_id = connection.execute(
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
    connection.execute(
        "UPDATE properties SET listing_id = ? WHERE id = ?", (listing_id, home.lastrowid)
    )
    return listing_id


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
    title, description = draft.title or before.title, draft.description or before.description
    if description != before.description:
        _drop_facts(connection, before.id, Origin.WORDS)
    if (title, description) != (before.title, before.description):
        _drop_facts(connection, before.id, Origin.TEXT)
        if not _is_read(draft):
            _to_be_read(connection, before.id)
        connection.execute("DELETE FROM opinions WHERE listing_id = ?", (before.id,))
        connection.execute(
            "UPDATE matches SET summary = NULL, weighed_at = NULL, weigh_tries = 0"
            " WHERE property_id = ?",
            (before.property_id,),
        )
        connection.execute(
            "DELETE FROM pairs WHERE ? IN (one, other) AND likeness <> ? AND judge <> ?",
            (before.id, Likeness.SAME, Judge.USER),
        )
    says_more = whole_page or draft.channel is Channel.SITE or before.opened_at is None
    connection.execute(
        "UPDATE listings SET channel = ?, url = ?, title = ?, description = ?, published_at = ?,"
        " photos = ?, last_seen_at = ?,"
        " withdrawn_at = iif(closed_at IS NULL OR ?, NULL, withdrawn_at),"
        " closed_at = iif(?, NULL, closed_at) WHERE id = ?",
        (
            draft.channel if says_more else before.channel,
            draft.url or before.url,
            title,
            description,
            to_plain(draft.published_at or before.published_at),
            json.dumps(draft.photos or before.photos),
            moment,
            whole_page,
            whole_page,
            before.id,
        ),
    )


def _is_read(draft: ListingDraft) -> bool:
    """It comes with what Claude read in it."""
    return any(fact.origin is Origin.TEXT for fact in draft.facts)


def _a_field_is_gone(before: Listing, now: Listing) -> bool:
    """Whether nothing says any more what a field said, and a description may.

    « 5 pièces » is gone too once the page gives as many rooms as bedrooms: see ``strongest``.
    A garden is not, as long as its area is known.
    """
    told = {name for name, fact in strongest(before.facts).items() if fact.origin is Origin.FIELD}
    known = set(strongest(now.facts))
    if "garden_area" in known:
        known.add("garden")
    return not (told - known).isdisjoint(READ_FACTS)


def _to_be_compared(connection: sqlite3.Connection, before: Listing, now: Listing) -> bool:
    """Whether it says something else by now. It may be the home of another listing after all."""
    if (before.title, before.description, before.facts) == (now.title, now.description, now.facts):
        return False
    connection.execute("UPDATE listings SET compared_at = NULL WHERE id = ?", (now.id,))
    return True


def _leave_room(connection: sqlite3.Connection, gone: Collection[int]) -> None:
    """Those that their site has added since these were last seen may be the same homes under a
    new number, and are compared again: as long as these were for sale, they were two homes."""
    rows = connection.execute(
        "SELECT source, min(last_seen_at) FROM listings"
        " WHERE id IN (SELECT value FROM json_each(?)) GROUP BY source",
        (json.dumps(gone),),
    ).fetchall()
    connection.executemany(
        "UPDATE listings SET compared_at = NULL WHERE source = ? AND first_seen_at > ?",
        map(tuple, rows),
    )


def _to_be_read(connection: sqlite3.Connection, listing_id: int) -> None:
    connection.execute(
        "UPDATE listings SET read_at = NULL, read_tries = 0 WHERE id = ?", (listing_id,)
    )


def _add_facts(
    connection: sqlite3.Connection, listing_id: int, facts: Iterable[Fact], moment: str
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
            for fact in facts
        ],
    )


def _drop_facts(
    connection: sqlite3.Connection, listing_id: int, origin: Origin, name: str | None = None
) -> None:
    """All those of this origin, or the one with this name."""
    connection.execute(
        "DELETE FROM facts WHERE listing_id = ? AND origin = ? AND name = coalesce(?, name)",
        (listing_id, origin, name),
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
