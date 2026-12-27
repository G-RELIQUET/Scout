"""The alerts of the big sites, from the mailbox to a listing. Reading them is tested apart."""

import asyncio
import logging
from collections.abc import Callable, Sequence
from copy import copy
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

import pytest

from scout.brain.schemas import PageRead
from scout.core.errors import (
    MailboxRefusedError,
    MailboxUnreachableError,
    NoHomeError,
    SiteChangedError,
    StoreError,
    VaultClosedError,
    VaultError,
)
from scout.core.listing import (
    Channel,
    Fact,
    Kind,
    ListingDraft,
    Origin,
    SaleForm,
    Transaction,
)
from scout.core.mailbox import NOBODY, AlertSeen, Card, Mailbox, MailboxStatus
from scout.core.portals import BY_KEY
from scout.core.state import Control, ControlKind, RunReport
from scout.core.verdict import Outcome
from scout.search.mail.base import TOGETHER, CardRead, Envelope, Message
from scout.search.steps import mailbox as step
from scout.search.steps.mailbox import LARGEST, SINCE, MailboxPass, keep_answer, keep_card
from scout.store.mailbox import Progress
from tests.fakes import START, FakeVault
from tests.search.steps.world import DAY, HOUR, Site, World

BOX = Mailbox(address="mes.alertes@exemple.fr", server="imap.exemple.fr")
OTHER_BOX = Mailbox(address="autre@exemple.fr", server="imap.exemple.fr")
PASSWORD = "abcd efgh"
EVERY = timedelta(minutes=10)
FACADE = "https://photos.example/2900000001/facade.jpg"
LEBONCOIN = "no.reply@leboncoin.fr"
REFUSED = "Cette boîte refuse ce mot de passe."
SILENT = "Cette boîte ne répond pas."


def advert(number: str | None = "2900000001", *, photo: str | None = FACADE, **said):
    """A listing of an alert, and what rules find in it."""
    url = number and f"https://www.leboncoin.fr/ad/ventes_immobilieres/{number}"
    known = {"kind": Kind.HOUSE, "city": "Nantes", "postcode": "44000", "price": 300_000}
    known |= {"living_area": 112, "rooms": 5} | said
    read = CardRead(
        title="Maison 5 pièces 112 m²",
        facts=tuple(Fact(k, v, Origin.ADDRESS) for k, v in known.items() if v is not None),
    )
    return Card(text=f"Annonce {number}", url=url, photos=(photo,) if photo else ()), read


def unread(outcome: Exception | None, number: str = "2900000002"):
    """One of which rules say that, instead of what it holds."""
    return advert(number)[0], outcome


class Killed(BaseException):
    """The system has stopped Scout: nothing of what comes next is run."""


def gives_all(uids: Sequence[int]) -> Sequence[int]:
    return uids


@dataclass
class Inbox:
    """An invented mailbox, the door that leads to it, and the readers of what it holds."""

    clock: Callable[[], datetime]
    validity: int = 7
    envelopes_there: list[Envelope] = field(default_factory=list)
    holds: dict[int, list | Exception] = field(default_factory=dict)  # by the number of a message
    failure: Exception | None = None  # comes in place of the door
    signed_in: list[tuple[Mailbox, str]] = field(default_factory=list)
    opened: list[int] = field(default_factory=list)  # the messages that Scout has read whole
    searched: list[tuple[int, datetime]] = field(default_factory=list)
    asked: list[Sequence[int]] = field(default_factory=list)  # their envelopes, together
    closed: int = 0
    on_search: Callable[[], object] = lambda: None
    gives: Callable[[Sequence[int]], Sequence[int]] = gives_all  # of the envelopes asked for
    on_message: Callable[[int], object] = lambda uid: None

    def receive(self, *adverts, sender=LEBONCOIN, ago=timedelta(), size=40_000) -> int:
        """One more message. Returns its number."""
        uid = len(self.envelopes_there) + 1
        sent_at = self.clock() - ago
        self.envelopes_there.append(Envelope(uid=uid, sender=sender, sent_at=sent_at, size=size))
        self.holds[uid] = list(adverts)
        return uid

    def opens(self, mailbox: Mailbox, password: str) -> "Inbox":
        self.signed_in.append((mailbox, password))
        if self.failure is not None:
            raise copy(self.failure)
        return self

    def numbers(self, after: int, since: datetime) -> list[int]:
        self.searched.append((after, since))
        self.on_search()
        there = [one for one in self.envelopes_there if one.sent_at >= since - DAY]
        return [one.uid for one in there if one.uid > after]

    def envelopes(self, uids: Sequence[int]) -> list[Envelope]:
        self.asked.append(tuple(uids))
        given = self.gives(uids)
        return [one for one in self.envelopes_there if one.uid in given]

    def message(self, uid: int) -> Message | None:
        self.opened.append(uid)
        self.on_message(uid)
        envelope = self.envelopes_there[uid - 1]
        return Message(envelope=envelope, text=str(uid)) if uid in self.holds else None

    def close(self) -> None:
        self.closed += 1

    def cards_of(self, message: Message, portal) -> tuple[Card, ...]:
        inside = self.holds[int(message.text)]
        if isinstance(inside, Exception):
            raise copy(inside)
        return tuple(card for card, _ in inside)

    def read_card(self, card: Card, towns) -> CardRead | None:
        """The same thing of a card, and of what is left of it without its line « Vendu »."""
        whole = [inside for inside in self.holds.values() if isinstance(inside, list)]
        lines = set(card.text.splitlines())
        outcome = next(
            found
            for inside in whole
            for one, found in inside
            if replace(one, text=card.text) == card and lines <= set(one.text.splitlines())
        )
        if isinstance(outcome, Exception):
            raise copy(outcome)
        return outcome


