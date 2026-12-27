from datetime import timedelta

import pytest

from scout.core.mailbox import (
    AlertSeen,
    Card,
    CardToRead,
    Mailbox,
    MailboxState,
    MailboxStatus,
)
from scout.core.privacy import REMOVED
from scout.store import Store
from scout.store.mailbox import TRIES, Mailboxes, Progress
from tests.fakes import START

LATER = START + timedelta(hours=1)
ALERTS = Mailbox(address="mes.alertes@exemple.fr", server="imap.exemple.fr")
OTHER = Mailbox(address="autre@exemple.fr", server="imap.exemple.fr")


@pytest.fixture
def mailbox(tmp_path) -> Mailboxes:
    return Store.open(tmp_path / "scout.db").mailbox


HOUSE = Card(
    text="Maison, 5 pièces\n279 500 €",
    url="https://www.pap.fr/annonces/maison-r123456789",
    photos=("https://photos.exemple.fr/1.jpg",),
)


def seen(portal="pap", sent_at=START, **more) -> AlertSeen:
    return AlertSeen(portal=portal, sent_at=sent_at, **more)


def test_there_is_none_at_first(mailbox):
    assert mailbox.state() is None
    assert mailbox.progress() == Progress()
    mailbox.answered(ALERTS, START)
    mailbox.failed(ALERTS, MailboxStatus.REFUSED, "Non.", START)
    mailbox.advance(ALERTS, Progress(validity=1, last_uid=5))
    assert mailbox.state() is None


def test_how_it_is_doing(mailbox):
    mailbox.connect(ALERTS, START)
    assert mailbox.state() == MailboxState(mailbox=ALERTS, connected_at=START)

    mailbox.answered(ALERTS, LATER)
    works = MailboxState(
        mailbox=ALERTS,
        connected_at=START,
        status=MailboxStatus.WORKING,
        tried_at=LATER,
        read_at=LATER,
    )
    assert mailbox.state() == works

    after = LATER + timedelta(hours=1)
    mailbox.failed(ALERTS, MailboxStatus.UNREACHABLE, "Cette boîte ne répond pas.", after)
    down = mailbox.state()
    assert (down.status, down.problem) == (
        MailboxStatus.UNREACHABLE,
        "Cette boîte ne répond pas.",
    )
    assert (down.tried_at, down.read_at) == (after, LATER)
    mailbox.answered(ALERTS, after)
    assert mailbox.state().problem is None


def test_a_password_set_right_reads_nothing_twice(mailbox):
    mailbox.connect(ALERTS, START)
    mailbox.advance(ALERTS, Progress(validity=7, last_uid=41))
    mailbox.failed(ALERTS, MailboxStatus.REFUSED, "Mot de passe refusé.", START)
    moved = Mailbox(address=ALERTS.address, server="imap.ailleurs.example")
    mailbox.connect(moved, LATER)
    assert mailbox.state() == MailboxState(mailbox=moved, connected_at=START)
    assert mailbox.progress() == Progress(validity=7, last_uid=41)


@pytest.mark.parametrize("change", [{"address": "autre@exemple.fr"}, {"folder": "Alertes"}])
def test_another_mailbox_is_read_from_its_start(mailbox, change):
    mailbox.connect(ALERTS, START)
    mailbox.advance(ALERTS, Progress(validity=7, last_uid=41))
    other = Mailbox(**{"address": ALERTS.address, "server": ALERTS.server} | change)
    mailbox.connect(other, LATER)
    assert mailbox.state() == MailboxState(mailbox=other, connected_at=LATER)
    assert mailbox.progress() == Progress()


def test_no_message_is_looked_at_twice(mailbox):
    mailbox.connect(ALERTS, START)
    mailbox.advance(ALERTS, Progress(validity=7, last_uid=41))
    mailbox.advance(ALERTS, Progress(validity=7, last_uid=12))  # two passes at once: the slower one
    assert mailbox.progress() == Progress(validity=7, last_uid=41)
    mailbox.advance(ALERTS, Progress(validity=8, last_uid=3))  # the numbers have started again
    assert mailbox.progress() == Progress(validity=8, last_uid=3)


def test_how_many_passes_in_a_row_have_asked_for_the_same_message(mailbox):
    here = Progress(validity=7, last_uid=41)
    mailbox.connect(ALERTS, START)
    assert mailbox.begins(OTHER) == 0
    assert mailbox.progress() == Progress()
    mailbox.advance(ALERTS, here)
    for count in (1, 2):
        mailbox.advance(ALERTS, here)  # each of them says where it was
        assert mailbox.begins(ALERTS) == count
    assert mailbox.progress() == Progress(validity=7, last_uid=41, stops=2)
    assert mailbox.state() == MailboxState(mailbox=ALERTS, connected_at=START)


