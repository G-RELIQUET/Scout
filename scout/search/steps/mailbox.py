"""The alerts of the big sites, made into listings.

The mailbox is read from where the last pass stopped. No link is followed, and nothing changes
in it: see ``scout.search.mail.base``. What rules can't read waits for Claude: ``reading`` then
comes back to ``keep_answer``.
"""

import asyncio
import logging
from collections import Counter
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import NamedTuple

from scout.brain.schemas import PageRead
from scout.core.errors import (
    TRIES_AGAIN,
    MailboxError,
    MailboxUnreachableError,
    NoHomeError,
    SiteChangedError,
    StoreError,
    VaultClosedError,
    VaultError,
)
from scout.core.listing import Channel, Listing, ListingDraft
from scout.core.mailbox import NOBODY, Card, CardToRead, Mailbox, MailboxState, MailboxStatus
from scout.core.mentions import prices_in
from scout.core.portals import BY_KEY, Portal, portal_of
from scout.core.secrets import Vault
from scout.core.state import Control, RunReport
from scout.search.mail.base import (
    LARGEST,
    TOGETHER,
    CardRead,
    Envelope,
    Folder,
    Message,
    Opens,
    draft_of,
)
from scout.search.mail.cards import cards_of, lost_in
from scout.search.mail.rules import description_of, read_card
from scout.search.reasons import listed
from scout.search.steps.captures import its_double, keep_the_price, under_one_name
from scout.search.steps.grouping import find_home
from scout.search.steps.kit import Kit, aside
from scout.search.words import says_sold, with_words
from scout.store.mailbox import Progress

log = logging.getLogger(__name__)

SINCE = timedelta(days=30)
"""The homes of an older alert are sold, or in one that is more recent."""

_NOT_IN_THE_VAULT = (
    "Le mot de passe de cette boîte n'est plus dans le trousseau de l'ordinateur."
    " Saisissez-le à nouveau."
)
_NO_MAILBOX = "Aucune boîte n'est branchée."
_BUG = (
    "Un défaut de Scout l'a empêché de lire cette boîte. Mettez Scout à jour ; si le problème dure,"
    f" signalez-le. {TRIES_AGAIN}"
)
_NO_ALERT = (
    "La boîte répond, mais aucun des grands sites n'y a encore écrit. Créez une alerte sur chacun"
    " d'eux, vers cette adresse. Si c'est déjà fait, regardez aussi dans ses messages indésirables,"
    " que Scout ne lit pas."
)
_A_FEW = 20
"""Messages of others in thirty days: a mailbox kept for the alerts gets some from its provider."""

_MOSTLY_OTHERS = (
    " Mais elle reçoit surtout d'autres messages : {} en 30 jours. Scout ne les ouvre pas."
)
_KEEP_ONE_FOR_THEM = " Une adresse réservée aux alertes protégerait mieux votre courrier."
_NAMED = 3  # sites, when none of those that write there is one of the big ones
_LONGEST_NAME = 40  # letters. A stranger chose it

_IN_VAIN = 5
"""Passes that stop at the same message before it is left there. The server may be unwell, and is
better an hour later. If it is the message that is damaged, it would keep all the next ones from
Scout."""

_A_DAY = timedelta(days=1)
_ALERTS_A_DAY = 100
_LISTINGS_A_DAY = 300
"""For one site. Nobody has that many alerts. Whoever imitates them would bury the user under homes
that don't exist, and have Claude read them: the rest is not opened, and the user is told."""


class Kept(NamedTuple):
    """What came of a card."""

    is_new: bool = False  # and put on line since the mailbox is connected
    joined: bool = False  # Scout already had its home


