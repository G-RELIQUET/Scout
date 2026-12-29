"""The mailbox, from the first word to the last. Its server is ``server.py``."""

import base64
import itertools
import locale
import logging
import re
import socket
import ssl
import threading
import time
import traceback
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from scout.core.errors import (
    TRIES_AGAIN,
    MailboxError,
    MailboxRefusedError,
    MailboxUnreachableError,
)
from scout.core.mailbox import Mailbox, mailbox_of
from scout.search.mail import imap
from scout.search.mail.base import LARGEST, TOGETHER, Envelope, Folder, Message
from tests.patience import in_time
from tests.search.mail.server import HANGS_UP, HARMLESS, SAYS_NOTHING, Mail, Server

TRUST = imap._trust  # what the computer trusts. The tests have a server of their own
NOON = datetime(2026, 12, 25, 12, tzinfo=UTC)
SINCE = datetime(2026, 11, 25, 12, tzinfo=UTC)
ALERT = """\
From: "Vos alertes" <Alertes@Portail.example>
Subject: Nouvelle annonce

Maison à vendre"""


def receive(
    server: Server, raw: str | bytes = ALERT, *, uid: int = 12, at: datetime = NOON
) -> None:
    raw = raw.encode() if isinstance(raw, str) else raw
    server.mails[uid] = Mail(raw=raw.replace(b"\n", b"\r\n"), received_at=at)


def opened(server: Server, /, **where: str) -> closing[Folder]:
    return closing(imap.open_folder(server.mailbox(**where), server.password))


def envelopes(server: Server, after: int = 0, since: datetime = SINCE) -> list[Envelope]:
    with opened(server) as folder:
        return folder.envelopes(folder.numbers(after, since))


def message(server: Server, raw: str | bytes) -> Message:
    receive(server, raw)
    with opened(server) as folder:
        found = folder.message(12)
    assert found is not None
    return found


# --- What is asked of it ---------------------------------------------------------


def test_a_whole_visit(server):
    receive(server)
    with opened(server) as folder:
        assert folder.validity == 7
        (envelope,) = folder.envelopes(folder.numbers(0, SINCE))
        folder.message(envelope.uid)
    about = "UID INTERNALDATE RFC822.SIZE"
    assert [one for one in server.received if one != "CAPABILITY"] == [
        'LOGIN "mes.alertes@exemple.fr" "abcd efgh"',
        'EXAMINE "INBOX"',
        "UID SEARCH SINCE 24-Nov-2026",
        f"UID FETCH 12 ({about} BODY.PEEK[HEADER.FIELDS (FROM)]<0.2000>)",
        f"UID FETCH 12 ({about} BODY.PEEK[]<0.{LARGEST}>)",
        "LOGOUT",
    ]


@pytest.mark.parametrize(
    "command",
    [
        'SELECT "INBOX"',
        "UID STORE 12 +FLAGS (\\Seen)",
        'UID COPY 12 "x"',
        'UID MOVE 12 "x"',
        "EXPUNGE",
        "CLOSE",
        'APPEND "INBOX" {3}',
        'DELETE "INBOX"',
        "UID FETCH 12 (UID INTERNALDATE RFC822.SIZE BODY[]<0.3000000>)",
        "UID FETCH 12 (RFC822)",
        'LOGIN "a" "b"\r\nA1 DELETE "INBOX"',
    ],
)
def test_what_changes_a_mailbox_would_be_seen(command):
    assert not HARMLESS.fullmatch(command)


# --- Who answers -----------------------------------------------------------------


def test_nothing_is_said_to_a_server_that_nobody_vouches_for(server, monkeypatch):
    monkeypatch.setattr(imap, "_trust", TRUST)
    with pytest.raises(MailboxUnreachableError, match="vérifier que c'est bien votre messagerie"):
        opened(server)
    assert server.received == []


def test_its_name_and_its_certificate_are_always_checked():
    assert TRUST().check_hostname
    assert TRUST().verify_mode is ssl.CERT_REQUIRED


def test_nor_to_one_that_bears_another_name(server):
    with pytest.raises(MailboxUnreachableError, match="vérifier que c'est bien votre messagerie"):
        opened(server, server="localhost")
    assert server.received == []


def test_nor_to_one_that_does_not_cipher():
    heard = []

    def answer() -> None:
        client, _ = listener.accept()
        with client:
            client.sendall(b"* OK hello\r\n")
            heard.append(client.recv(9999))

    with socket.create_server(("127.0.0.1", 0)) as listener:
        thread = threading.Thread(target=answer)
        thread.start()
        port = listener.getsockname()[1]
        mailbox = Mailbox(address="mes.alertes@exemple.fr", server="127.0.0.1", port=port)
        with pytest.raises(MailboxUnreachableError, match=r"n'a pas pu joindre 127\.0\.0\.1"):
            imap.open_folder(mailbox, "abcd efgh")
        thread.join()
    assert heard[0].startswith(b"\x16\x03")  # it asks to cipher, and says nothing else