def test_a_try_may_be_given_back(mailbox):
    mailbox.connect(ALERTS, START)
    mailbox.begins(ALERTS)
    mailbox.begins(ALERTS)
    mailbox.forgive(OTHER)
    assert mailbox.progress().stops == 2
    for left in (1, 0, 0):
        mailbox.forgive(ALERTS)
        assert mailbox.progress().stops == left


@pytest.mark.parametrize(
    "what",
    [
        lambda mailbox: mailbox.advance(ALERTS, Progress(validity=7, last_uid=42)),
        lambda mailbox: mailbox.advance(ALERTS, Progress(validity=8, last_uid=41)),
        lambda mailbox: mailbox.answered(ALERTS, LATER),
        lambda mailbox: mailbox.connect(ALERTS, LATER),
    ],
    ids=["further", "new numbers", "all was read", "connected again"],
)
def test_the_count_starts_again(mailbox, what):
    mailbox.connect(ALERTS, START)
    mailbox.advance(ALERTS, Progress(validity=7, last_uid=41))
    mailbox.begins(ALERTS)
    mailbox.failed(ALERTS, MailboxStatus.UNREACHABLE, "Elle ne répond pas.", LATER)
    assert mailbox.progress().stops == 1
    what(mailbox)
    assert mailbox.progress().stops == 0


def test_once_its_numbers_have_started_again_no_alert_is_counted_twice(mailbox):
    mailbox.connect(ALERTS, START)
    mailbox.saw(ALERTS, 7, 1, portal="pap", sent_at=START, found=1, cards=[HOUSE])
    mailbox.advance(ALERTS, Progress(validity=7, last_uid=1))
    mailbox.saw(ALERTS, 8, 1, portal="pap", sent_at=START, found=1, cards=[HOUSE])
    mailbox.advance(ALERTS, Progress(validity=8, last_uid=1))
    assert mailbox.alerts(START) == [seen(found=1, waiting=1)]
    assert len(mailbox.waiting(9)) == 1
    mailbox.advance(OTHER, Progress(validity=9, last_uid=1))  # one that is no longer read
    assert len(mailbox.alerts(START)) == 1


def test_a_mailbox_that_opens_is_read_at_once(mailbox):
    mailbox.connect(ALERTS, START)
    mailbox.failed(ALERTS, MailboxStatus.REFUSED, "Mot de passe refusé.", LATER)
    mailbox.let_in(OTHER)
    assert mailbox.state().status is MailboxStatus.REFUSED
    mailbox.let_in(ALERTS)
    assert mailbox.state() == MailboxState(mailbox=ALERTS, connected_at=START)
    mailbox.answered(ALERTS, LATER)
    mailbox.let_in(ALERTS)  # nothing was wrong: the next pass comes at its own time
    assert (mailbox.state().status, mailbox.state().tried_at) == (MailboxStatus.WORKING, LATER)


def test_what_no_rule_reads_waits_for_claude(mailbox):
    mailbox.connect(ALERTS, START)
    flat = Card(text="Appartement T3")
    mailbox.saw(ALERTS, 7, 1, portal="pap", sent_at=START, found=4)
    mailbox.saw(ALERTS, 7, 3, portal="bienici", sent_at=LATER, cards=[HOUSE])
    mailbox.saw(ALERTS, 7, 2, portal="seloger", sent_at=START, found=1, cards=[HOUSE, flat])
    first, second, last = mailbox.waiting(9)
    assert first == CardToRead(id=first.id, portal="seloger", sent_at=START, card=HOUSE)
    assert (second.card, last.portal, mailbox.waiting(1)) == (flat, "bienici", [first])
    assert mailbox.alerts(START) == [
        seen("bienici", LATER, waiting=1),
        seen("seloger", found=1, waiting=2),
        seen(found=4),
    ]
    assert mailbox.alerts(LATER) == mailbox.alerts(START)[:1]

    mailbox.in_vain(first.id)
    assert [one.id for one in mailbox.waiting(9)] == [second.id, last.id, first.id]
    mailbox.card_read(second.id, found=True)
    mailbox.card_read(last.id, found=False)
    for _ in range(TRIES - 1):
        mailbox.in_vain(first.id)
    assert mailbox.waiting(9) == []
    assert mailbox.alerts(START) == [
        seen("bienici", LATER, unread=1),
        seen("seloger", found=2, unread=1),
        seen(found=4),
    ]