def keep_card(kit: Kit, portal: Portal, card: Card, read: CardRead, sent_at: datetime) -> Kept:
    """Save the listing of this card, put it with the others of the same home, and judge it.

    As of the day when the alert was sent: that is when the home was for sale at this price. An
    alert older than the last sign of the listing teaches nothing. Raises what ``draft_of`` raises.

    Nothing proves that an alert comes from the site that it names. Of a listing that Scout has
    already, it only changes the price: it could otherwise make it another home, or have it set
    aside. The first photos stay too: others would tell a stranger when, and from where, they are
    looked at.
    """
    draft = draft_of(portal, card, read)
    draft = replace(draft, description=description_of(card, kit.towns))
    draft = with_words(draft, draft.known.kind)
    draft = under_one_name(kit, draft, draft.known)
    listings, moment = kit.store.listings, min(sent_at, kit.clock.now())
    known = listings.find(draft.source, draft.external_id)
    if known is not None:
        if moment < known.last_seen_at:
            return Kept()
        listings.still_online([known.id], moment)  # sold some time ago, it may be back
        photos = () if known.page_read else draft.photos
        keep_the_price(kit, known, draft.known.price, moment, photos)
        return Kept()
    mailbox = kit.store.mailbox.state()
    from_before = mailbox is None or moment < mailbox.connected_at
    saved = listings.save(draft, moment, starting_stock=from_before)
    return Kept(not from_before, find_home(kit, saved.listing))


def keep_answer(kit: Kit, waiting: CardToRead, read: PageRead | None) -> Kept | None:
    """What Claude read in a card that no rule could. None: no listing came of it."""
    mailbox, portal = kit.store.mailbox, BY_KEY.get(waiting.portal)
    if read is None:  # an advertisement
        mailbox.no_home(waiting.id)
        return None
    said = CardRead(title=read.title, facts=read.facts)
    kept = None
    try:
        if portal is None:  # this version of Scout knows it no more
            raise SiteChangedError(waiting.portal)
        kept = keep_card(kit, portal, waiting.card, said, waiting.sent_at)
    except NoHomeError:
        mailbox.no_home(waiting.id)
    except SiteChangedError:
        mailbox.card_read(waiting.id, found=False)
    else:
        mailbox.card_read(waiting.id, found=True)
    return kept


@dataclass(slots=True)
class _Tally:
    """What a pass has done so far."""

    found: int = 0
    new: int = 0
    joined: int = 0

    def report(self, *errors: str) -> RunReport:
        return RunReport(found=self.found, new=self.new, joined=self.joined, errors=errors)


@dataclass(slots=True)
class _Visit:
    """What a pass knows while the mailbox is open. Whatever stops it, the next one goes on from
    ``last``."""

    state: MailboxState
    folder: Folder
    since: datetime
    tally: _Tally
    last: int = 0  # all the messages until this one were looked at
    asked: int | None = None  # the one that the server is giving. None: several at once
    envelope: Envelope | None = None  # of this one, once it is known
    tries: int = 0  # passes that have asked for this one, once this pass is counted among them