def test_a_server_that_answers_nothing_at_all(monkeypatch):
    monkeypatch.setattr(imap, "PATIENCE", 0.2)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        too_late = threading.Timer(8, listener.close)
        too_late.start()
        port = listener.getsockname()[1]
        mailbox = Mailbox(address="mes.alertes@exemple.fr", server="127.0.0.1", port=port)
        with pytest.raises(MailboxUnreachableError, match="n'a pas pu joindre"):
            imap.open_folder(mailbox, "abcd efgh")
        assert too_late.is_alive()
        too_late.cancel()
        too_late.join()


@pytest.mark.parametrize(
    "error",
    [
        socket.gaierror(8, "nodename nor servname provided, or not known"),
        ConnectionRefusedError(61, "Connection refused"),
        TimeoutError("timed out"),
        UnicodeError("label empty or too long"),
    ],
    ids=lambda error: type(error).__name__,
)
def test_nobody_at_this_name(monkeypatch, error):
    def fails(*_: object, **__: object) -> None:
        raise error

    monkeypatch.setattr(socket, "create_connection", fails)
    mailbox = Mailbox(address="mes.alertes@exemple.fr", server="imap.exemple.fr")
    with pytest.raises(MailboxUnreachableError, match=r"joindre imap\.exemple\.fr\.") as raised:
        imap.open_folder(mailbox, "abcd efgh")
    assert TRIES_AGAIN in str(raised.value)


# --- Signing in ------------------------------------------------------------------


@pytest.mark.parametrize("password", ['a"b\\c', "{3} * % ( ]", "mot de passé", "€uros"])
def test_any_password_goes_through(server, password):
    server.password = password
    assert envelopes(server) == []


@pytest.mark.parametrize("can", ["", "SASL-IR", "AUTH=PLAIN"])
def test_an_accent_that_the_server_can_not_take_is_not_sent(server, can):
    server.capabilities, server.password = f"IMAP4rev1 {can}", "mot de passé"
    with pytest.raises(MailboxRefusedError, match="un accent ou un signe spécial"):
        opened(server)
    assert {*server.received} <= {"CAPABILITY", "LOGOUT"}


@pytest.mark.parametrize("hidden", ["\r\nA1 DELETE INBOX", "\n", "\x00", "\u200b", "\u00a0"])
@pytest.mark.parametrize("place", ["address", "password", "folder"])
def test_what_nobody_sees_is_refused_before_anything_is_sent(server, place, hidden):
    said = {"address": "mes.alertes@exemple.fr", "password": "abcd efgh", "folder": "INBOX"}
    said[place] += hidden
    server.address, server.password = said["address"], said["password"]
    with pytest.raises(MailboxRefusedError, match=r"caractère invisible.* au lieu de les coller"):
        opened(server, folder=said["folder"])
    assert server.received == []


# --- When it says no -------------------------------------------------------------

WRONG = "[AUTHENTICATIONFAILED] Invalid credentials (Failure)"
FOR_PROGRAMS = (
    "[ALERT] Application-specific password required: https://support.google.com/a (Failure)"
)
NOT_ENABLED = (
    "[ALERT] Your account is not enabled for IMAP use. Please visit your Gmail settings page and"
    " enable your account for IMAP access. (Failure)"
)
BY_BROWSER = "[ALERT] Please log in via your web browser: https://support.google.com/b (Failure)"


@pytest.mark.parametrize(
    ("domain", "words", "says"),
    [
        ("gmail.com", WRONG, "sur myaccount.google.com/apppasswords"),
        ("gmail.com", FOR_PROGRAMS, "sur myaccount.google.com/apppasswords"),
        ("gmail.com", NOT_ENABLED, "Activez « IMAP » dans ses paramètres"),
        ("gmail.com", BY_BROWSER, "Ouvrez cette boîte dans votre navigateur"),
        (
            "yahoo.fr",
            "[AUTHENTICATIONFAILED] LOGIN Invalid credentials",
            "sur login.yahoo.com/account/security",
        ),
        ("icloud.com", "[AUTHENTICATIONFAILED] Authentication Failed", "sur account.apple.com"),
        (
            "wanadoo.fr",
            "[AUTHENTICATIONFAILED] Authentication failed.",
            "autorisez les « Protocoles POP ou IMAP »",
        ),
        ("laposte.net", "LOGIN failed", "l'adresse principale de cette boîte"),
        ("gmx.fr", "authentication failed", "activez les « Fonctions POP3/IMAP »"),
        ("free.fr", "Échec", "Vérifiez-le, puis saisissez-le à nouveau"),
        ("exemple.fr", "[AUTHENTICATIONFAILED] Try later", "Vérifiez-le, puis saisissez-le à"),
        ("exemple.fr", "[AUTHORIZATIONFAILED] Try later", "Vérifiez-le, puis saisissez-le à"),
        ("exemple.fr", "[EXPIRED] Try later", "Vérifiez-le, puis saisissez-le à nouveau"),
        ("exemple.fr", "Too many wrong passwords, try later", "Vérifiez-le, puis saisissez-le à"),
        ("exemple.fr", "Bad credentials, try later", "Vérifiez-le, puis saisissez-le à nouveau"),
        ("exemple.fr", "IMAP access is disabled for this user", "Activez « IMAP »"),
        ("exemple.fr", "IMAP is not activated", "Activez « IMAP »"),
        ("exemple.fr", "Your account has been locked", "Ouvrez cette boîte dans votre navigateur"),
        ("exemple.fr", "Account blocked", "Ouvrez cette boîte dans votre navigateur"),
        ("exemple.fr", "This account is disabled", "Ouvrez cette boîte dans votre navigateur"),
        ("exemple.fr", "User suspended", "Ouvrez cette boîte dans votre navigateur"),
    ],
)
def test_a_refusal_says_what_to_do(server, monkeypatch, domain, words, says):
    known = mailbox_of(f"a@{domain}", "imap.exemple.fr" if domain == "exemple.fr" else "").server
    monkeypatch.setitem(imap._WRONG_AT, "127.0.0.1", imap._WRONG_AT.get(known, imap._WRONG))
    server.answers["LOGIN"] = [f"{{tag}} NO {words}\r\n".encode()]
    with pytest.raises(MailboxRefusedError) as raised:
        opened(server)
    assert says in str(raised.value)
    assert "dans Scout" in str(raised.value)  # where to say that it is done
    assert TRIES_AGAIN not in str(raised.value)
    assert server.received[-1] == "LOGOUT"


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        ([b"{tag} BAD Invalid credentials\r\n"], "Vérifiez-le, puis saisissez-le à nouveau"),
        ([b"* BYE Your account is locked\r\n", HANGS_UP], "dans votre navigateur"),
    ],
)
def test_a_refusal_may_come_another_way(server, answer, says):
    server.answers["LOGIN"] = answer
    with pytest.raises(MailboxRefusedError, match=says):
        opened(server)