def test_a_listing_is_counted_once(mailbox):
    mailbox.connect(ALERTS, START)
    mailbox.saw(ALERTS, 7, 1, portal="pap", sent_at=START, cards=[HOUSE])
    (card,) = mailbox.waiting(9)
    for found in (True, True, False):  # a pass that was cut may answer again
        mailbox.card_read(card.id, found=found)
    mailbox.in_vain(card.id)
    assert mailbox.alerts(START) == [seen(found=1)]


def test_a_rental_is_no_failure(mailbox):
    mailbox.connect(ALERTS, START)
    mailbox.saw(ALERTS, 7, 1, portal="pap", sent_at=START, cards=[HOUSE])
    mailbox.no_home(mailbox.waiting(1)[0].id)
    assert (mailbox.alerts(START), mailbox.waiting(9)) == ([seen()], [])


def test_an_alert_met_again_takes_its_own_place(mailbox):
    mailbox.connect(ALERTS, START)
    mailbox.saw(ALERTS, 7, 1, portal="pap", sent_at=START, found=3, cards=[HOUSE, HOUSE])
    mailbox.saw(ALERTS, 7, 1, portal="pap", sent_at=START, found=4, cards=[HOUSE])
    assert mailbox.alerts(START) == [seen(found=4, waiting=1)]
    assert len(mailbox.waiting(9)) == 1


def test_nothing_of_a_listing_is_kept_once_it_is_read(mailbox, tmp_path):
    """Not even in what the file no longer uses."""
    mailbox.connect(ALERTS, START)
    text = "Maison à Rezeville. Appelez le 06 12 34 56 78"
    mailbox.saw(ALERTS, 7, 1, portal="pap", sent_at=START, cards=[Card(text=text)] * 2)
    one, other = mailbox.waiting(9)
    assert one.card.text == f"Maison à Rezeville. Appelez le {REMOVED}"
    mailbox.card_read(one.id, found=True)
    for _ in range(TRIES):
        mailbox.in_vain(other.id)
    assert mailbox.waiting(9) == []
    files = b"".join(file.read_bytes() for file in tmp_path.iterdir())
    assert b"alert_cards" in files
    assert b"Rezeville" not in files


def test_a_number_is_never_given_twice(mailbox):
    """Claude may answer about a listing that was taken away meanwhile."""
    mailbox.connect(ALERTS, START)
    mailbox.saw(ALERTS, 7, 1, portal="pap", sent_at=START, cards=[HOUSE])
    (first,) = mailbox.waiting(9)
    mailbox.card_read(first.id, found=True)
    mailbox.saw(ALERTS, 7, 2, portal="pap", sent_at=START, cards=[HOUSE])
    (second,) = mailbox.waiting(9)
    assert second.id > first.id


def test_what_was_opened_of_a_site_in_a_day(mailbox):
    """An alert that was left closed cost nothing: it counts for nothing."""
    mailbox.connect(ALERTS, START)
    day, a_second = timedelta(days=1), timedelta(seconds=1)
    received = [
        ("pap", START - day, 8),  # the first instant is that of the day before
        ("pap", START - day + a_second, 1),
        ("pap", START, 3),
        ("pap", START, 0),
        ("pap", START, None),
        ("pap", LATER, 5),
        ("seloger", START, 9),
    ]
    for uid, (portal, sent_at, shown) in enumerate(received, 1):
        mailbox.saw(ALERTS, 7, uid, portal=portal, sent_at=sent_at, shown=shown)
    assert mailbox.opened("pap", START - day, START) == (3, 4)
    assert mailbox.opened("bienici", START - day, START) == (0, 0)


def test_what_is_old_is_forgotten(mailbox):
    mailbox.connect(ALERTS, START)
    mailbox.saw(ALERTS, 7, 1, portal="pap", sent_at=START, cards=[HOUSE])
    mailbox.saw(ALERTS, 7, 2, portal="pap", sent_at=LATER)
    assert mailbox.forget_before(LATER) == 1
    assert mailbox.alerts(START) == [seen(sent_at=LATER)]
    assert mailbox.waiting(9) == []


def test_a_mailbox_taken_away_leaves_nothing(mailbox):
    mailbox.connect(ALERTS, START)
    mailbox.saw(ALERTS, 7, 1, portal="pap", sent_at=START, cards=[HOUSE])
    mailbox.disconnect()
    assert mailbox.state() is None
    assert (mailbox.alerts(START), mailbox.waiting(9)) == ([], [])