class MailboxPass:
    """A task of the loop, and its answer when the user connects a mailbox."""

    def __init__(self, kit: Kit, vault: Vault, opens: Opens, *, every: timedelta) -> None:
        self._kit = kit
        self._store = kit.store
        self._vault = vault
        self._opens = opens
        self._every = every
        self._turn = asyncio.Lock()
        """Two sign-ins at once with a wrong password bring a mailbox closer to being locked."""

    def wanted(self) -> bool:
        """Not when it was refused: only the user can change that."""
        state, now = self._store.mailbox.state(), self._kit.clock.now()
        if state is None or state.status is MailboxStatus.REFUSED:
            return False
        tried = state.tried_at
        return tried is None or not tried <= now < tried + self._every

    async def run(self) -> RunReport:
        """Read every message that came since the last pass, the oldest first.

        - Only the big sites are listened to. Of any other message, nothing is asked but who sent
          it, when, and its size.
        - What an alert gave is saved before the next one is asked for, and it is never looked at
          again: a pass that is cut goes on from there.
        - An alert that can't be read is counted, shown to the user, and stops nothing. One that
          the server can't give, or on which Scout fails, stops the pass: it is asked for again at
          the next ones, then counted too. So is one on which Scout itself dies, without a word:
          each try is counted before.
        - Of one site, no more than ``_LISTINGS_A_DAY`` are read.
        - A refusal is not tried again. A silence is, at the next pass.
        - Whatever stops it, the user is told on the page of the mailbox.
        """
        async with self._turn:
            state = await aside(self._store.mailbox.state)
            if state is None or state.status is MailboxStatus.REFUSED:
                return RunReport()
            tally, since = _Tally(), self._kit.clock.now() - SINCE
            try:
                async with self._opened(state.mailbox) as folder:
                    is_over = await self._read_on(_Visit(state, folder, since, tally))
            except (MailboxError, VaultError) as error:
                await aside(self._note, state.mailbox, error)
                return tally.report(str(error))
            except Exception as error:
                why = str(error) if isinstance(error, StoreError) else _BUG  # it says what to do
                now, status = self._kit.clock.now(), MailboxStatus.UNREACHABLE
                await aside(self._store.mailbox.failed, state.mailbox, status, why, now)
                raise
            if is_over:
                await aside(self._store.mailbox.answered, state.mailbox, self._kit.clock.now())
            return tally.report()

    async def test(self, control: Control) -> str:
        """Sign in at once and say what is there, even during a pause. The pass reads it later: it
        may have been refused meanwhile, with the password that this one replaces."""
        async with self._turn:
            state = await aside(self._store.mailbox.state)
            if state is None:
                return _NO_MAILBOX
            try:
                async with self._opened(state.mailbox) as folder:
                    envelopes = await self._lately(folder)
            except (MailboxError, VaultError) as error:
                await aside(self._note, state.mailbox, error)
                return str(error)
            await aside(self._store.mailbox.let_in, state.mailbox)
        return _what_is_there(envelopes)

    async def _lately(self, folder: Folder) -> list[Envelope]:
        """Of all that was received. A message that the server can't give is for the pass to deal
        with."""
        since, found = self._kit.clock.now() - SINCE, []
        for some in _in_packets(await aside(folder.numbers, 0, since)):
            try:
                found += await aside(folder.envelopes, some)
            except MailboxUnreachableError:
                if not found:
                    raise
                break
        return [one for one in found if one.sent_at >= since]

    @asynccontextmanager
    async def _opened(self, mailbox: Mailbox) -> AsyncIterator[Folder]:
        """Closed whatever happens, even when the pass is cut while it opens."""
        opened: list[Folder] = []
        try:
            await aside(self._open, mailbox, opened)
            yield opened[0]
        finally:
            for folder in opened:
                await aside(folder.close)

    def _open(self, mailbox: Mailbox, opened: list[Folder]) -> None:
        password = self._vault.get(mailbox.address)
        if not password:
            raise VaultError(_NOT_IN_THE_VAULT)
        opened.append(self._opens(mailbox, password))

    def _note(self, mailbox: Mailbox, error: MailboxError | VaultError) -> None:
        may_pass = isinstance(error, MailboxUnreachableError | VaultClosedError)
        status = MailboxStatus.UNREACHABLE if may_pass else MailboxStatus.REFUSED
        self._store.mailbox.failed(mailbox, status, str(error), self._kit.clock.now())

    async def _read_on(self, visit: _Visit) -> bool:
        """False when the user has changed something meanwhile: what comes next is for the next
        pass, with this new mailbox or this new password."""
        before = await aside(self._store.mailbox.progress)
        goes_on = before.validity == visit.folder.validity
        visit.last = before.last_uid if goes_on else 0
        numbers = await aside(visit.folder.numbers, visit.last, visit.since)
        # The last pass has stopped there: Scout must know at which message.
        packets = _in_packets(numbers, one_by_one=goes_on and before.stops > 0)
        try:
            for some in packets:
                if not await self._read_some(visit, some):
                    return False
        except StoreError:  # held against no message: the next one would meet it too
            if visit.tries:
                await aside(self._forgive, visit)
            raise
        except Exception:
            await aside(self._stop_at, visit)
            raise
        await aside(self._advance, visit)
        return True

    async def _read_some(self, visit: _Visit, some: Sequence[int]) -> bool:
        given = await self._envelopes(visit, some)
        for uid in some:
            if uid not in given and len(some) > 1:
                given |= await self._envelopes(visit, [uid])
            envelope = given.get(uid)  # None: deleted meanwhile
            if envelope is not None and envelope.sent_at >= visit.since and _sender_of(envelope):
                if await aside(self._store.mailbox.state) != visit.state:
                    return False
                visit.asked, visit.envelope = uid, envelope
                if await aside(self._begin, visit):
                    await self._open_alert(visit, envelope)
                else:
                    await aside(self._leave, visit)
            visit.last = uid
        return True

    async def _envelopes(self, visit: _Visit, some: Sequence[int]) -> dict[int, Envelope]:
        visit.asked, visit.envelope = some[0] if len(some) == 1 else None, None
        visit.tries = 0
        return {one.uid: one for one in await aside(visit.folder.envelopes, some)}

    async def _open_alert(self, visit: _Visit, envelope: Envelope) -> None:
        try:
            message = await self._message(visit.folder, envelope)
        except LookupError:  # deleted meanwhile
            return
        await aside(self._read, visit, envelope, message)

    def _begin(self, visit: _Visit) -> bool:
        """Count this try, before anything else: a message that fills the memory has Scout killed,
        and would do so for ever. False: this one is not to be opened."""
        self._count(visit)
        sent_at, portal = visit.envelope.sent_at, _sender_of(visit.envelope)
        alerts, listings = self._store.mailbox.opened(portal.key, sent_at - _A_DAY, sent_at)
        return visit.tries <= _IN_VAIN and alerts < _ALERTS_A_DAY and listings < _LISTINGS_A_DAY

    def _count(self, visit: _Visit) -> None:
        self._advance(visit)
        visit.tries = self._store.mailbox.begins(visit.state.mailbox)

    def _stop_at(self, visit: _Visit) -> None:
        """The next pass starts again there, but after ``_IN_VAIN`` of them."""
        if not visit.tries:
            self._count(visit)
        if visit.asked is not None and visit.tries >= _IN_VAIN:
            self._leave(visit)

    def _forgive(self, visit: _Visit) -> None:
        try:
            self._store.mailbox.forgive(visit.state.mailbox)
        except StoreError:  # the same failure again: the first one is told
            log.warning("a try can't be taken back")

    def _leave(self, visit: _Visit) -> None:
        """A message that is not read is counted, whoever wrote it, and never asked for again."""
        known = visit.envelope
        portal = _sender_of(known) if known else None
        self._store.mailbox.saw(
            visit.state.mailbox,
            visit.folder.validity,
            visit.asked,
            portal=portal.key if portal else NOBODY,
            sent_at=known.sent_at if known else self._kit.clock.now(),
            unread=1,
        )
        visit.last = visit.asked
        self._advance(visit)

    async def _message(self, folder: Folder, envelope: Envelope) -> Message | None:
        """None: nobody can read it. It must not come back at every pass."""
        if envelope.size > LARGEST:
            return None
        try:
            message = await aside(folder.message, envelope.uid)
        except MailboxError:
            raise
        except Exception:
            log.exception("a message of the mailbox can't be read")
            return None
        if message is None:
            raise LookupError(envelope.uid)
        return message

    def _advance(self, visit: _Visit) -> None:
        progress = Progress(validity=visit.folder.validity, last_uid=visit.last)
        self._store.mailbox.advance(visit.state.mailbox, progress)

    def _read(self, visit: _Visit, envelope: Envelope, message: Message | None) -> None:
        """One alert, and nothing else depends on it."""
        portal = _sender_of(envelope)
        cards, unread = _cut(message, portal)
        left, found, shown = [], 0, len(cards) + unread
        for card in cards:
            try:
                is_sold = _says_sold(portal, card)
                if is_sold and len(prices_in(card.text)) < 2:
                    self._close(portal, card, envelope.sent_at)
                    continue
                # Of several homes that nobody could tell apart, which one is sold? Claude says.
                read = None if is_sold else read_card(card, self._kit.towns)
                if read is None:
                    left.append(card)
                    continue
                kept = keep_card(self._kit, portal, card, read, envelope.sent_at)
            except SiteChangedError:  # too little was found
                left.append(card)
            except NoHomeError:  # a rental, a garage: nothing is missing
                continue
            except StoreError:
                raise
            except Exception:  # an odd card must not keep the others waiting
                log.exception("%s: a listing of an alert can't be read", portal.key)
                unread += 1
            else:
                found += 1
                visit.tally.new += kept.is_new
                visit.tally.joined += kept.joined
        visit.tally.found += found
        self._store.mailbox.saw(
            visit.state.mailbox,
            visit.folder.validity,
            envelope.uid,
            portal=portal.key,
            sent_at=envelope.sent_at,
            found=found,
            unread=unread,
            shown=shown,
            cards=left,
        )
        visit.last = envelope.uid
        self._advance(visit)

    def _close(self, portal: Portal, card: Card, sent_at: datetime) -> None:
        """The home that is now sold may be one that Scout shows."""
        known = self._shown(portal, card)
        if known is not None and sent_at > known.last_seen_at:
            self._store.listings.close(known.id, min(sent_at, self._kit.clock.now()))

    def _shown(self, portal: Portal, card: Card) -> Listing | None:
        """The listing of a card that says « Sous compromis ». When its link hides its number, it is
        found by what the rest of the card says."""
        if card.url and (number := portal.number(card.url)):
            return self._store.listings.find(portal.key, number)
        lines = (replace(card, text=line) for line in card.text.splitlines())
        still = replace(
            card, text="\n".join(one.text for one in lines if not _says_sold(portal, one))
        )
        read = read_card(still, self._kit.towns)
        if read is None:
            return None
        try:
            draft = draft_of(portal, still, read)
        except (NoHomeError, SiteChangedError):
            return None
        there = self._store.listings.find(draft.source, draft.external_id)
        return there or its_double(self._kit, draft, draft.known)