def test_a_browser_is_asked_for_before_the_refusal_itself(server):
    link = b"https://accounts.google.com/signin/continue?x=1"
    server.answers["LOGIN"] = [
        b"* NO [WEBALERT %b] Web login required.\r\n" % link,
        b"{tag} NO [AUTHENTICATIONFAILED] Invalid credentials (Failure)\r\n",
    ]
    with pytest.raises(MailboxRefusedError, match="Ouvrez cette boîte dans votre navigateur"):
        opened(server)


@pytest.mark.parametrize(
    "words",
    [
        "[ALERT] Too many simultaneous connections. (Failure)",
        "[ALERT] Account exceeded command or bandwidth limits. (Failure)",
        "[OVERQUOTA] Account exceeded its limits. (Failure)",
        "[UNAVAILABLE] The password can't be checked",
        "[LIMIT] LOGIN hit.",
        "[INUSE] No",
        "[SERVERBUG] No",
        "Rate limit hit",
        "Temporary System Problem",
        "Try again later",
        "Trop de connexions",
        "Réessayez plus tard",
        "Service indisponible",
        "Service unavailable",
        "Server is down for maintenance",
        "internal server error",
        "System busy",
    ],
)
@pytest.mark.parametrize("command", ["LOGIN", "EXAMINE", "UID SEARCH", "UID FETCH"])
def test_a_failure_is_no_refusal(server, command, words):
    """After a refusal Scout stops. After a failure it tries again."""
    receive(server)
    server.answers[command] = [f"{{tag}} NO {words}\r\n".encode()]
    with pytest.raises(MailboxUnreachableError, match="ne peut pas répondre pour l'instant") as no:
        envelopes(server)
    assert TRIES_AGAIN in str(no.value)


@pytest.mark.parametrize("command", ["", "LOGIN", "EXAMINE", "UID SEARCH", "UID FETCH"])
@pytest.mark.parametrize(
    "answer",
    [
        [b"* BYE Too many connections\r\n", HANGS_UP],
        [b"* BAD internal server error\r\n", HANGS_UP],
        [b"{tag} BAD Could not parse command\r\n"],
        [b"* \r\n(\r\n\x00\xff\r\n", HANGS_UP],
        [b"no new line", HANGS_UP],
        [HANGS_UP],
    ],
    ids=["bye", "bad", "no such command", "nonsense", "half a line", "hangs up"],
)
def test_nor_is_what_makes_no_sense(server, command, answer):
    receive(server)
    server.answers[command] = answer
    began = time.monotonic()
    with pytest.raises(MailboxUnreachableError, match="ne peut pas répondre pour l'instant"):
        envelopes(server)
    assert time.monotonic() - began < 5


def test_nor_is_a_no_that_follows_a_breakdown(server):
    """Free says it of a mailbox that it has blocked."""
    server.answers["LOGIN"] = [b"* BAD internal server error\r\n{tag} NO LOGIN failed\r\n"]
    with pytest.raises(MailboxUnreachableError, match="ouvrez cette boîte dans votre navigateur"):
        opened(server)


@pytest.mark.parametrize(
    "answer",
    [
        [b"{tag} NO abcd efgh is no password\r\n"],
        [b"{tag} BAD abcd efgh?\r\n"],
        [b"* BYE abcd efgh\r\n", HANGS_UP],
        [b"* NO abcd efgh\r\n", HANGS_UP],
        [b"abcd efgh\r\n", HANGS_UP],
        [b"* abcd efgh", HANGS_UP],
    ],
)
def test_the_password_is_in_no_error_nor_in_the_log(server, caplog, answer):
    server.answers["LOGIN"] = answer
    with caplog.at_level(logging.DEBUG), pytest.raises(MailboxError) as raised:
        opened(server)
    error = raised.value
    assert error.__context__ is error.__cause__ is None
    told = "".join(traceback.format_exception(error)) + repr(error) + caplog.text
    assert server.password not in told
    assert server.address not in told


