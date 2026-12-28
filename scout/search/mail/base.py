"""What an e-mail is to Scout, and what comes of it.

The mailbox is opened for reading only: nothing in it is ever marked, moved nor deleted. No link
is followed: what Scout keeps of an alert is written in it.

An alert goes through three hands: ``cards_of`` cuts it into the listings that it shows,
``read_card`` reads each of them by rules, and Claude reads those that it can't. Then ``draft_of``
makes a listing of what was read, the same way for both.
"""

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from urllib.parse import urlsplit

from scout.core.errors import NoHomeError, SiteChangedError
from scout.core.listing import (
    Channel,
    Fact,
    Facts,
    Kind,
    ListingDraft,
    Origin,
    SaleForm,
    Transaction,
    merge,
)
from scout.core.mailbox import Card, Mailbox
from scout.core.mentions import OUTRIGHT, prices_in
from scout.core.portals import Portal
from scout.search.words import price_on_request

NAMELESS = "alerte-"
"""How the name of a listing begins, when the links of its alert hide the one that it has."""

LARGEST = 3_000_000
"""Bytes. An alert holds words and links, its photos stay on its site: a hundred times less."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Envelope:
    """All that Scout asks about a message that no big site has sent."""

    uid: int
    sender: str  # "alertes@leboncoin.fr", in small letters. "" when there is no telling
    sent_at: datetime  # when the mailbox received it
    size: int  # bytes


@dataclass(frozen=True, slots=True, kw_only=True)
class Message:
    envelope: Envelope
    subject: str = ""
    html: str = ""  # "" when it has none
    text: str = ""


TOGETHER = 100
"""Messages whose ``Envelope`` is asked for at once, at most."""


class Folder(Protocol):
    """A folder opened with ``EXAMINE``: its server itself then refuses any change.

    Every call blocks, for some seconds at most, and may raise a ``MailboxError``. It does so too
    for a message that is there and that the server can't give: maybe later.
    """

    validity: int  # changes when the numbers of the messages start again

    def numbers(self, after: int, since: datetime) -> list[int]:
        """Those of the messages above ``after``, the oldest first. A server only knows days: some
        may have been received a little before ``since``."""
        ...

    def envelopes(self, uids: Sequence[int]) -> list[Envelope]:
        """Those that the server gives, of these ``TOGETHER`` messages at most. One that is missing
        was deleted meanwhile, or can't be given: asked for alone, it is no longer there, or it
        raises."""
        ...

    def message(self, uid: int) -> Message | None:
        """None when it is no longer there. It stays unread for the user."""
        ...

    def close(self) -> None:
        """Say goodbye. Never an error: there was nothing to save."""
        ...


Opens = Callable[[Mailbox, str], Folder]
"""``scout.search.mail.imap.open_folder``, given the password."""


_GAP = r"[^\S\n]"  # on the same line
_THE_LOWEST = re.compile(
    rf"(?:à partir d[e'’]|\bdès){_GAP}{{0,3}}:?{_GAP}{{0,3}}"
    rf"(\d{{1,9}}(?:(?:{_GAP}|\.)\d{{3}}){{0,3}})(?!\d)",
    re.IGNORECASE,
)
"""« À partir de 239 900 € »"""


@dataclass(frozen=True, slots=True, kw_only=True)
class CardRead:
    """What a card says, by the rules or by Claude."""

    title: str  # its own words: « Maison 5 pièces 112 m² »
    facts: tuple[Fact, ...]  # ``Origin.ADDRESS``: an alert is a list that its site sends


def draft_of(portal: Portal, card: Card, read: CardRead) -> ListingDraft:
    """The listing of a card, under the name that its site gives it.

    When its number is hidden in a link that counts the clicks, it is named after what stays the
    same from one alert to the next: its town, its kind, its rooms, its areas and its first
    photo. Not its price, for an alert may well be about its drop, unless there is no photo to
    tell it from the next flat of the same size.

    A kind of sale that the card names, and that nobody read in it, is for the user to check
    (``sale_unsure``): the price of « viager occupé » would pass for that of the home.

    ``NoHomeError`` for a rental, a garage or an office, and for a price « à partir de »: that of
    a whole building, or of a builder's advertisement. ``SiteChangedError`` when too little is
    said for the user to know which home it is.
    """
    known = merge(read.facts)
    lowest = {re.sub(r"\D", "", one[1]) for one in _THE_LOWEST.finditer(card.text)}
    if known.transaction is Transaction.RENT or known.kind is Kind.OTHER:
        raise NoHomeError("Cette annonce n'est pas celle d'un logement à vendre.")
    if str(known.price) in lowest:
        raise NoHomeError("Cette annonce ne montre pas un logement précis.")
    doubt = _sale_to_check(known, card)
    if not _is_enough(known, card, doubt):
        raise SiteChangedError("Cette annonce en dit trop peu.")
    said = {one.name: one.value for one in read.facts}
    if doubt:
        said["sale_unsure"] = doubt
    if portal.seller is not None:
        said["seller"] = portal.seller
    return ListingDraft(
        source=portal.key,
        external_id=(portal.number(card.url) if card.url else None) or _name(known, card),
        channel=Channel.MAIL,
        url=portal.address(card.url) if card.url and portal.owns(card.url) else None,
        title=read.title,
        photos=card.photos,
        facts=tuple(Fact(name, value, Origin.ADDRESS) for name, value in said.items()),
    )


def _sale_to_check(known: Facts, card: Card) -> frozenset[SaleForm]:
    """The kinds of sale that the card names, or that Claude was not sure of, less those read."""
    named = frozenset(form for form, words in OUTRIGHT.items() if words.search(card.text))
    return (named | (known.sale_unsure or frozenset())) - (known.sale_forms or frozenset())


def _is_enough(known: Facts, card: Card, doubt: frozenset[SaleForm]) -> bool:
    """A price, or the reason why there is none, and something of the home itself.

    Some alerts leave out the price of a home without a word. Its town and its size are then
    enough, unless the card holds an amount: it is a price that nobody has read.
    """
    where, size = known.city or known.postcode, known.living_area or known.land_area
    if known.price or known.sale_forms or doubt or price_on_request(card.text):
        return bool(where or size)
    return bool(where and size and not prices_in(card.text))


def _name(known: Facts, card: Card) -> str:
    photo = urlsplit(card.photos[0]).path if card.photos else known.price
    home = (known.postcode or known.city, known.kind, known.rooms)
    words = json.dumps([str(one) for one in (*home, known.living_area, known.land_area, photo)])
    return f"{NAMELESS}{hashlib.sha256(words.encode()).hexdigest()[:16]}"