def _in_packets(numbers: Sequence[int], *, one_by_one: bool = False) -> Iterator[Sequence[int]]:
    """``one_by_one``: those of the first packet. It is where the last pass has stopped."""
    alone = numbers[:TOGETHER] if one_by_one else []
    yield from ([uid] for uid in alone)
    for first in range(len(alone), len(numbers), TOGETHER):
        yield numbers[first : first + TOGETHER]


def _cut(message: Message | None, portal: Portal) -> tuple[tuple[Card, ...], int]:
    """The listings of an alert, and how many are missing. One, when nobody can read it."""
    if message is None:
        return (), 1
    try:
        cards = cards_of(message, portal)
        return cards, lost_in(message, portal, cards)
    except Exception:
        log.exception("%s: an alert can't be cut into its listings", portal.key)
        return (), 1


def _says_sold(portal: Portal, card: Card) -> bool:
    """« Sous compromis », on a line of its own: Claude would take it for a home on sale."""
    lines = " | ".join(card.text.splitlines())
    draft = ListingDraft(source=portal.key, external_id="", channel=Channel.MAIL, description=lines)
    return says_sold(draft, portal.label)


def _sender_of(envelope: Envelope) -> Portal | None:
    return portal_of(_host_of(envelope))


def _host_of(envelope: Envelope) -> str:
    return envelope.sender.rpartition("@")[2]