def test_nor_when_python_repeats_it(server, monkeypatch, caplog):
    def fails(*words: object) -> None:
        raise ValueError(*words)

    monkeypatch.setattr(imap._Connection, "xatom", fails)
    with caplog.at_level(logging.DEBUG), pytest.raises(MailboxUnreachableError) as raised:
        opened(server)
    assert raised.value.__context__ is None
    assert "ValueError" in caplog.text
    assert server.password not in caplog.text


def test_a_folder_that_is_not_there(server):
    with pytest.raises(MailboxRefusedError, match=r"pas de dossier « Alertes »\. Créez-le"):
        opened(server, folder="Alertes")
    server.answers["EXAMINE"] = [b"{tag} NO Unknown Mailbox\r\n"]
    with pytest.raises(MailboxUnreachableError):  # this one is in every mailbox
        opened(server)


def test_a_folder_without_its_number_can_not_be_read(server):
    """Scout wouldn't know that the numbers of the messages have started again."""
    for said in (b"", b"* OK [UIDVALIDITY x]\r\n"):
        server.answers["EXAMINE"] = [said + b"{tag} OK done\r\n"]
        with pytest.raises(MailboxUnreachableError):
            opened(server)


# --- Envelopes -------------------------------------------------------------------


@pytest.mark.parametrize("about_first", [True, False])
def test_an_envelope(server, about_first):
    server.about_first = about_first
    paris = timezone(timedelta(hours=1))
    receive(server, at=datetime(2026, 12, 26, 0, 15, tzinfo=paris))
    receive(server, uid=13)
    first, second = envelopes(server)
    size = len(server.mails[12].raw)
    sent_at = datetime(2026, 12, 25, 23, 15, tzinfo=UTC)
    assert first == Envelope(uid=12, sender="alertes@portail.example", sent_at=sent_at, size=size)
    assert first.sent_at.tzinfo is UTC
    assert (second.uid, second.sent_at) == (13, NOON)


@pytest.mark.parametrize(
    ("head", "sender"),
    [
        ("From: alertes@portail.example", "alertes@portail.example"),
        ("FROM:<Alertes@Portail.EXAMPLE>", "alertes@portail.example"),
        ("From: Vos alertes\n <alertes@portail.example>", "alertes@portail.example"),
        ("From: L'équipe, à Nantes <a.b+c@mail.portail.example>", "a.b+c@mail.portail.example"),
        ("From: =?utf-8?q?L=27=C3=A9quipe?= <a@portail.example>", "a@portail.example"),
        ('From: "alertes@leboncoin.fr" <autre@ailleurs.example>', "autre@ailleurs.example"),
        ("From: alertes@leboncoin.fr <autre@ailleurs.example>", "autre@ailleurs.example"),
        ('From: "\\" <a@leboncoin.fr>" <autre@ailleurs.example>', "autre@ailleurs.example"),
        ("From: (<a@leboncoin.fr>) autre@ailleurs.example", "autre@ailleurs.example"),
        ("From: autre@ailleurs.example (a@leboncoin.fr)", "autre@ailleurs.example"),
        ("Reply-To: a@leboncoin.fr\nFrom: autre@ailleurs.example", "autre@ailleurs.example"),
        ("From: a@leboncoin.fr, autre@ailleurs.example", ""),
        ("From: a@leboncoin.fr, Autre <autre@ailleurs.example>", ""),
        ("From: <a@leboncoin.fr>, <autre@ailleurs.example>", ""),
        ("From: <a@leboncoin.fr> <autre@ailleurs.example>", ""),
        ("From: a@leboncoin.fr\nFrom: autre@ailleurs.example", ""),
        ("From: Tous: a@leboncoin.fr;", ""),
        ("From: autre@ailleurs.example@leboncoin.fr", ""),
        ("From: autre@ailleurs.example <a@leboncoin.fr", ""),
        ("From: leboncoin.fr", ""),
        ("From:", ""),
        ("Subject: Bonjour", ""),
        # Cut right after the first of them.
        (f"From: {'x' * 1977} <a@leboncoin.fr>, autre@ailleurs.example", ""),
    ],
)
def test_who_has_sent_it(server, head, sender):
    receive(server, f"{head}\n\nBonjour")
    (envelope,) = envelopes(server)
    assert envelope.sender == sender


def test_what_was_seen_is_not_seen_again(server):
    receive(server)
    assert envelopes(server, after=12) == []
    assert not any(one.startswith("UID FETCH") for one in server.received)
    receive(server, uid=13)
    assert [one.uid for one in envelopes(server, after=12)] == [13]


def test_a_new_mailbox_is_empty(server):
    assert envelopes(server) == []
    server.answers["UID SEARCH"] = [b"{tag} OK nothing\r\n"]
    assert envelopes(server) == []


def test_a_search_knows_days_and_misses_no_message(server):
    since = datetime(2026, 12, 26, 7, tzinfo=UTC)
    receive(server, uid=1, at=since - timedelta(days=3))
    receive(server, uid=2, at=since)
    # Still the day before for this server, and after ``since`` all the same.
    receive(server, uid=3, at=datetime(2026, 12, 25, 23, 30, tzinfo=timezone(timedelta(hours=-8))))
    assert [one.uid for one in envelopes(server, since=since)] == [2, 3]


