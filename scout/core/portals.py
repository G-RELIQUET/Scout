"""The big sites whose pages Scout never opens: their names, and how to know their listings.

What they publish comes by the alerts that they send, by the extension or by hand. The sites whose
conditions forbid even that are here too. ``scout.search.closed`` keeps the door shut on them all.
"""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from scout.core.addresses import is_on_a_site
from scout.core.listing import Seller

_ANY = re.compile(r"(?=.*[0-9]{6})(?P<number>[\w-]+)", re.ASCII)
"""For a site whose addresses nobody has described: a last piece that holds a number. Five figures
are those of a town: « immobilier-vente-maison-pau-64000 »."""
_LONGEST = 120  # letters in the last piece. An alert is a stranger's: nothing in it is trusted


@dataclass(frozen=True, slots=True, kw_only=True)
class Portal:
    key: str  # "leboncoin", also the ``source`` of its listings
    label: str  # "Leboncoin"
    host: str  # "leboncoin.fr", with all that is under it
    first: frozenset[str] = frozenset()  # how the path of a listing begins. Empty: anyhow
    last: re.Pattern[str] = _ANY  # how it ends, with its ``number``: its name on this site
    seller: Seller | None = None  # who sells there, when its conditions leave no doubt
    refusal: str | None = None
    """French: why its conditions let no page of it be sent. Its alerts are still read."""

    def owns(self, url: str) -> bool:
        """Whether this address leads to this site. As a browser reads it, and not only as it
        looks: « https://autre.example\\@www.leboncoin.fr/ » leads to « autre.example ».
        """
        try:
            parts = urlsplit(url)
            host = parts.hostname
        except ValueError:
            return False
        return bool(
            parts.scheme in ("http", "https")
            and host
            and is_under(host, self.host)
            and is_on_a_site(f"https://{parts.netloc}")
        )

    def number(self, url: str) -> str | None:
        """What this site calls the listing that this address leads to. None: to no listing.

        The same by an alert and by the extension, whatever follows « ? » or « # ».
        """
        if not self.owns(url):
            return None
        pieces = urlsplit(url).path.strip("/").split("/")
        if self.first and pieces[0] not in self.first:
            return None
        name = pieces[-1].removesuffix(".html").removesuffix(".htm")
        found = self.last.fullmatch(name) if len(name) <= _LONGEST else None
        return found["number"] if found else None

    def address(self, url: str) -> str:
        """That of a listing without what follows « ? » or « # »: it counts the clicks, and may
        tell the site who clicks. Any other address, as it is: it may lead nowhere without that."""
        if self.number(url) is None:
            return url
        scheme, host, path, _, _ = urlsplit(url)
        return urlunsplit((scheme, host, path, "", ""))


PORTALS = (
    Portal(
        key="leboncoin",
        label="Leboncoin",
        host="leboncoin.fr",
        first=frozenset({"ad", "vi", "ventes_immobilieres"}),
        last=re.compile(r"(?P<number>[0-9]{6,12})", re.ASCII),
    ),
    Portal(
        key="seloger",
        label="SeLoger",
        host="seloger.com",
        first=frozenset({"annonce", "annonces"}),
        last=re.compile(r"(?P<number>[0-9]{6,12}|[0-9A-Z]{10,16})", re.ASCII),
    ),
    Portal(
        key="pap",
        label="PAP",
        host="pap.fr",
        first=frozenset({"annonces"}),
        last=re.compile(r"(?:[\w-]*-)?(?P<number>r[0-9]{6,12})", re.ASCII),  # « /-r400000001 »
        seller=Seller.PRIVATE,  # its conditions let no agency publish anything there
    ),
    Portal(
        key="bienici",
        label="Bien’ici",
        host="bienici.com",
        first=frozenset({"annonce"}),
        last=re.compile(r"(?P<number>[\w.-]{5,})", re.ASCII),
    ),
    Portal(key="logic-immo", label="Logic-Immo", host="logic-immo.com"),
    Portal(key="figaro", label="Figaro Immobilier", host="lefigaro.fr"),
    Portal(key="ouestfrance-immo", label="Ouest-France Immo", host="ouestfrance-immo.com"),
    Portal(key="paruvendu", label="ParuVendu", host="paruvendu.fr"),
)
"""The first four are those whose alerts Scout was made for. The shapes of their addresses come
from what search engines show of them, in December 2026: Scout has opened none."""

BY_KEY = {portal.key: portal for portal in PORTALS}
ALERTING = PORTALS[:4]

WITHOUT_CONSENT = frozenset(
    {
        "fnaim.fr",
        "guy-hoquet.com",
        "human-immobilier.fr",
        "laforet.com",
        "lesiteimmo.com",
        "procivis.fr",
        "sextantfrance.fr",
        "squarehabitat.fr",
        "superimmo.com",
    }
)
"""Their conditions forbid robots or extraction. One that agrees leaves this list."""

_NO_COPY = "Les conditions de ce site interdisent de copier ses annonces. Scout n'en garde rien."

_MAILBOXES = frozenset(
    {
        "fastmail.com",
        "gmx.com",
        "gmx.fr",
        "gmx.net",
        "icloud.com",
        "imp.free.fr",
        "laposte.net",
        "mailo.com",
        "messages.google.com",
        "messenger.com",
        "tuta.com",
        "web.whatsapp.com",
    }
)
"""Where people read what others write to them. An alert is best opened there, then followed to
its site."""
_OF_A_MAILBOX = re.compile(
    r"(?:(?:web|e-?)?mail(?:box)?|messagerie|outlook|owa|roundcube|zimbra)(?:-?[0-9]{1,3}[a-z]?)?",
    re.ASCII,
)
"""One of the words of its name: « mail.google.com », « webmail-2.entreprise.example »."""

_IN_A_MAILBOX = (
    "Scout ne lit pas vos messages par ce bouton. Ouvrez l'annonce sur son site, puis recommencez."
    " Pour recevoir les alertes toutes seules, branchez une boîte dans « Sources »."
)

PASTED = "paste"
"""The ``source`` of a text that the user pastes without saying where it comes from."""


def has_one_seller(source: str) -> bool:
    """Whether the listings under this ``source`` come from one agency or one network, that hardly
    ever lists a home twice. On a big site, several agencies may sell the same one."""
    return source not in BY_KEY and source != PASTED


def portal_of(host: str) -> Portal | None:
    """The one that this host belongs to: « www.leboncoin.fr », « click.email.leboncoin.fr »."""
    return next((portal for portal in PORTALS if is_under(host, portal.host)), None)


def why_not(host: str, closed: Iterable[str] = ()) -> str | None:
    """French: why nothing of this site may be kept, not even the page that the user is looking
    at. None: it may be.

    ``closed``: the agencies that forbid it too, see ``Agencies.closed``.
    """
    if (portal := portal_of(host)) is not None:
        return portal.refusal
    if _is_a_mailbox(host):
        return _IN_A_MAILBOX
    return _NO_COPY if any(is_under(host, name) for name in (*WITHOUT_CONSENT, *closed)) else None


def _is_a_mailbox(host: str) -> bool:
    *words, _ = host.lower().rstrip(".").split(".")
    return any(_OF_A_MAILBOX.fullmatch(word) for word in words) or any(
        is_under(host, name) for name in _MAILBOXES
    )


def is_under(host: str, name: str) -> bool:
    """Whether « nantes.laforet.com » is « laforet.com » or under it. Not « notlaforet.com »."""
    return name in _names(host)


def _names(host: str) -> Iterator[str]:
    parts = host.lower().rstrip(".").split(".")
    return (".".join(parts[first:]) for first in range(len(parts)))