@pytest.fixture
def site() -> Site:
    return Site()


@pytest.fixture
def world(tmp_path, site) -> World:
    world = World.open(tmp_path / "scout.db", site)
    world.store.mailbox.connect(BOX, START - HOUR)
    return world


@pytest.fixture
def inbox(world, monkeypatch) -> Inbox:
    inbox = Inbox(world.clock.now)
    monkeypatch.setattr(step, "cards_of", inbox.cards_of)
    monkeypatch.setattr(step, "read_card", inbox.read_card)
    return inbox


@pytest.fixture
def vault() -> FakeVault:
    return FakeVault({BOX.address: PASSWORD})


@pytest.fixture
def mailbox(world, inbox, vault) -> MailboxPass:
    return MailboxPass(world.kit, vault, inbox.opens, every=EVERY)


def read(mailbox: MailboxPass) -> RunReport:
    return asyncio.run(mailbox.run())


ASKED = Control(id=1, kind=ControlKind.TEST_MAILBOX, payload={}, asked_at=START)


def test(mailbox: MailboxPass) -> str:
    return asyncio.run(mailbox.test(ASKED))


test.__test__ = False


def alerts(world) -> list[AlertSeen]:
    return world.store.mailbox.alerts(START - 90 * DAY)


def listing(world, number="2900000001"):
    return world.store.listings.find("leboncoin", number)


# --- A pass ----------------------------------------------------------------------


def test_an_alert_becomes_a_listing_without_asking_its_site_anything(world, inbox, mailbox):
    inbox.receive(advert())
    assert read(mailbox) == RunReport(found=1, new=1)
    found = listing(world)
    assert (found.channel, found.title) == (Channel.MAIL, "Maison 5 pièces 112 m²")
    assert found.url == "https://www.leboncoin.fr/ad/ventes_immobilieres/2900000001"
    assert (found.known.price, found.known.living_area, found.photos) == (300_000, 112, (FACADE,))
    assert {fact.origin for fact in found.facts} == {Origin.ADDRESS}
    assert (found.first_seen_at, found.starting_stock, found.page_read) == (START, False, False)
    assert world.store.matches.of(found.property_id)[1].outcome is Outcome.KEPT
    assert world.asked == []
    assert inbox.signed_in == [(BOX, PASSWORD)]
    assert inbox.closed == 1
    state = world.store.mailbox.state()
    assert (state.status, state.read_at) == (MailboxStatus.WORKING, START)
    assert alerts(world) == [AlertSeen(portal="leboncoin", sent_at=START, found=1)]


def test_of_any_other_message_only_the_envelope_is_seen(world, inbox, mailbox):
    for sender in ("", "ami@exemple.fr", "alertes@notleboncoin.fr", "leboncoin.fr@exemple.fr"):
        inbox.receive(advert(), sender=sender)
    inbox.receive(advert(), sender="alertes@email.leboncoin.fr")
    assert read(mailbox).found == 1
    assert inbox.opened == [5]
    assert len(alerts(world)) == 1


def test_the_next_pass_goes_on_from_there(world, inbox, mailbox):
    inbox.receive(advert())
    inbox.receive(sender="ami@exemple.fr")
    read(mailbox)
    inbox.receive(advert("2900000003"))
    assert read(mailbox) == RunReport(found=1, new=1)
    assert inbox.opened == [1, 3]
    assert inbox.searched == [(0, START - SINCE), (2, START - SINCE)]
    assert inbox.asked == [(1, 2), (3,)]
    assert world.store.mailbox.progress() == Progress(validity=7, last_uid=3)


def test_a_folder_that_numbers_its_messages_anew_is_read_again(world, inbox, mailbox):
    inbox.receive(advert())
    read(mailbox)
    inbox.validity = 8
    assert read(mailbox) == RunReport(found=1)
    assert inbox.searched[-1] == (0, START - SINCE)
    assert world.store.mailbox.progress() == Progress(validity=8, last_uid=1)
    assert alerts(world) == [AlertSeen(portal="leboncoin", sent_at=START, found=1)]


def test_the_messages_come_in_packets_the_oldest_first(world, inbox, mailbox):
    for _ in range(2 * TOGETHER):
        inbox.receive(sender="ami@exemple.fr")
    inbox.receive(advert())
    assert read(mailbox).found == 1
    assert [(some[0], some[-1]) for some in inbox.asked] == [(1, 100), (101, 200), (201, 201)]
    assert world.store.mailbox.progress().last_uid == 2 * TOGETHER + 1


def test_an_alert_from_before_the_mailbox_was_connected_is_no_news(world, inbox, mailbox):
    inbox.receive(advert(), ago=2 * DAY)
    inbox.receive(advert("2900000003"), ago=SINCE + HOUR)
    assert read(mailbox) == RunReport(found=1)
    found = listing(world)
    assert (found.first_seen_at, found.starting_stock) == (START - 2 * DAY, True)
    assert listing(world, "2900000003") is None


@pytest.mark.parametrize("failure", [ValueError("boom"), RecursionError(), SiteChangedError("?")])
def test_an_alert_that_nobody_can_read_stops_nothing(world, inbox, mailbox, failure, caplog):
    first = inbox.receive()
    inbox.holds[first] = failure
    inbox.receive(advert())
    assert read(mailbox) == RunReport(found=1, new=1)
    good, bad = alerts(world)
    assert (good.found, good.unread) == (1, 0)
    assert (bad.found, bad.unread) == (0, 1)
    assert [one.levelno for one in caplog.records] == [logging.ERROR]
    assert read(mailbox) == RunReport()  # nor does it come back