def test_the_date_is_in_english_whatever_the_computer_speaks(server):
    before = locale.setlocale(locale.LC_TIME)
    try:
        locale.setlocale(locale.LC_TIME, "fr_FR.UTF-8")
    except locale.Error:
        pytest.skip("this computer speaks no French")
    try:
        assert f"{NOON:%b}" != "Dec"
        receive(server)
        assert [one.sent_at for one in envelopes(server, since=NOON)] == [NOON]
    finally:
        locale.setlocale(locale.LC_TIME, before)
    assert "UID SEARCH SINCE 24-Dec-2026" in server.received


def test_the_oldest_come_first(server):
    numbers = [*range(1_000, 251_000, 1_000)]
    for uid in reversed(numbers):
        receive(server, uid=uid)
    with opened(server) as folder:
        assert folder.numbers(0, SINCE) == numbers
        some = numbers[:TOGETHER]
        assert [one.uid for one in folder.envelopes(some)] == some


ABOUT_12 = b'UID 12 INTERNALDATE "25-Dec-2026 12:00:00 -0000" RFC822.SIZE 900'


def test_what_the_server_says_unasked_is_left_aside(server):
    head = b"BODY[HEADER.FIELDS (FROM)]<0> {29}\r\nFrom: a@portail.example\r\n  \r\n"
    server.answers["UID SEARCH"] = [b"* 3 EXISTS\r\n* SEARCH 12\r\n* 1 EXPUNGE\r\n{tag} OK ok\r\n"]
    server.answers["UID FETCH"] = [
        b"* 1 FETCH (FLAGS (\\Seen))\r\n",
        b"* 2 FETCH (%b %b)\r\n" % (ABOUT_12, head),
        b"* 2 FETCH (UID 12 FLAGS (\\Seen))\r\n",
        b"* 3 FETCH (%b %b)\r\n" % (ABOUT_12.replace(b"12", b"13", 1), head),
        b"{tag} OK done\r\n",
    ]
    (envelope,) = envelopes(server)
    assert envelope == Envelope(uid=12, sender="a@portail.example", sent_at=NOON, size=900)


@pytest.mark.parametrize(
    "then",
    [
        b"{tag} OK done\r\n",
        b"{tag} NO [ALERT] Some messages could not be FETCHed (Failure)\r\n",
        b'* 2 FETCH (UID 13 INTERNALDATE "25-Dec-2026 99:00:00 +0000" RFC822.SIZE 9)\r\n'
        b"{tag} OK done\r\n",
        b'* 2 FETCH (UID 13 INTERNALDATE "31-Dec-9999 23:00:00 -1200" RFC822.SIZE 9)\r\n'
        b"{tag} OK done\r\n",
    ],
    ids=["silence", "no", "no such hour", "no such day"],
)
def test_a_message_that_is_not_given_stops_nothing(server, caplog, then):
    given = b"* 1 FETCH (%b BODY[HEADER.FIELDS (FROM)]<0> {2}\r\n\r\n)\r\n" % ABOUT_12
    server.answers["UID SEARCH"] = [b"* SEARCH 12 13\r\n{tag} OK done\r\n"]
    server.answers["UID FETCH"] = [given + then]
    with caplog.at_level(logging.INFO):
        assert [one.uid for one in envelopes(server)] == [12]
    assert "gives 1 of the 2 messages" in caplog.text


@pytest.mark.parametrize(
    "answer",
    [
        b'* 1 FETCH (UID 12 INTERNALDATE "25-Dec-2026 99:00:00 +0000" RFC822.SIZE 9 BODY[] "")\r\n',
        b'* 1 FETCH (UID 12 INTERNALDATE "31-Dec-9999 23:00:00 -1200" RFC822.SIZE 9 BODY[] "")\r\n',
        b'* 1 FETCH (UID 12 INTERNALDATE "yesterday" RFC822.SIZE 9 BODY[] "")\r\n',
        b"* 1 FETCH (UID 12 RFC822.SIZE 9)\r\n",
    ],
)
def test_what_scout_can_not_read_is_no_empty_mailbox(server, answer):
    server.answers["UID SEARCH"] = [b"* SEARCH 12\r\n{tag} OK done\r\n"]
    server.answers["UID FETCH"] = [answer + b"{tag} OK done\r\n"]
    with pytest.raises(MailboxUnreachableError):
        envelopes(server)


@pytest.mark.parametrize("command", ["UID SEARCH", "UID FETCH"])
def test_nor_is_what_the_server_refuses(server, command):
    receive(server)
    server.answers[command] = [b"{tag} NO I won't\r\n"]
    with pytest.raises(MailboxUnreachableError):
        envelopes(server)


# --- Messages --------------------------------------------------------------------


