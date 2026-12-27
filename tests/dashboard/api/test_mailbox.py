"""The mailbox of the alerts: its password goes to the keychain, and is never seen again."""

import logging
from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from scout.core.errors import VaultError
from scout.core.mailbox import NOBODY, Card, Mailbox, MailboxStatus
from scout.core.state import ControlKind, LoopSnapshot, LoopStatus, TaskName
from scout.dashboard.api import install
from tests.fakes import START

DAY = timedelta(days=1)
ADDRESS = "mes-alertes@gmail.com"
BOX = Mailbox(address=ADDRESS, server="imap.gmail.com")


def connect(client, address=ADDRESS, password="secret", **more):
    return client.put("/api/mailbox", json={"address": address, "password": password} | more)


def test_there_is_none_at_first(client):
    answer = client.get("/api/mailbox")
    assert (answer.status_code, answer.json()) == (200, None)


def test_a_mailbox_is_connected_and_its_password_kept_in_the_keychain(client, store, outside):
    saved = connect(client).json()
    assert outside.vault == {ADDRESS: "secret"}
    assert store.mailbox.state().mailbox == BOX
    shown = client.get("/api/mailbox")
    assert shown.json() == saved["mailbox"]
    assert (saved["mailbox"]["address"], saved["mailbox"]["status"]) == (ADDRESS, "new")
    assert "secret" not in shown.text


def test_the_loop_is_asked_to_try_it_at_once(client, store, outside):
    assert connect(client).json()["control_id"] is None, "nobody is there to answer"
    outside.loop_runs = True
    asked = connect(client).json()["control_id"]
    assert store.controls.get(asked).kind is ControlKind.TEST_MAILBOX


def test_a_mailbox_is_being_read_as_long_as_the_loop_says_so(client, store, outside):
    connect(client)

    def says(*tasks, runs=True):
        now = {"status": LoopStatus.RUNNING, "started_at": START, "heartbeat_at": START}
        store.loop.save(LoopSnapshot(**now, working_on=tasks))
        outside.loop_runs = runs
        return client.get("/api/mailbox").json()["reading"]

    assert says(TaskName.SITES, TaskName.MAILBOX) is True
    assert says(TaskName.SITES) is False
    assert says(TaskName.MAILBOX, runs=False) is False, "it stopped without a goodbye"


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("abcd efgh ijkl mnop", "abcdefghijklmnop"),
        ("ABCD\u00a0efgh ijkl\u00a0mnop", "ABCDefghijklmnop"),
        ("\u00a0abcd efgh ijkl mnop ", "abcdefghijklmnop"),
        (" abcdefghijklmnop ", "abcdefghijklmnop"),
        ("mon chat dort bien", "mon chat dort bien"),
        ("deux mots", "deux mots"),
    ],
)
def test_the_spaces_that_google_shows_are_not_in_the_password(client, outside, typed, kept):
    connect(client, password=typed)
    assert outside.vault[ADDRESS] == kept


def test_another_server_may_be_named(client, store):
    connect(client, "moi@agence.example", server="imap.agence.example")
    assert store.mailbox.state().mailbox.server == "imap.agence.example"


@pytest.mark.parametrize(
    ("address", "server", "field", "words"),
    [
        ("mes.alertes", "", "address", "n'est pas complète"),
        ("moi@outlook.fr", "", "address", "Outlook et Hotmail"),
        ("moi@proton.me", "", "address", "Proton"),
        ("moi@agence.example", "", "server", "ne connaît pas le serveur"),
        ("moi@agence.example", "agence", "server", "n'a pas la bonne forme"),
    ],
)
def test_a_mailbox_that_can_not_be_read_is_refused_with_a_reason(
    client, store, outside, address, server, field, words
):
    answer = connect(client, address, server=server)
    assert answer.status_code == 400
    message = answer.json()["message"]
    assert words in message
    assert answer.json()["problems"] == [{"key": field, "text": message}]
    assert outside.vault == {}
    assert store.mailbox.state() is None


def test_a_keychain_that_stays_shut_connects_nothing(client, store, outside):
    outside.vault.locked = VaultError("Le trousseau de l'ordinateur est fermé.")
    answer = connect(client)
    closed = "Le trousseau de l'ordinateur est fermé."
    assert (answer.status_code, answer.json()) == (400, {"message": closed, "problems": []})
    assert store.mailbox.state() is None


def test_a_new_password_wakes_up_a_mailbox_that_refused_the_last_one(client, store, outside):
    connect(client, password="faux")
    store.mailbox.failed(BOX, MailboxStatus.REFUSED, "Mot de passe refusé.", START)
    assert client.get("/api/mailbox").json()["problem"] == "Mot de passe refusé."
    again = connect(client, password="juste").json()["mailbox"]
    assert (again["status"], again["problem"]) == ("new", None)
    assert outside.vault == {ADDRESS: "juste"}