def test_a_message_that_the_mailbox_gives_in_an_odd_shape_stops_nothing(world, inbox, mailbox):
    def odd(uid):
        if uid == 1:
            raise UnicodeError("odd")

    inbox.on_message = odd
    inbox.receive(advert())
    inbox.receive(advert("2900000003"))
    assert read(mailbox) == RunReport(found=1, new=1)
    assert [one.unread for one in alerts(world)] == [0, 1]


def test_a_huge_message_is_not_asked_for(world, inbox, mailbox):
    inbox.receive(advert(), size=LARGEST + 1)
    inbox.receive(advert("2900000003"), size=LARGEST)
    assert read(mailbox).found == 1
    assert inbox.opened == [2]
    assert [one.unread for one in alerts(world)] == [0, 1]


def test_a_message_deleted_meanwhile_is_let_go(world, inbox, mailbox):
    del inbox.holds[inbox.receive(advert())]
    inbox.receive(advert("2900000003"))
    assert read(mailbox) == RunReport(found=1, new=1)
    assert len(alerts(world)) == 1


def test_a_listing_that_was_not_seen_in_an_alert_is_told(world, inbox, mailbox, monkeypatch):
    """The user can look at this alert. A home that vanished without a word would be the worst."""
    monkeypatch.setattr(step, "lost_in", lambda message, portal, cards: 3 - len(cards))
    inbox.receive(advert())
    assert read(mailbox) == RunReport(found=1, new=1)
    (seen,) = alerts(world)
    assert (seen.found, seen.unread) == (1, 2)


def test_an_odd_listing_does_not_keep_the_others_waiting(world, inbox, mailbox, caplog):
    inbox.receive(unread(ValueError("odd")), advert())
    assert read(mailbox) == RunReport(found=1, new=1)
    (seen,) = alerts(world)
    assert (seen.found, seen.unread, seen.waiting) == (1, 1, 0)
    assert "odd" in caplog.text


def test_a_failure_of_the_database_is_no_oddity(world, inbox, mailbox):
    inbox.receive(unread(StoreError("Le disque est plein.")))
    with pytest.raises(StoreError):
        read(mailbox)
    assert inbox.closed == 1
    assert world.store.mailbox.progress().last_uid == 0
    assert world.store.mailbox.progress().stops == 0, "no message is to blame"
    state = world.store.mailbox.state()
    assert (state.status, state.problem) == (MailboxStatus.UNREACHABLE, "Le disque est plein.")


def test_half_of_an_emoji_keeps_no_other_listing_waiting(world, inbox, mailbox):
    """The end of a title that was cut too short. No file takes it, nor does the database."""
    leaflet, _ = advert("2900000002")
    inbox.receive((replace(leaflet, text="Maison 5 pièces \ud83c\n300 000 €"), None), advert())
    assert read(mailbox) == RunReport(found=1, new=1)
    (waiting,) = world.store.mailbox.waiting(9)
    assert waiting.card.text.split() == ["Maison", "5", "pièces", "300", "000", "€"]


def _badged(badge: str, read: bool):
    """The same home, with this written on a line of its card."""
    card, found = advert()
    return replace(card, text=f"Maison 5 pièces\n{badge}\n300 000 €"), found if read else None


@pytest.mark.parametrize("badge", ["SOUS COMPROMIS", "Sous offre", "Vendu"])
@pytest.mark.parametrize("read_by_rules", [True, False])
def test_a_home_that_is_sold_is_neither_shown_nor_given_to_claude(
    world, inbox, mailbox, badge, read_by_rules
):
    inbox.receive(_badged(badge, read_by_rules))
    assert read(mailbox) == RunReport()
    assert listing(world) is None
    assert not world.store.waits_for_claude()


@pytest.mark.parametrize(("ago", "online"), [(timedelta(), False), (2 * DAY, True)])
def test_a_home_said_sold_is_sold_if_scout_shows_it(world, inbox, mailbox, ago, online):
    """Unless Scout has had news of it since."""
    inbox.receive(advert(), ago=DAY)
    read(mailbox)
    inbox.receive(_badged("Vendu", read=True), ago=ago)
    assert read(mailbox) == RunReport()
    assert bool(world.online("leboncoin")) is online


@pytest.mark.parametrize("number", ["2900000001", None])
def test_a_home_said_sold_is_found_without_its_number(world, inbox, mailbox, number):
    """The links of some alerts hide it: the rest of the card says which home it is."""
    inbox.receive(advert(number), ago=DAY)
    read(mailbox)
    assert len(world.online("leboncoin")) == 1
    sold, found = _badged("Sous compromis", read=True)
    inbox.receive((replace(sold, url=None), found))
    assert read(mailbox) == RunReport()
    assert world.online("leboncoin") == set()


def test_a_home_said_sold_that_nobody_can_name_closes_no_other(world, inbox, mailbox):
    inbox.receive(advert(), advert("2900000003", photo=None), ago=DAY)
    read(mailbox)
    sold, found = _badged("Vendu", read=True)
    for outcome in (None, NoHomeError("Une location."), found):  # the last one: two are alike
        if isinstance(outcome, Exception):
            outcome = advert(kind=Kind.OTHER)[1]
        inbox.receive((replace(sold, url=None), outcome))
        assert read(mailbox) == RunReport()
        inbox.holds.clear()
    assert world.online("leboncoin") == {"2900000001", "2900000003"}


@pytest.mark.parametrize("read_by_rules", [True, False])
def test_one_home_sold_among_several_hides_no_other(world, inbox, mailbox, read_by_rules):
    """The alert could not be cut. Its link is that of the first home, and another one is sold."""
    inbox.receive(advert(), ago=DAY)
    read(mailbox)
    leaflet, found = advert()
    several = "Maison 5 pièces\n300 000 €\nVilla 6 pièces\nSous compromis\n410 000 €"
    inbox.receive((replace(leaflet, text=several), found if read_by_rules else None))
    assert read(mailbox) == RunReport()
    assert world.online("leboncoin") == {"2900000001"}
    assert [one.waiting for one in alerts(world)] == [1, 0]