def test_a_message(server):
    found = message(
        server,
        """\
From: <alertes@portail.example>
Subject: =?utf-8?q?Nouvelle_annonce_=C3=A0?=
 =?utf-8?q?_Rezeville?=
Content-Type: Multipart/Alternative; charset=x;
 boundary="b (1)+"

Only for programs of another age.
--b (1)+
Content-Type: text/plain; charset=utf-8

Maison à vendre

--b (1)
--b (1)+ \t
Content-Type: TEXT/HTML; charset="utf-8"
Content-Transfer-Encoding: Base64

PHA+TWFpc29uIMOg
IHZlbmRyZTwvcD4=
--b (1)+--
The end.
--b (1)+
Content-Type: text/plain

Trop tard""",
    )
    assert found.subject == "Nouvelle annonce à Rezeville"
    assert found.text == "Maison à vendre\r\n\r\n--b (1)"
    assert found.html == "<p>Maison à vendre</p>"
    assert (found.envelope.uid, found.envelope.sent_at) == (12, NOON)
    assert found.envelope.size == len(server.mails[12].raw)


def test_what_is_attached_is_left_aside(server):
    found = message(
        server,
        """\
Content-Type: multipart/mixed; boundary=out

--out
Content-Type: multipart/related; boundary=in

--in
Content-Type: text/html
Content-Disposition: inline

<p>Maison</p>
--in
Content-Type: image/png
Content-Transfer-Encoding: base64

iVBORw0KGgo=
--in--
--out
Content-Type: text/html; name="fiche.html"
Content-Disposition: ATTACHMENT; filename="fiche.html"

<p>Pièce jointe</p>
--out
Content-Type: message/rfc822

Subject: Un autre message

Transféré
--out
Content-Type: text/html

<p>Jardin</p>
--out--""",
    )
    assert (found.html, found.text, found.subject) == ("<p>Maison</p>\n<p>Jardin</p>", "", "")


@pytest.mark.parametrize(
    ("charset", "written", "read"),
    [
        ("utf-8", "Près de l'étang, 300 000 €".encode(), "Près de l'étang, 300 000 €"),
        ("iso-8859-1", "Près de l'étang".encode(), "Près de l'étang"),  # a wrong one
        ("us-ascii", "Près de l'étang".encode("cp1252"), "Près de l'étang"),
        (
            "iso-8859-1",
            b"300 000 \x80, l\x92\x9cil",
            "300 000 €, l\N{RIGHT SINGLE QUOTATION MARK}œil",
        ),
        ("ISO-8859-15", "300 000 €, cœur".encode("iso-8859-15"), "300 000 €, cœur"),
        ("x-unknown", "Près de l'étang".encode(), "Près de l'étang"),
        ("", "Près de l'étang".encode("cp1252"), "Près de l'étang"),
        ("utf-8", "Près".encode() + b"\xff" + "é".encode(), "Près\N{REPLACEMENT CHARACTER}é"),
        ("cp1252", b"Pr\xe8s\x81", "Près\N{REPLACEMENT CHARACTER}"),
        ("utf-8", b"\xef\xbb\xbfMaison", "Maison"),
    ],
)
def test_letters(server, charset, written, read):
    head = f"Content-Type: text/plain; charset={charset}\n\n".encode()
    assert message(server, head + written).text == read


@pytest.mark.parametrize(
    ("encoding", "written", "read"),
    [
        ("base64", "TWFpc29u", "Maison"),
        ("BASE64", "TW Fp\n*c2\n9u!", "Maison"),
        ("base64", "TWFpc29uIQ", "Maison!"),  # its end is lost
        ("base64", "TWFpc29uIQ==IEphcmRpbg==", "Maison! Jardin"),
        ("base64", "TWFpc29uI", "Maison"),
        ("base64", "é", ""),
        ("quoted-printable", "Pr=C3=A8s de =\nNantes =ZZ =", "Près de Nantes =ZZ "),
        ("8bit", "Près", "Près"),
        ("x-unknown", "Près", "Près"),
    ],
)
def test_encodings(server, encoding, written, read):
    assert message(server, f"Content-Transfer-Encoding: {encoding}\n\n{written}").text == read


@pytest.mark.parametrize(
    ("head", "subject"),
    [
        ("Subject: Maison à vendre", "Maison à vendre"),
        ("Subject: =?iso-8859-1?q?Pr=E8s_de?= Nantes", "Près de Nantes"),
        ("Subject: =?utf-8?b?UHLDqHM=?=", "Près"),
        ("Subject: =?utf-8?q?Pr=C3?= =?utf-8?q?=A8s?=", "Près"),  # cut inside a letter
        ("Subject: =?utf-8?b?a?= Nantes", "=?utf-8?b?a?= Nantes"),
        ("Subject: Un\nSubject: Deux", "Un"),
        ("Subject: =?utf-8?q?Une=0A_maison?=", "Une maison"),
        ("subject:\n Maison", "Maison"),
        (f"Subject: {'a' * 9000}", "a" * 2000),
        ("X-Subject: Non", ""),
    ],
)
def test_subjects(server, head, subject):
    assert message(server, f"{head}\n\nBonjour").subject == subject


@pytest.mark.parametrize(
    ("raw", "text"),
    [
        ("", ""),
        ("Subject: Rien d'autre", ""),
        ("\nMaison", "Maison"),
        ("Content-Type: multipart/mixed\n\n--b\n\nMaison\n--b--", ""),
        ("Content-Type: multipart/mixed; boundary=b\n\nMaison", ""),
        ("Content-Type: multipart/mixed; boundary=b\n\n--b\n\nMaison", "Maison"),
        ("Content-Type: multipart/mixed; boundary=b\n\n--b\n\nMaison\n--b", "Maison"),
        ("Content-Type: application/pdf\n\nMaison", ""),
        ("Content-Type: ;;;\n\nMaison", ""),
    ],
)
def test_odd_shapes(server, raw, text):
    found = message(server, raw)
    assert (found.text.strip(), found.html) == (text, "")


