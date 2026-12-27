"""An alert of each big site, from the server of the mailbox to the listings that it tells of.

Every step has its own tests. Here nothing takes the place of any of them, the server apart.
"""

import asyncio
import json
from datetime import timedelta
from pathlib import Path

import pytest

from scout.core.listing import Channel
from scout.core.portals import ALERTING
from scout.search.mail import imap
from scout.search.steps.mailbox import MailboxPass
from tests.fakes import START, FakeVault
from tests.search.mail.server import Mail
from tests.search.steps.world import HOUR, Site, World

ALERTS = Path(__file__).parents[2] / "fixtures" / "alertes"
EXPECTED = {
    one["file"]: one for one in json.loads((ALERTS / "expected.json").read_text(encoding="utf-8"))
}
SENT = {
    "boxes.html": "no.reply@leboncoin.fr",
    "rows.html": "alertes@alertes.seloger.com",
    "sections.html": "alerte@pap.fr",
    "pairs.html": "nepasrepondre@bienici.com",
}


def test_the_four_sites_that_scout_was_made_for_are_all_there():
    assert {EXPECTED[name]["portal"] for name in SENT} == {portal.key for portal in ALERTING}


@pytest.mark.parametrize(("name", "sender"), SENT.items())
def test_an_alert_becomes_listings_at_the_next_pass(server, tmp_path, name, sender):
    world = World.open(tmp_path / "scout.db", Site())
    about = f'From: "Vos annonces" <{sender}>\nSubject: Du nouveau\nMIME-Version: 1.0\n'
    about += "Content-Type: text/html; charset=utf-8\nContent-Transfer-Encoding: 8bit\n\n"
    whole = about + (ALERTS / name).read_text(encoding="utf-8")
    server.mails[1] = Mail(raw=whole.encode().replace(b"\n", b"\r\n"), received_at=START)
    world.store.mailbox.connect(server.mailbox(), START - HOUR)
    vault = FakeVault({server.address: server.password})
    work = MailboxPass(world.kit, vault, imap.open_folder, every=timedelta(minutes=10))
    report = asyncio.run(work.run())

    cards = EXPECTED[name]["cards"]
    assert (report.found, report.new, report.errors) == (len(cards), len(cards), ())
    known = world.store.listings.known(EXPECTED[name]["portal"]).values()
    found = [world.store.listings.get(one.id) for one in known]
    assert sorted(one.known.price for one in found) == sorted(c["facts"]["price"] for c in cards)
    assert {one.channel for one in found} == {Channel.MAIL}
    assert world.asked == []  # by any site