@pytest.mark.parametrize("badge", ["Vendu loué", "Vendu : 3 lots sur 5"])
def test_a_home_sold_with_its_tenant_is_still_for_sale(world, inbox, mailbox, badge):
    inbox.receive(_badged(badge, True))
    assert read(mailbox) == RunReport(found=1, new=1)


@pytest.mark.parametrize("outcome", [None, SiteChangedError("Trop peu.")])
def test_what_rules_cannot_read_waits_for_claude(world, inbox, mailbox, outcome):
    odd = unread(outcome)
    inbox.receive(advert(), odd)
    assert read(mailbox) == RunReport(found=1, new=1)
    (seen,) = alerts(world)
    assert (seen.found, seen.unread, seen.waiting) == (1, 0, 1)
    (waiting,) = world.store.mailbox.waiting(9)
    assert (waiting.portal, waiting.sent_at, waiting.card) == ("leboncoin", START, odd[0])
    assert world.store.waits_for_claude()


@pytest.mark.parametrize(
    "rental",
    [
        unread(NoHomeError("Une location.")),
        advert(transaction=Transaction.RENT),
        advert(kind=Kind.OTHER),
    ],
)
def test_a_rental_or_a_garage_is_left_aside_in_silence(world, inbox, mailbox, rental):
    inbox.receive(rental)
    assert read(mailbox) == RunReport()
    assert alerts(world) == [AlertSeen(portal="leboncoin", sent_at=START)]
    assert world.store.listings.known("leboncoin") == {}


# --- When it goes wrong ----------------------------------------------------------


def test_a_refusal_is_never_tried_again(world, inbox, mailbox):
    inbox.failure = MailboxRefusedError(REFUSED)
    assert read(mailbox) == RunReport(errors=(REFUSED,))
    state = world.store.mailbox.state()
    assert (state.status, state.problem) == (MailboxStatus.REFUSED, REFUSED)
    world.clock.computer_sleeps(DAY)
    assert not mailbox.wanted()
    assert read(mailbox) == RunReport()
    assert len(inbox.signed_in) == 1
    world.store.mailbox.connect(BOX, world.clock.now())  # the user has typed it again
    assert mailbox.wanted()


def test_a_silence_is_tried_again_at_the_next_pass(world, inbox, mailbox):
    inbox.failure = MailboxUnreachableError(SILENT)
    assert read(mailbox) == RunReport(errors=(SILENT,))
    assert world.store.mailbox.state().status is MailboxStatus.UNREACHABLE
    assert not mailbox.wanted()
    world.clock.computer_sleeps(EVERY)
    assert mailbox.wanted()
    inbox.failure = None
    inbox.receive(advert())
    assert read(mailbox) == RunReport(found=1, new=1)
    assert world.store.mailbox.state().problem is None


def test_a_line_that_drops_keeps_what_was_read(world, inbox, mailbox):
    def drops(uid):
        if uid == 2:
            raise MailboxUnreachableError(SILENT)

    inbox.on_message = drops
    for number in ("2900000001", "2900000002", "2900000003"):
        inbox.receive(advert(number))
    assert read(mailbox) == RunReport(found=1, new=1, errors=(SILENT,))
    assert inbox.closed == 1
    assert world.store.mailbox.state().read_at is None
    inbox.on_message = lambda uid: None
    assert read(mailbox) == RunReport(found=2, new=2)
    assert inbox.opened == [1, 2, 2, 3]


def alone(uid):
    """The server gives the others, and hangs up when it is asked for this one alone."""

    def gives(uids):
        if list(uids) == [uid]:
            raise MailboxUnreachableError(SILENT)
        return [one for one in uids if one != uid]

    return gives


def with_all(uid):
    """The server hangs up as soon as this one is among those asked for."""

    def gives(uids):
        if uid in uids:
            raise MailboxUnreachableError(SILENT)
        return uids

    return gives


def drops_at(uid):
    def drops(asked):
        if asked == uid:
            raise MailboxUnreachableError(SILENT)

    return drops


DAMAGED = pytest.mark.parametrize(
    ("changes", "portal", "passes"),
    [
        ({"on_message": drops_at(2)}, "leboncoin", 5),
        ({"gives": alone(2)}, NOBODY, 5),
        ({"gives": with_all(2)}, NOBODY, 6),  # one more, to know which of them it is
    ],
    ids=["its words", "its envelope", "a whole packet"],
)


@DAMAGED
def test_a_damaged_message_is_left_there_in_the_end(world, inbox, mailbox, changes, portal, passes):
    """It would keep all the next ones from Scout. It is counted: the user can look at it."""
    for name, value in changes.items():
        setattr(inbox, name, value)
    for number in ("2900000001", "2900000002", "2900000003"):
        inbox.receive(advert(number))
    reports = [read(mailbox) for _ in range(passes)]
    assert [report.errors for report in reports] == [(SILENT,)] * passes
    assert [report.found for report in reports[:2]] in ([1, 0], [0, 1])  # the one before it
    assert read(mailbox) == RunReport(found=1, new=1)
    assert listing(world, "2900000002") is None
    assert [(one.portal, one.found, one.unread) for one in alerts(world)] == [
        ("leboncoin", 1, 0),
        (portal, 0, 1),
        ("leboncoin", 1, 0),
    ]
    assert world.store.mailbox.progress() == Progress(validity=7, last_uid=3)