def nested(many: int) -> bytes:
    """As many parts, each inside the one before."""
    about = b"Content-Type: multipart/mixed; boundary=b%d\n\n--b%d\n"
    return b"".join(about % (number, number) for number in range(many)) + b"\nMaison"


def test_parts_inside_parts(server):
    assert message(server, nested(9)).text == "Maison"
    assert message(server, nested(400)).text == ""


IN_PARTS = b"Content-Type: multipart/mixed; boundary=b\n\n"
IN_BASE64 = b"Content-Transfer-Encoding: base64\n\n"
IN_QUOTED = b"Content-Transfer-Encoding: quoted-printable\n\n"


@pytest.mark.parametrize(
    ("start", "then"),
    [
        (nested(900), b"--b1\na\n"),
        (IN_PARTS, b"--b\n\nMaison\n"),
        (IN_PARTS, b"--b \t"),
        (IN_PARTS + b"--b", b" "),
        (b"Content-Type: multipart/mixed;", b" boundary"),
        (b"Content-Type: multipart/mixed; ", b"boundary="),
        (b"Content-Type: ", b";"),
        (b"", b"Subject: a\n"),
        (b"Subject: a", b"\n a"),
        (b"Subject: ", b"=?utf-8?q?=41?= "),
        (b"Subject: ", b"=?"),
        (b"Subject", b" "),
        (b"Subject: a\r", b"\n\r"),
        (IN_BASE64, b"="),
        (IN_BASE64, b"A="),
        (IN_BASE64, b"A "),
        (IN_QUOTED, b"=\n"),
        (IN_QUOTED, b" "),
    ],
    ids=[
        "parts inside parts",
        "parts",
        "almost parts",
        "the blank after a boundary",
        "names of a boundary",
        "boundaries",
        "semicolons",
        "headers",
        "a folded header",
        "words in a subject",
        "halves of a word",
        "the blank before a colon",
        "lines that are almost empty",
        "the end of base64",
        "bits of base64",
        "base64 with holes",
        "soft line breaks",
        "blanks",
    ],
)
def test_no_message_can_keep_scout_busy(start, then):
    """As large as Scout accepts. Python's ``email`` takes eight seconds on a tenth of the first."""
    envelope = Envelope(uid=12, sender="", sent_at=NOON, size=0)
    raw = start + then * ((LARGEST - len(start)) // len(then))
    began = time.process_time()
    imap._mail(envelope, raw)
    in_time(time.process_time() - began, 2)


def test_nor_can_a_sender(server):
    began = time.process_time()
    assert message(server, "From: " + '"\\' * 1_400_000 + "\n\nMaison").text == "Maison"
    in_time(time.process_time() - began, 2)


def test_a_message_as_large_as_it_can_be(server):
    page = "<p>Maison à vendre, près de l'étang.</p>\n" * 49_000
    raw = (
        b"Content-Type: text/html; charset=utf-8\n" + IN_BASE64 + base64.encodebytes(page.encode())
    )
    began = time.process_time()
    found = message(server, raw)
    in_time(time.process_time() - began, 2)
    assert found.html == page
    assert 2_900_000 < found.envelope.size < LARGEST


def test_a_message_that_is_no_longer_there(server):
    receive(server)
    with opened(server) as folder:
        assert folder.message(13) is None
        server.answers["UID FETCH"] = [b"{tag} NO [EXPUNGEISSUED] Some were deleted\r\n"]
        assert folder.message(12) is None


def test_a_server_that_only_gives_the_whole(server):
    """The limit is in the rules. Refused, it would stop every pass, and Scout would say each time
    that the mailbox can't answer for now."""
    server.can_cut = False
    receive(server)
    receive(server, ALERT.replace("Alertes@", "x" * 2_000 + "@"), uid=13)
    with opened(server) as folder:
        known, too_long = folder.envelopes([12, 13])
        found = folder.message(12)
    assert (known.sender, too_long.sender) == ("alertes@portail.example", "")
    assert found is not None
    assert (found.subject, found.text) == ("Nouvelle annonce", "Maison à vendre")


@pytest.mark.parametrize(
    "answer",
    [
        b"{tag} NO [ALERT] Some messages could not be FETCHed (Failure)\r\n",
        b"{tag} BAD Could not parse command\r\n",
        b"* 1 FETCH (UID 12 BODY[]<0> NIL)\r\n{tag} OK done\r\n",
        b'* 1 FETCH (UID 12 INTERNALDATE "31-Dec-9999 23:00:00 -1200" RFC822.SIZE 9)\r\n'
        b"{tag} OK done\r\n",
    ],
    ids=["no", "bad", "nothing", "no such day"],
)
def test_a_message_that_the_server_can_not_give_is_not_said_to_be_gone(server, answer):
    """It would hide an alert. The pass stops there, and leaves it only after a few more."""
    receive(server)
    receive(server, uid=13)
    with opened(server) as folder:
        server.answers["UID FETCH"] = [answer]
        with pytest.raises(MailboxUnreachableError):
            folder.message(12)
        del server.answers["UID FETCH"]
        assert folder.message(13) is not None


@pytest.mark.parametrize(
    "words", ["NO [UNAVAILABLE] Try again later", "BAD Request is throttled", "BAD System busy"]
)
def test_a_failure_stops_there_and_loses_no_message(server, words):
    receive(server)
    with opened(server) as folder:
        server.answers["UID FETCH"] = [f"{{tag}} {words}\r\n".encode()]
        with pytest.raises(MailboxUnreachableError):
            folder.message(12)


# --- When it drags on ------------------------------------------------------------


GOOD = {
    "": b"* OK hello\r\n",
    "LOGIN": b"{tag} OK done\r\n",
    "EXAMINE": b"* OK [UIDVALIDITY 7]\r\n{tag} OK done\r\n",
    "UID SEARCH": b"* SEARCH 12\r\n{tag} OK done\r\n",
    "UID FETCH": b"* 1 FETCH (%b BODY[]<0> {2}\r\n\r\n)\r\n{tag} OK done\r\n" % ABOUT_12,
}


@pytest.mark.parametrize("command", GOOD)
def test_a_silent_server_is_left(server, monkeypatch, command):
    monkeypatch.setattr(imap, "PATIENCE", 0.2)
    monkeypatch.setattr(imap, "_GOODBYE", 0.1)
    receive(server)
    server.answers[command] = SAYS_NOTHING
    began = time.monotonic()
    with pytest.raises(MailboxUnreachableError):
        envelopes(server)
    assert time.monotonic() - began < 5


def each_piece_takes(monkeypatch: pytest.MonkeyPatch, seconds: float) -> None:
    """Scout looks at the clock before each of them. No test waits for real."""
    looks = itertools.count(0, seconds)
    monkeypatch.setattr(imap, "time", SimpleNamespace(monotonic=lambda: next(looks)))


@pytest.mark.parametrize("command", GOOD)
def test_so_is_one_that_answers_a_byte_at_a_time(server, monkeypatch, command):
    each_piece_takes(monkeypatch, seconds=4)
    server.answers["UID SEARCH"] = [GOOD["UID SEARCH"]]
    server.answers["UID FETCH"] = [GOOD["UID FETCH"]]
    server.answers[command] = [GOOD[command]]
    assert len(envelopes(server)) == 1
    server.answers[command] = re.findall(rb"\{tag\}|.", GOOD[command], re.DOTALL)
    with pytest.raises(MailboxUnreachableError):
        envelopes(server)


@pytest.mark.parametrize("piece", [b"x" * 60_000, b"* 1 EXISTS\r\n" * 5_000], ids=["line", "lines"])
def test_what_has_no_end_is_cut(server, monkeypatch, piece):
    monkeypatch.setattr(imap, "_ROOM", 500_000)
    pieces = iter([piece] * 200)
    server.answers["UID SEARCH"] = pieces
    with pytest.raises(MailboxUnreachableError):
        envelopes(server)
    assert len(list(pieces)) > 100


@pytest.mark.parametrize("size", [b"3000000000", b"9" * 5_000], ids=["large", "no number"])
def test_more_than_what_was_asked_for_is_not_waited_for(server, size):
    server.answers["UID FETCH"] = [b"* 1 FETCH (BODY[]<0> {%b}\r\n" % size]
    began = time.monotonic()
    with opened(server) as folder, pytest.raises(MailboxUnreachableError):
        folder.message(12)
    assert time.monotonic() - began < 5


def test_a_large_message_is_given_the_time_that_it_takes(server, monkeypatch):
    each_piece_takes(monkeypatch, seconds=0.3)  # 16 kB in each: 37 seconds in all
    receive(server, "\n" + "a" * 2_000_000)
    with opened(server) as folder:
        assert folder.message(12).text == "a" * 2_000_000


# --- Goodbye ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        SAYS_NOTHING,
        [HANGS_UP],
        [b"* BYE bye\r\n", HANGS_UP],
        [b"{tag} BAD what?\r\n"],
        [b"* x {%b}\r\n" % (b"9" * 5_000)],
        itertools.repeat(b"x" * 60_000, 1_000),
    ],
    ids=["silent", "hangs up", "half", "refuses", "odd", "endless"],
)
def test_goodbye_whatever_the_server_does(server, monkeypatch, answer):
    monkeypatch.setattr(imap, "_GOODBYE", 0.2)
    server.answers["LOGOUT"] = answer
    folder = imap.open_folder(server.mailbox(), server.password)
    began = time.monotonic()
    folder.close()
    folder.close()  # nor is it an error to say it twice
    assert time.monotonic() - began < 5


def test_goodbye_when_the_server_is_gone(server):
    server.answers["UID SEARCH"] = [HANGS_UP]
    folder = imap.open_folder(server.mailbox(), server.password)
    with pytest.raises(MailboxUnreachableError):
        folder.numbers(0, SINCE)
    folder.close()


def test_nothing_stays_open_when_scout_is_stopped_while_it_signs_in(server, monkeypatch):
    def stopped(*_: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(imap, "_examine", stopped)
    with pytest.raises(KeyboardInterrupt):
        opened(server)
    assert server.received[-1] == "LOGOUT"