def _what_is_there(envelopes: Sequence[Envelope]) -> str:
    many = Counter(portal.label for one in envelopes if (portal := _sender_of(one)))
    others = [_host_of(one) for one in envelopes if _sender_of(one) is None]
    is_kept_for_them = len(others) <= max(_A_FEW, many.total())
    advice = "" if is_kept_for_them else _KEEP_ONE_FOR_THEM
    if not many:
        return _NO_ALERT + _who_writes(others) + advice
    seen = listed([f"{label} ({count})" for label, count in many.most_common()], "et")
    warning = "" if is_kept_for_them else _MOSTLY_OTHERS.format(len(others))
    return (
        f"La boîte répond. Messages reçus depuis 30 jours : {seen}."
        f" Scout les lira à son prochain passage.{warning}{advice}"
    )


def _who_writes(hosts: Sequence[str]) -> str:
    """An alert that was forwarded, or that comes from an address nobody has seen yet, is not
    recognised: this is how the user finds out."""
    if not hosts:
        return ""
    many = Counter(host for host in hosts if 0 < len(host) <= _LONGEST_NAME)
    names = ", ".join(host for host, _ in many.most_common(_NAMED))
    names += "…" if len(many) > _NAMED else ""
    count = "un autre message" if len(hosts) == 1 else f"{len(hosts)} autres messages"
    return f" Elle a reçu {count} en 30 jours{names and f' ({names})'}. Scout ne les ouvre pas."