def test_a_message_that_kills_scout_is_left_there_in_the_end(world, inbox, mailbox):
    """One that fills the memory. Nothing can be noted afterwards: each try is noted before."""

    def kills(uid):
        if uid == 2:
            raise Killed

    inbox.on_message = kills
    for number in ("2900000001", "2900000002", "2900000003"):
        inbox.receive(advert(number))
    for _ in range(5):
        with pytest.raises(Killed):
            read(mailbox)
    assert read(mailbox) == RunReport(found=1, new=1)
    assert inbox.opened == [1, *[2] * 5, 3]
    assert [(one.found, one.unread) for one in alerts(world)] == [(1, 0), (0, 1), (1, 0)]


@DAMAGED
def test_a_server_that_recovers_has_lost_nothing(world, inbox, mailbox, changes, portal, passes):
    for name, value in changes.items():
        setattr(inbox, name, value)
    for number in ("2900000001", "2900000002", "2900000003"):
        inbox.receive(advert(number))
    for _ in range(passes - 1):
        read(mailbox)
    inbox.gives, inbox.on_message = gives_all, lambda uid: None
    read(mailbox)
    assert [(one.found, one.unread) for one in alerts(world)] == [(1, 0)] * 3
    assert world.store.mailbox.progress() == Progress(validity=7, last_uid=3)


def test_a_damaged_message_that_is_deleted_holds_nothing(world, inbox, mailbox):
    """The next one to fail starts from zero."""
    inbox.on_message = drops_at(inbox.receive(advert()))
    for _ in range(4):
        read(mailbox)
    inbox.envelopes_there.clear()
    assert read(mailbox) == RunReport()
    assert world.store.mailbox.progress().stops == 0
    assert alerts(world) == []


def test_stops_in_different_places_are_not_added_up(world, inbox, mailbox):
    for number in ("2900000001", "2900000002"):
        inbox.receive(advert(number))
    for uid in (1, 2):
        inbox.on_message = drops_at(uid)
        for _ in range(4):
            read(mailbox)
    assert [one.unread for one in alerts(world)] == [0]
    inbox.on_message = lambda uid: None
    assert read(mailbox).found == 1


def test_only_so_many_alerts_of_a_site_are_opened_in_a_day(world, inbox, mailbox):
    """Nobody has that many: whoever imitates them would bury the user under invented homes."""
    for _ in range(102):
        inbox.receive()
    other = inbox.receive(sender="alerte@pap.fr")
    assert read(mailbox) == RunReport()
    assert inbox.opened == [*range(1, 101), other]
    assert sum(one.unread for one in alerts(world)) == 2, "the user is told"
    world.clock.computer_sleeps(DAY)
    inbox.receive(advert())
    assert read(mailbox) == RunReport(found=1, new=1)


def test_only_so_many_listings_of_a_site_are_read_in_a_day(world, inbox, mailbox):
    many = [unread(None, str(2_900_000_000 + number)) for number in range(300)]
    inbox.receive(*many[:299])
    inbox.receive(many[299])
    inbox.receive(advert())
    assert read(mailbox) == RunReport()
    assert inbox.opened == [1, 2]
    assert [(one.waiting, one.unread) for one in alerts(world)] == [(0, 1), (1, 0), (299, 0)]


def test_whatever_an_alert_shows_counts_for_the_day(world, inbox, mailbox, monkeypatch):
    monkeypatch.setattr(step, "_LISTINGS_A_DAY", 5)
    monkeypatch.setattr(step, "lost_in", lambda message, portal, cards: 1)
    rental, odd = unread(NoHomeError("Une location.")), unread(ValueError("odd"), "2900000003")
    inbox.receive(advert(), rental, odd, _badged("Vendu", read=True))
    inbox.receive(advert())
    read(mailbox)
    assert inbox.opened == [1]


def test_a_search_that_is_refused_is_held_against_no_message(world, inbox, mailbox):
    def refuses():
        raise MailboxUnreachableError(SILENT)

    inbox.receive(advert())
    inbox.on_search = refuses
    for _ in range(9):
        assert read(mailbox).errors == (SILENT,)
    inbox.on_search, inbox.on_message = lambda: None, drops_at(1)
    assert read(mailbox).errors == (SILENT,)
    assert alerts(world) == []
    inbox.on_message = lambda uid: None
    assert read(mailbox).found == 1


def test_a_defect_of_scout_is_told_to_the_user(world, inbox, mailbox):
    """The loop writes it in the journal. The page of the mailbox must not say that all is well."""

    def breaks():
        raise KeyError("odd")

    inbox.on_search = breaks
    with pytest.raises(KeyError):
        read(mailbox)
    state = world.store.mailbox.state()
    assert state.status is MailboxStatus.UNREACHABLE
    assert state.problem.startswith("Un défaut de Scout l'a empêché de lire cette boîte.")
    assert inbox.closed == 1
    world.clock.computer_sleeps(EVERY)
    assert mailbox.wanted()


def test_a_pass_that_is_cut_says_goodbye_and_goes_on_later(world, inbox, mailbox):
    for number in ("2900000001", "2900000002", "2900000003"):
        inbox.receive(advert(number))

    async def cut():
        loop, running = asyncio.get_running_loop(), asyncio.create_task(mailbox.run())
        inbox.on_message = lambda uid: uid == 2 and loop.call_soon_threadsafe(running.cancel)
        with pytest.raises(asyncio.CancelledError):
            await running

    asyncio.run(cut())
    assert inbox.closed == 1
    assert world.store.mailbox.progress() == Progress(validity=7, last_uid=1, stops=1)
    inbox.on_message = lambda uid: None
    assert read(mailbox) == RunReport(found=2, new=2)


