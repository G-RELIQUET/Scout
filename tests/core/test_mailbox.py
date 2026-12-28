import pytest

from scout.core.errors import MailboxError
from scout.core.mailbox import Mailbox, mailbox_of


@pytest.mark.parametrize(
    ("address", "server"),
    [
        ("mes-alertes@gmail.com", "imap.gmail.com"),
        (" Mes.Alertes@Gmail.com ", "imap.gmail.com"),
        ("alertes@orange.fr", "imap.orange.fr"),
        ("alertes@laposte.net", "imap.laposte.net"),
        ("alertes@icloud.com", "imap.mail.me.com"),
    ],
)
def test_the_server_of_a_well_known_mailbox_is_guessed(address, server):
    assert mailbox_of(address) == Mailbox(address=address.strip(), server=server)


def test_the_user_gives_the_server_of_any_other():
    with pytest.raises(MailboxError, match="IMAP"):
        mailbox_of("alertes@exemple.fr")
    assert mailbox_of("alertes@exemple.fr", " IMAP.Exemple.fr ").server == "imap.exemple.fr"


@pytest.mark.parametrize("address", ["a@outlook.fr", "a@Hotmail.com", "a@live.fr", "a@pm.me"])
def test_a_mailbox_that_no_program_may_read_is_refused_with_a_way_out(address):
    with pytest.raises(MailboxError, match="Créez une adresse Gmail gratuite"):
        mailbox_of(address, "imap.exemple.fr")


@pytest.mark.parametrize(
    "address", ["", "alertes", "alertes@", "@gmail.com", "a b@gmail.com", "a@gmail.com\r\nX: y"]
)
def test_what_is_no_address_is_refused(address):
    with pytest.raises(MailboxError, match="pas complète"):
        mailbox_of(address)


@pytest.mark.parametrize("server", ["imap", "imap exemple.fr", "http://imap.exemple.fr", "-a.fr"])
def test_what_is_no_server_is_refused(server):
    with pytest.raises(MailboxError, match="serveur"):
        mailbox_of("alertes@exemple.fr", server)


def test_an_endless_address_takes_no_time():
    for address in ("a" * 100_000 + "@gmail.com", "a@" + "b." * 50_000 + "fr"):
        with pytest.raises(MailboxError):
            mailbox_of(address)