def test_the_password_of_the_mailbox_before_is_forgotten(client, outside):
    assert connect(client).json()["warning"] is None
    assert connect(client, "autre@gmail.com", "autre").json()["warning"] is None
    assert outside.vault == {"autre@gmail.com": "autre"}


def test_a_keychain_that_keeps_the_password_before_stops_nothing(
    client, store, outside, monkeypatch
):
    """The new mailbox is connected, and the user hears at once whether its password is right."""

    def refuses(_vault, _name):
        raise VaultError("Le trousseau de l'ordinateur est verrouillé.")

    outside.loop_runs = True
    connect(client)
    monkeypatch.setattr(type(outside.vault), "forget", refuses)
    answer = connect(client, "autre@gmail.com", "autre")
    assert answer.status_code == 200
    saved = answer.json()
    assert store.controls.get(saved["control_id"]).kind is ControlKind.TEST_MAILBOX
    assert store.mailbox.state().mailbox.address == "autre@gmail.com"
    assert "ne lit plus l'ancienne boîte" in saved["warning"]
    assert saved["warning"].endswith("Le trousseau de l'ordinateur est verrouillé.")


def test_nothing_is_left_of_a_mailbox_that_is_disconnected(client, store, outside):
    connect(client)
    for _ in range(2):  # the second time, there is nothing to do
        assert client.delete("/api/mailbox").status_code == 204
    assert (store.mailbox.state(), outside.vault) == (None, {})
    assert client.get("/api/mailbox").json() is None


def test_a_password_that_can_not_be_forgotten_is_said(client, store, outside):
    connect(client)
    outside.vault.locked = VaultError("Le trousseau de l'ordinateur est fermé.")
    answer = client.delete("/api/mailbox")
    assert answer.status_code == 400
    assert "Scout ne lit plus cette boîte" in answer.json()["message"]
    assert "Le trousseau de l'ordinateur est fermé." in answer.json()["message"]
    assert store.mailbox.state() is None


def test_neither_the_address_nor_the_password_is_ever_logged(client, outside, caplog):
    caplog.set_level(logging.DEBUG)
    connect(client)
    connect(client, "mes.alertes@inconnu.example")
    connect(client, password={"mot": "secret"})
    connect(client, password="secret" * 40)
    outside.vault.locked = VaultError("Le trousseau de l'ordinateur est fermé.")
    connect(client)
    client.delete("/api/mailbox")
    assert "MailboxError" in caplog.text, "what went wrong is logged"
    assert "secret" not in caplog.text
    assert "mes.alertes" not in caplog.text


def test_what_each_site_has_written_is_counted(client, store, clock):
    connect(client)
    saw = [
        ("leboncoin", 0, {"found": 3, "unread": 1}),
        ("leboncoin", 2, {"found": 2, "cards": [Card(text="Maison"), Card(text="Terrain")]}),
        ("pap", 1, {}),  # maybe « confirmez votre alerte »
        ("figaro", 40, {"found": 9}),  # too old to be told
        ("paruvendu", 3, {"found": 1}),
    ]
    for uid, (portal, days, came) in enumerate(saw, start=1):
        store.mailbox.saw(BOX, 7, uid, portal=portal, sent_at=START - days * DAY, **came)
    alerts = client.get("/api/mailbox").json()["alerts"]
    parts = ("key", "received", "found", "unread", "waiting", "empty")
    assert [tuple(one[part] for part in parts) for one in alerts] == [
        ("leboncoin", 2, 5, 1, 2, 0),
        ("seloger", 0, 0, 0, 0, 0),
        ("pap", 1, 0, 0, 0, 1),
        ("bienici", 0, 0, 0, 0, 0),
        ("paruvendu", 1, 1, 0, 0, 0),
    ]
    assert [one["last_at"] for one in alerts][1] is None
    assert alerts[0]["last_at"].startswith("2026"), alerts[0]


def test_a_message_that_its_server_never_gives_is_told(client, store):
    """It may be an alert, and nobody knows of which site."""
    connect(client)
    assert client.get("/api/mailbox").json()["lost"] == 0
    for uid, days in enumerate((1, 2, 40), start=1):
        store.mailbox.saw(BOX, 7, uid, portal=NOBODY, sent_at=START - days * DAY, unread=1)
    shown = client.get("/api/mailbox").json()
    assert shown["lost"] == 2
    assert [one["received"] for one in shown["alerts"]] == [0, 0, 0, 0]


def test_a_demonstration_reads_no_mailbox(client, store, outside):
    app = FastAPI()
    install(app, replace(client.app.state.tools, demo=str))
    answer = connect(TestClient(app))
    assert answer.status_code == 409
    assert "démonstration" in answer.json()["message"]
    assert (store.mailbox.state(), outside.vault) == (None, {})