@pytest.mark.parametrize("locked", [False, True])
def test_a_password_that_is_not_in_the_keychain_is_asked_of_the_user(
    world, inbox, vault, mailbox, locked
):
    says = "Le trousseau de l'ordinateur est fermé."
    vault.clear()
    if locked:
        vault.locked = VaultError(says)
    else:
        says = "Le mot de passe de cette boîte n'est plus dans le trousseau de l'ordinateur."
    (error,) = read(mailbox).errors
    assert error.startswith(says)
    assert world.store.mailbox.state().status is MailboxStatus.REFUSED
    assert inbox.signed_in == []


def test_a_keychain_closed_for_a_while_is_asked_again(world, inbox, vault, mailbox):
    says = "Le trousseau de l'ordinateur est verrouillé. Scout réessaiera tout seul."
    vault.locked = VaultClosedError(says)
    assert read(mailbox) == RunReport(errors=(says,))
    assert world.store.mailbox.state().status is MailboxStatus.UNREACHABLE
    world.clock.computer_sleeps(EVERY)
    assert mailbox.wanted()
    vault.locked = None
    assert read(mailbox) == RunReport()
    assert world.store.mailbox.state().status is MailboxStatus.WORKING


def test_a_mailbox_changed_meanwhile_leaves_the_rest_to_the_next_pass(world, inbox, mailbox):
    inbox.receive(advert())
    inbox.receive(advert("2900000003"))
    inbox.on_message = lambda uid: world.store.mailbox.connect(OTHER_BOX, START)
    assert read(mailbox).found == 1  # it was already in hand
    assert inbox.opened == [1]
    state = world.store.mailbox.state()
    assert (state.mailbox, state.status, state.read_at) == (OTHER_BOX, MailboxStatus.NEW, None)
    assert world.store.mailbox.progress() == Progress()
    assert alerts(world) == []


def test_no_mailbox_nothing_to_do(world, inbox, mailbox):
    world.store.mailbox.disconnect()
    assert not mailbox.wanted()
    assert read(mailbox) == RunReport()
    assert inbox.signed_in == []


def test_it_is_read_at_the_pace_of_the_settings(world, inbox, mailbox):
    assert mailbox.wanted()
    read(mailbox)
    assert not mailbox.wanted()
    world.clock.computer_sleeps(EVERY - timedelta(seconds=1))
    assert not mailbox.wanted()
    world.clock.computer_sleeps(timedelta(seconds=1))
    assert mailbox.wanted()
    world.clock.computer_sleeps(-DAY)  # its clock was set back
    assert mailbox.wanted()


# --- When the user connects it ---------------------------------------------------


def test_what_the_user_is_told_at_once(world, inbox, mailbox):
    inbox.receive(advert())
    inbox.receive(advert(), sender="alerte@seloger.com")
    inbox.receive(advert(), sender="alerte@seloger.com")
    inbox.receive(sender="ami@exemple.fr")
    assert test(mailbox) == (
        "La boîte répond. Messages reçus depuis 30 jours : SeLoger (2) et Leboncoin (1)."
        " Scout les lira à son prochain passage."
    )
    assert (inbox.opened, inbox.closed) == ([], 1)
    assert world.store.mailbox.state().status is MailboxStatus.NEW
    assert mailbox.wanted()


def test_a_password_set_right_during_a_pass_is_heard(world, inbox, mailbox):
    """The pass was at the door with the former one: its refusal comes after the new one."""
    world.store.mailbox.failed(BOX, MailboxStatus.REFUSED, REFUSED, START)
    assert not mailbox.wanted()
    assert test(mailbox).startswith("La boîte répond")
    state = world.store.mailbox.state()
    assert (state.status, state.problem) == (MailboxStatus.NEW, None)
    assert mailbox.wanted()


def test_a_trial_does_not_put_off_the_next_pass_nor_bring_it_forward(world, inbox, mailbox):
    read(mailbox)
    before = world.store.mailbox.state()
    test(mailbox)
    assert world.store.mailbox.state() == before


def test_a_trial_says_what_it_could_see(inbox, mailbox):
    for _ in range(TOGETHER + 1):
        inbox.receive(advert())
    inbox.gives = with_all(TOGETHER + 1)
    assert "Leboncoin (100)" in test(mailbox)
    inbox.gives = with_all(1)
    assert test(mailbox) == SILENT


NO_ALERT = (
    "La boîte répond, mais aucun des grands sites n'y a encore écrit. Créez une alerte sur chacun"
    " d'eux, vers cette adresse. Si c'est déjà fait, regardez aussi dans ses messages indésirables,"
    " que Scout ne lit pas."
)


def test_a_mailbox_without_alert_says_what_to_do(mailbox):
    assert test(mailbox) == NO_ALERT


@pytest.mark.parametrize(
    ("senders", "said"),
    [
        (["ami@exemple.fr"], "un autre message en 30 jours (exemple.fr)"),
        (["a@un.fr", "b@deux.fr", "c@deux.fr"], "3 autres messages en 30 jours (deux.fr, un.fr)"),
        ([f"a@{host}.fr" for host in "bbcde"], "5 autres messages en 30 jours (b.fr, c.fr, d.fr…)"),
        ([""], "un autre message en 30 jours"),
        (["a@" + "long" * 10 + ".fr", "a@un.fr"], "2 autres messages en 30 jours (un.fr)"),
    ],
)
def test_without_alert_it_says_who_writes_there(inbox, mailbox, senders, said):
    """An alert that was forwarded comes from the address of the user, not from the site."""
    for sender in senders:
        inbox.receive(sender=sender)
    assert test(mailbox) == f"{NO_ALERT} Elle a reçu {said}. Scout ne les ouvre pas."
    assert inbox.opened == []


