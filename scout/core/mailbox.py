"""The mailbox kept for the alerts of the big sites: where it is, and how it is doing.

Its password is only in the keychain of the computer: see ``scout.core.secrets``.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from scout.core.errors import MailboxError


@dataclass(frozen=True, slots=True, kw_only=True)
class Mailbox:
    address: str  # also the name that signs in
    server: str  # "imap.gmail.com"
    port: int = 993  # ciphered from the first byte. Scout speaks to no other kind
    folder: str = "INBOX"


class MailboxStatus(StrEnum):
    NEW = "new"  # not read yet
    WORKING = "working"
    REFUSED = "refused"  # not asked again until the user changes something: it would be locked
    UNREACHABLE = "unreachable"  # tried again at the next pass


@dataclass(frozen=True, slots=True, kw_only=True)
class MailboxState:
    mailbox: Mailbox
    connected_at: datetime
    status: MailboxStatus = MailboxStatus.NEW
    problem: str | None = None  # French, shown as it is
    tried_at: datetime | None = None
    read_at: datetime | None = None  # the last time that all of it was read


@dataclass(frozen=True, slots=True, kw_only=True)
class Card:
    """One of the listings that an alert shows, cut out of it.

    Claude may be shown its words, never its address nor its photos: those come from where they
    stand in the message, and from nobody's reading.
    """

    text: str  # as on the screen: one line for each of its lines
    url: str | None = None  # where it leads, on the site that sent the alert and nowhere else
    photos: tuple[str, ...] = ()
    alone: bool = True  # False: several homes may be in it, that nobody could tell apart


@dataclass(frozen=True, slots=True, kw_only=True)
class CardToRead:
    """One that no rule could read, until Claude does."""

    id: int
    portal: str  # the key of a ``Portal``
    sent_at: datetime  # when the mailbox received the alert
    card: Card


NOBODY = ""
"""In place of the ``Portal`` of a message, when the mailbox could not even say who wrote it."""


@dataclass(frozen=True, slots=True, kw_only=True)
class AlertSeen:
    """One e-mail of a big site, and what came of it. Neither its words nor its links."""

    portal: str  # the key of a ``Portal``, or ``NOBODY``
    sent_at: datetime
    found: int = 0  # listings that it gave
    unread: int = 0  # those that Scout sees in it, and can't read
    waiting: int = 0  # those that Claude has yet to read


_SERVERS = {
    "imap.gmail.com": "gmail.com googlemail.com",
    "imap.mail.yahoo.com": "yahoo.fr yahoo.com ymail.com rocketmail.com",
    "imap.mail.me.com": "icloud.com me.com mac.com",
    "imap.orange.fr": "orange.fr wanadoo.fr",
    "imap.free.fr": "free.fr",
    "imap.sfr.fr": "sfr.fr neuf.fr club-internet.fr cegetel.net",
    "imap.laposte.net": "laposte.net",
    "imap.bbox.fr": "bbox.fr",
    "imap.gmx.com": "gmx.fr gmx.com",
}
_SERVER = {name: server for server, names in _SERVERS.items() for name in names.split()}
_MICROSOFT = frozenset(
    ["outlook.com", "outlook.fr", "hotmail.com", "hotmail.fr", "live.com", "live.fr", "msn.com"]
)
_PROTON = frozenset(["proton.me", "protonmail.com", "pm.me"])
_ADDRESS = re.compile(r"[^\s@\"(),:;<>\[\]\\]{1,64}@([a-z0-9](?:[a-z0-9.-]{0,250}[a-z0-9])?)", re.I)


def mailbox_of(address: str, server: str = "") -> Mailbox:
    """Where the messages of this address are. ``server`` is the user's word for it, if any.

    ``MailboxError``, in French, for what is no address, for a mailbox that lets no program
    sign in with a password (Outlook, Proton), and for one whose server Scout doesn't know:
    the user is then asked for its name.
    """
    address, server = address.strip(), server.strip().lower()
    found = _ADDRESS.fullmatch(address)
    if found is None:
        raise MailboxError(
            "Cette adresse n'est pas complète. Exemple : mes-alertes@gmail.com", "address"
        )
    domain = found[1].lower()
    if domain in _MICROSOFT:
        raise MailboxError(
            "Outlook et Hotmail ne laissent plus un programme lire une boîte avec un mot de passe."
            " Créez une adresse Gmail gratuite, réservée à vos alertes.",
            "address",
        )
    if domain in _PROTON:
        raise MailboxError(
            "Proton ne laisse lire une boîte que par son propre logiciel, dans sa formule payante."
            " Créez une adresse Gmail gratuite, réservée à vos alertes.",
            "address",
        )
    if server and not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,250}[a-z0-9])?\.[a-z]{2,24}", server):
        raise MailboxError("Ce serveur n'a pas la bonne forme. Exemple : imap.exemple.fr", "server")
    if not (server := server or _SERVER.get(domain, "")):
        raise MailboxError(
            "Scout ne connaît pas le serveur de cette boîte. Cherchez « IMAP » dans l'aide de votre"
            " messagerie, et indiquez son nom. Exemple : imap.exemple.fr",
            "server",
        )
    return Mailbox(address=address, server=server)