@pytest.mark.parametrize(
    ("alerts", "others", "says"),
    [(0, 20, False), (0, 21, True), (1, 21, True), (30, 30, False), (30, 31, True)],
)
def test_a_mailbox_that_serves_for_other_things_is_told_apart(inbox, mailbox, alerts, others, says):
    for _ in range(alerts):
        inbox.receive(advert())
    for _ in range(others):
        inbox.receive(sender="ami@exemple.fr")
    answer = test(mailbox)
    assert answer.startswith("La boîte répond")
    assert answer.endswith(
        " Une adresse réservée aux alertes protégerait mieux votre courrier."
    ) == (says)
    assert (f"surtout d'autres messages : {others} en 30 jours." in answer) == (says and alerts > 0)
    assert "exemple.fr" not in answer or not alerts
    assert inbox.opened == []


def test_a_trial_that_fails_says_why(world, inbox, mailbox):
    inbox.failure = MailboxRefusedError(REFUSED)
    assert test(mailbox) == REFUSED
    assert world.store.mailbox.state().status is MailboxStatus.REFUSED
    world.store.mailbox.disconnect()
    assert test(mailbox) == "Aucune boîte n'est branchée."


def test_a_trial_waits_for_the_pass(world, inbox, mailbox):
    """Twice the same wrong password at once would bring the mailbox closer to being locked."""
    inbox.failure = MailboxRefusedError(REFUSED)

    async def both():
        return await asyncio.gather(mailbox.test(ASKED), mailbox.run())

    assert asyncio.run(both()) == [REFUSED, RunReport()]
    assert len(inbox.signed_in) == 1


# --- A listing that Scout already has ---------------------------------------------


def card(world, *, sent_at=None, **said):
    """The same listing, in an alert received then."""
    leaflet, found = advert(**said)
    return keep_card(world.kit, BY_KEY["leboncoin"], leaflet, found, sent_at or world.clock.now())


def test_a_new_alert_tells_of_a_lower_price(world):
    assert card(world).is_new
    world.clock.computer_sleeps(3 * DAY)
    assert card(world, price=280_000) == (False, False)
    found = listing(world)
    assert [point.price for point in found.prices] == [300_000, 280_000]
    assert found.last_seen_at == START + 3 * DAY


def test_an_alert_does_not_change_the_photos_of_a_listing(world):
    """Whoever imitates an alert would learn when, and from where, they are looked at."""
    card(world, photo=None)
    world.clock.computer_sleeps(DAY)
    card(world, price=290_000)
    assert listing(world).photos == (FACADE,)
    world.clock.computer_sleeps(DAY)
    card(world, price=280_000, photo="https://ailleurs.example/seen-by.jpg")
    found = listing(world)
    assert (found.photos, found.known.price) == ((FACADE,), 280_000)


@pytest.mark.parametrize(
    "said",
    [
        {"kind": Kind.LAND},
        {"city": "Rennes", "postcode": "35000"},
        {"living_area": 12, "rooms": 1},
        {"living_area": None, "rooms": None},
        {"sale_forms": frozenset({SaleForm.TENANTED})},
        {"land_area": 5_000, "pool": True},
    ],
)
def test_nothing_of_a_known_listing_changes_but_its_price(world, said):
    """Nobody can prove who has written an alert: it must not turn a home into another one."""
    in_words(world)
    before = listing(world)
    world.clock.computer_sleeps(DAY)
    in_words(
        world, "Appartement à démolir, vendu sans garantie et sans visite.", price=290_000, **said
    )
    found = listing(world)
    assert found.known.price == 290_000
    assert (found.title, found.description) == (before.title, before.description)
    assert _but_the_price(found) == _but_the_price(before)


def _but_the_price(listing) -> set[Fact]:
    return {fact for fact in listing.facts if fact.name != "price"}


def test_an_older_alert_teaches_nothing(world):
    card(world)
    assert card(world, price=320_000, sent_at=START - HOUR) == (False, False)
    found = listing(world)
    assert (found.known.price, found.last_seen_at) == (300_000, START)


def test_a_pass_cut_before_the_new_price_is_saved_learns_it_at_the_next(world, monkeypatch):
    """The listing was already said to be still on sale, as of this very alert."""

    def full(*_, **__):
        raise StoreError("Le disque est plein.")

    card(world)
    world.clock.computer_sleeps(DAY)
    with monkeypatch.context() as cut:
        cut.setattr(type(world.store.listings), "save", full)
        with pytest.raises(StoreError):
            card(world, price=280_000)
    card(world, price=280_000)
    assert listing(world).known.price == 280_000


def test_a_listing_shown_twice_in_an_alert_keeps_what_its_first_card_said(world):
    """The second one is a thumbnail, at times."""
    card(world)
    leaflet, found = advert(living_area=None, rooms=None)
    keep_card(world.kit, BY_KEY["leboncoin"], leaflet, replace(found, title="Maison"), START)
    assert listing(world).title == "Maison 5 pièces 112 m²"


IN_WORDS = "Au calme, maison individuelle avec un jardin clos de 450 m² et un garage."


def in_words(world, words: str = IN_WORDS, **said) -> None:
    """The same listing, in an alert that also shows the first words of its description."""
    leaflet, found = advert(**said)
    leaflet = replace(leaflet, text=f"{leaflet.text}\n{words}\nJe la visite")
    keep_card(world.kit, BY_KEY["leboncoin"], leaflet, found, world.clock.now())


def test_the_sentences_of_an_alert_are_the_description_of_its_listing(world):
    in_words(world)
    found = listing(world)
    assert found.description == IN_WORDS
    walls = Fact("detached", True, Origin.WORDS, "maison individuelle")
    assert walls in found.facts, "what a fixed expression says needs no Claude"
    assert (found.opened_at, found.page_read) == (None, False)


def test_an_alert_with_nothing_but_figures_erases_no_sentence(world):
    in_words(world)
    world.clock.computer_sleeps(DAY)
    card(world, price=280_000)
    assert (listing(world).description, listing(world).known.price) == (IN_WORDS, 280_000)


def test_a_new_price_may_be_that_of_a_home_that_scout_has(world, site):
    """Too dear to be the home of this agency, until its price drops."""
    site.sell("A1", year_built=1987)
    world.collect()
    world.clock.computer_sleeps(HOUR)
    card(world, year_built=1987, price=360_000)
    assert listing(world).property_id != world.listing("A1").property_id
    world.clock.computer_sleeps(HOUR)
    card(world, price=300_000)
    assert listing(world).property_id == world.listing("A1").property_id


def test_an_alert_that_the_mailbox_dates_from_tomorrow_is_of_today(world):
    card(world, sent_at=START + DAY)
    assert listing(world).last_seen_at == START


def test_an_alert_knows_less_than_the_page_that_the_user_has_sent(world):
    page = ListingDraft(
        source="leboncoin",
        external_id="2900000001",
        channel=Channel.EXTENSION,
        title="Maison de charme",
        description="Une maison avec un grand jardin.",
        facts=(
            Fact("price", 300_000, Origin.FIELD),
            Fact("living_area", 115, Origin.FIELD),
            Fact("city", "Nantes", Origin.FIELD),
        ),
    )
    world.store.listings.save(page, START, whole_page=True)
    world.clock.computer_sleeps(DAY)
    assert card(world, price=280_000) == (False, False)
    found = listing(world)
    assert (found.channel, found.title) == (Channel.EXTENSION, "Maison de charme")
    assert (found.known.price, found.known.living_area) == (280_000, 115)
    assert found.last_seen_at == START + DAY


def test_a_listing_said_sold_comes_back_after_a_week(world):
    """Its sale fell through. An alert may be late, and tell of a home sold since."""
    card(world)
    world.store.listings.close(listing(world).id, START)
    world.clock.computer_sleeps(6 * DAY)
    card(world)
    assert world.online("leboncoin") == set()
    world.clock.computer_sleeps(2 * DAY)
    card(world)
    assert world.online("leboncoin") == {"2900000001"}


def test_a_home_that_scout_already_had_is_not_shown_twice(world, site):
    site.sell("A1", year_built=1987)
    world.collect()
    world.clock.computer_sleeps(HOUR)
    assert card(world, year_built=1987) == (True, True)
    assert listing(world).property_id == world.listing("A1").property_id


# --- What Claude reads -----------------------------------------------------------


def answered(world, **said):
    """The card that waits, once Claude has read that in it."""
    known = {"kind": Kind.HOUSE, "city": "Nantes", "price": 300_000} | said
    read_there = tuple(Fact(k, v, Origin.TEXT, str(v)) for k, v in known.items() if v is not None)
    (waiting,) = world.store.mailbox.waiting(9)
    answer = PageRead(title="Maison 5 pièces", description="", facts=read_there)
    return keep_answer(world.kit, waiting, answer)


@pytest.fixture
def waits(world, inbox, mailbox) -> None:
    inbox.receive(unread(None))
    read(mailbox)


@pytest.mark.usefixtures("waits")
def test_what_claude_read_becomes_a_listing(world):
    assert answered(world) == (True, False)
    found = listing(world, "2900000002")
    assert (found.title, found.known.price) == ("Maison 5 pièces", 300_000)
    assert {fact.origin for fact in found.facts} == {Origin.ADDRESS}
    assert (found.photos, found.first_seen_at) == ((FACADE,), START)
    assert alerts(world) == [AlertSeen(portal="leboncoin", sent_at=START, found=1)]


@pytest.mark.usefixtures("waits")
@pytest.mark.parametrize(
    ("said", "count"),
    [
        ({"price": None}, 1),
        ({"city": None}, 1),
        ({"transaction": Transaction.RENT}, 0),
        ({"kind": Kind.OTHER}, 0),
    ],
)
def test_what_claude_could_not_find_is_counted_unless_nothing_is_missing(world, said, count):
    assert answered(world, **said) is None
    assert world.store.mailbox.waiting(9) == []
    assert alerts(world) == [AlertSeen(portal="leboncoin", sent_at=START, unread=count)]
    assert world.store.listings.known("leboncoin") == {}


@pytest.mark.usefixtures("waits")
def test_a_home_whose_alert_leaves_out_the_price_is_to_be_checked(world):
    """Better shown without a price than counted as an alert that Scout can't read."""
    world.search(id=1)
    assert answered(world, price=None, living_area=112) == (True, False)
    assert listing(world, "2900000002").known.price is None
    assert world.outcomes("2900000002", "leboncoin") == {1: Outcome.TO_CHECK}
    assert alerts(world) == [AlertSeen(portal="leboncoin", sent_at=START, found=1)]


@pytest.mark.usefixtures("waits")
def test_an_advertisement_is_not_a_listing_that_scout_fails_to_read(world):
    (waiting,) = world.store.mailbox.waiting(9)
    assert keep_answer(world.kit, waiting, None) is None
    assert world.store.mailbox.waiting(9) == []
    assert alerts(world) == [AlertSeen(portal="leboncoin", sent_at=START)]


@pytest.mark.usefixtures("waits")
def test_an_alert_of_a_site_that_scout_knows_no_more(world, monkeypatch):
    monkeypatch.setattr(step, "BY_KEY", {})
    assert answered(world) is None
    assert [one.unread for one in alerts(world)] == [1]
