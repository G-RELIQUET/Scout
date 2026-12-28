"""The mailbox itself, by IMAP. Nothing else in Scout speaks to it."""

import base64
import binascii
import imaplib
import logging
import quopri
import re
import ssl
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from email.errors import HeaderParseError
from email.header import decode_header
from email.utils import parsedate_to_datetime
from functools import partial
from typing import Any

import truststore

from scout.core.errors import TRIES_AGAIN, MailboxRefusedError, MailboxUnreachableError
from scout.core.mailbox import Mailbox
from scout.search.mail.base import LARGEST, Envelope, Folder, Message

log = logging.getLogger(__name__)

PATIENCE = 15.0
"""Seconds to wait for each answer of the server."""

_GOODBYE = 2.0  # seconds too: nothing is lost when it isn't heard
_SLOWEST = 50_000
"""Bytes a second. A large message is given the time that it takes on such a line."""
_ROOM = 4_000_000  # bytes. No answer to Scout is that long
_ENOUGH = 2_000
"""Letters that Scout looks at, of a header or of a refusal. Some headers are made to be slow."""
_MOST_PARTS = 100  # of a message. An alert has two or three, one inside another

_RETYPE = "puis saisissez à nouveau le mot de passe dans Scout."
_INVISIBLE = (
    "L'adresse ou le mot de passe contient un caractère invisible, sans doute pris en copiant."
    " Tapez-les dans Scout au lieu de les coller."
)
_NO_ACCENT = (
    "Cette messagerie n'accepte pas d'un programme un mot de passe avec un accent ou un signe"
    " spécial. Changez-le, ou créez un « mot de passe d'application » dans ses réglages, puis"
    " saisissez-le dans Scout."
)
_WRONG = (
    "Votre messagerie n'accepte pas ce mot de passe. Vérifiez-le, puis saisissez-le à nouveau dans"
    " Scout. Si c'est le bon, elle en veut peut-être un autre, créé pour les programmes : cherchez"
    " « mot de passe d'application » dans son aide."
)
_WRONG_AT = {
    "imap.gmail.com": (
        "Gmail n'accepte pas ce mot de passe. Il faut un mot de passe d'application, et non celui"
        " de votre compte Google : créez-en un sur myaccount.google.com/apppasswords, puis"
        " saisissez-le dans Scout. Si cette page est introuvable, activez d'abord la validation en"
        " deux étapes de ce compte."
    ),
    "imap.mail.yahoo.com": (
        "Yahoo n'accepte pas ce mot de passe. Il faut un mot de passe d'application, et non celui"
        " de votre compte : créez-en un sur login.yahoo.com/account/security, sous « Connexions"
        " externes », puis saisissez-le dans Scout."
    ),
    "imap.mail.me.com": (
        "iCloud n'accepte pas ce mot de passe. Il faut un mot de passe pour applications, et non"
        " celui de votre compte Apple : créez-en un sur account.apple.com, sous « Connexion et"
        " sécurité », puis saisissez-le dans Scout."
    ),
    "imap.orange.fr": (
        "Orange n'accepte pas ce mot de passe. Vérifiez-le, autorisez les « Protocoles POP ou"
        " IMAP » dans les réglages de cette boîte, sous « Sécurité », puis saisissez-le à nouveau"
        " dans Scout. Si cela ne suffit pas, créez un mot de passe pour Scout sur"
        " espace-client.orange.fr/compte/securite : vos autres logiciels de messagerie devront"
        " alors s'en servir aussi."
    ),
    "imap.laposte.net": (
        "La Poste n'accepte pas ce mot de passe. Vérifiez-le, et saisissez dans Scout l'adresse"
        " principale de cette boîte, pas un alias. Une adresse « temporaire » ne peut pas être lue"
        " par un programme."
    ),
    "imap.gmx.com": (
        "GMX n'accepte pas cette connexion. Dans les paramètres de cette boîte, activez les"
        " « Fonctions POP3/IMAP ». Créez ensuite un mot de passe pour Scout sous « Options de"
        " sécurité », puis saisissez-le dans Scout."
    ),
}
_TURNED_OFF = (
    "Votre messagerie ne laisse pas encore un programme lire cette boîte. Activez « IMAP » dans"
    f" ses paramètres, {_RETYPE}"
)
_VISIT = (
    "Votre messagerie veut d'abord vérifier que c'est bien vous. Ouvrez cette boîte dans votre"
    f" navigateur et répondez à ce qu'elle demande, {_RETYPE}"
)
_NO_FOLDER = f"Cette boîte n'a pas de dossier « {{}} ». Créez-le, {_RETYPE}"
_NOT_ITSELF = (
    "Scout n'a pas pu vérifier que c'est bien votre messagerie qui répond, et ne lui a rien envoyé."
    " Un Wi-Fi public, un antivirus ou un ordinateur mal réglé à l'heure en est souvent la cause."
    f" {TRIES_AGAIN}"
)
_OUT_OF_REACH = (
    "Scout n'a pas pu joindre {}. Vérifiez votre connexion Internet, et ce nom si vous l'avez saisi"
    f" vous-même. {TRIES_AGAIN}"
)
_NOT_NOW = (
    "Votre messagerie ne peut pas répondre pour l'instant : une panne, ou trop de programmes"
    f" connectés à la fois. {TRIES_AGAIN} Si ce message reste, ouvrez cette boîte dans votre"
    " navigateur."
)

_MEANINGS = tuple(
    (re.compile(words, re.IGNORECASE), phrase)
    for words, phrase in (
        (r"\[(?:UNAVAILABLE|LIMIT|OVERQUOTA|INUSE|SERVERBUG)\b", None),
        (r"\bweb ?(?:browser|login)\b", _VISIT),
        (r"\bnot (?:enabled|activated|allowed) for imap\b", _TURNED_OFF),
        (r"\bimap\b[\w ]{0,40}\b(?:disabled|not (?:enabled|activated|allowed))\b", _TURNED_OFF),
        (r"\[(?:AUTHENTICATIONFAILED|AUTHORIZATIONFAILED|EXPIRED)\b", _WRONG),
        (r"password|credential", _WRONG),
        (r"too many|trop de|tempora|\blater\b|plus tard|bandwidth|rate limit|throttl", None),
        (r"\binternal\b|unavailable|indisponible|maintenance|\bbusy\b", None),
        (r"\b(?:locked|blocked|disabled|suspended)\b", _VISIT),
    )
)
"""What a server says when it says no, and what the user has to do. None: only to wait. The first
that is found counts: « too many wrong passwords, try again later » is about the password."""

_TROUBLE = (imaplib.IMAP4.error, OSError, ValueError)
"""What ``imaplib`` raises when the server is silent, gone, or makes no sense."""

_FROM = re.compile(
    r"""(?: (?: [^<>"()\\,;:]* | [^<>"()\\@]* ) (<) [ ]? )?  # a name, never several addresses
    ( [^\s<>"()\\,;:@]{1,64} @ [a-z0-9-]{1,63} (?: \.[a-z0-9-]{1,63} ){1,9} )
    [ ]? (?(1) > )""",
    re.IGNORECASE | re.VERBOSE,
)
_QUOTED_OR_COMMENT = re.compile(r'"(?:[^"\\]|\\.)*"|\([^()]*\)')
_BOUNDARY = re.compile(r'\bboundary ?= ?(?:"([^"]{1,200})"|([^\s;"]{1,200}))', re.IGNORECASE)
_CHARSET = re.compile(r'\bcharset ?= ?"?([\w.:-]{1,40})', re.IGNORECASE)


def open_folder(mailbox: Mailbox, password: str) -> Folder:
    """Sign in, and open the folder of the alerts for reading only.

    - Ciphered from the first byte, the certificate of the server checked.
    - ``EXAMINE``, never ``SELECT``: the server itself then refuses to change anything. Bodies
      are asked for with ``BODY.PEEK``: a message stays unread for the user.
    - Of a message that no big site has sent, only what ``Envelope`` holds is ever asked for.
    - The password is in no message of an error, nor in the log.

    ``MailboxRefusedError``, in French, says what to do: a password for applications is needed
    (Gmail, Yahoo, iCloud), IMAP is turned off, the folder doesn't exist.
    ``MailboxUnreachableError`` when the server gives no answer, or not one that Scout understands.
    """
    # A new line in one of them would add a command.
    if not f"{mailbox.address}{mailbox.folder}{password}".isprintable():
        raise MailboxRefusedError(_INVISIBLE)
    connection = _connect(mailbox)
    try:
        _sign_in(connection, mailbox, password)
        return _ReadOnly(connection, _examine(connection, mailbox))
    except BaseException:
        _leave(connection)
        raise


def _trust() -> ssl.SSLContext:
    """The certificates that the computer itself trusts, as ``httpx2`` does for the sites. Python
    alone misses some on a new Windows, which fetches them the first time they are needed."""
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


class _Connection(imaplib.IMAP4_SSL):
    """Ciphered, to a server that has proved its name. An answer that drags on is cut, and so is
    one without an end.

    ``imaplib`` alone waits anew for each piece: a byte every ten seconds would hold it for days.
    """

    def __init__(self, mailbox: Mailbox) -> None:
        self.patience = PATIENCE
        self._unread = bytearray()
        server, port = mailbox.server, mailbox.port
        super().__init__(server, port, ssl_context=_trust(), timeout=PATIENCE)

    def open(self, *where: Any) -> None:
        super().open(*where)
        self._start_waiting()

    def send(self, data: bytes) -> None:
        self._start_waiting()
        super().send(data)

    def readline(self) -> bytes:
        while (end := self._unread.find(b"\n")) < 0:
            self._receive()
        return self._take(end + 1)

    def read(self, size: int) -> bytes:
        if size > _ROOM:
            raise self.abort("more than what was asked for")
        self._until += size / _SLOWEST
        while len(self._unread) < size:
            self._receive()
        return self._take(size)

    def _start_waiting(self) -> None:
        self._until, self._room = time.monotonic() + self.patience, _ROOM
        self.sock.settimeout(self.patience)

    def _receive(self) -> None:
        if time.monotonic() > self._until:
            raise TimeoutError("an answer that drags on")
        piece = self.sock.recv(65_536)
        self._room -= len(piece)
        if not piece or self._room < 0:
            raise self.abort("an answer that is cut, or that has no end")
        self._unread += piece

    def _take(self, size: int) -> bytes:
        taken = bytes(self._unread[:size])
        del self._unread[:size]
        return taken


def _connect(mailbox: Mailbox) -> _Connection:
    try:
        return _Connection(mailbox)
    except ssl.SSLCertVerificationError as error:
        log.warning("the server of the mailbox can't be trusted: %s", error)
        problem = _NOT_ITSELF
    except imaplib.IMAP4.error as error:  # « * BYE Too many connections »
        log.info("the server of the mailbox lets nobody in: %s", type(error).__name__)
        problem = _NOT_NOW
    except (OSError, ValueError) as error:  # ValueError: « imap..fr », which can't be a name
        log.info("the server of the mailbox can't be reached: %r", error)
        problem = _OUT_OF_REACH.format(mailbox.server)
    raise MailboxUnreachableError(problem)


def _sign_in(connection: _Connection, mailbox: Mailbox, password: str) -> None:
    if f"{mailbox.address}{password}".isascii():
        command = ("LOGIN", _quoted(mailbox.address), _quoted(password))
    elif {"AUTH=PLAIN", "SASL-IR"} <= set(connection.capabilities):
        both = f"\0{mailbox.address}\0{password}".encode()
        command = ("AUTHENTICATE", "PLAIN", base64.b64encode(both))
    else:
        raise MailboxRefusedError(_NO_ACCENT)
    refusal = _refusal(connection, partial(connection.xatom, *command), otherwise=_WRONG)
    if refusal == _WRONG:
        refusal = _WRONG_AT.get(mailbox.server, _WRONG)
    if refusal:
        raise MailboxRefusedError(refusal)
    connection.state = "AUTH"


def _examine(connection: _Connection, mailbox: Mailbox) -> int:
    """Its number, that changes when those of the messages start again."""
    folder = mailbox.folder
    absent = None if folder == "INBOX" else _NO_FOLDER.format(folder)  # every mailbox has INBOX
    examine = partial(connection.select, _quoted(folder), readonly=True)
    if refusal := _refusal(connection, examine, otherwise=absent):
        raise MailboxRefusedError(refusal)
    number = connection.response("UIDVALIDITY")[1][-1]
    if not number or not re.fullmatch(rb"\d{1,10}", number):
        raise MailboxUnreachableError(_NOT_NOW)
    return int(number)


def _refusal(
    connection: _Connection, ask: Callable[[], tuple[str, list[Any]]], otherwise: str | None
) -> str:
    """What the user has to do before the server says yes, "" when it does.

    A refusal is final until the user acts. A failure is tried again: ``MailboxUnreachableError``.
    One taken for the other, the alerts stop for nothing, or a wrong password is sent again and
    again until the mailbox is locked. ``otherwise``: what a « no » in unknown words means.
    """
    kind, said = "", []
    try:
        kind, said = ask()
    except imaplib.IMAP4.error as error:  # « BAD » and « BYE »
        said = [str(error).encode()]
    except (OSError, ValueError) as error:
        log.info("the mailbox doesn't answer: %s", type(error).__name__)
    if kind == "OK":
        return ""
    before = connection.untagged_responses
    words = _text([*said, *before.get("NO", ()), *before.get("BAD", ())])
    meaning = _meaning(words, otherwise if kind == "NO" else None)
    if meaning is None:
        raise MailboxUnreachableError(_NOT_NOW)
    return meaning


def _meaning(words: str, otherwise: str | None) -> str | None:
    found = (phrase for pattern, phrase in _MEANINGS if pattern.search(words, 0, _ENOUGH))
    return next(found, otherwise)


def _text(said: Iterable[Any]) -> str:
    """To look for some words in it. It may hold the password: neither shown nor logged."""
    return b" ".join(one for one in said if isinstance(one, bytes)).decode("latin-1")


def _quoted(words: str) -> bytes:
    """So that no sign in it means anything to the server."""
    return b'"%b"' % words.encode().replace(b"\\", rb"\\").replace(b'"', rb"\"")


def _leave(connection: _Connection) -> None:
    """Nothing stays open, whether the server hears it or not."""
    connection.patience = _GOODBYE
    with suppress(*_TROUBLE):
        connection.logout()
    with suppress(OSError):
        connection.shutdown()


class _ReadOnly:
    """A ``Folder``."""

    def __init__(self, connection: _Connection, validity: int) -> None:
        self.validity = validity
        self._connection = connection

    def numbers(self, after: int, since: datetime) -> list[int]:
        # The days are those of the server. « 13:* » isn't asked for: it gives the last message,
        # were it the twelfth, and may be refused in an empty folder, as a new one is.
        day = imaplib.Time2Internaldate(since - timedelta(days=1))[1:12]  # « 26-Nov-2026 »
        kind, said = self._ask("SEARCH", "SINCE", day)
        if kind != "OK":
            log.warning("the mailbox refuses to be searched")
            raise MailboxUnreachableError(_NOT_NOW)
        found = {int(number) for number in re.findall(r"\b\d{1,10}\b", _text(said))}
        return sorted(uid for uid in found if uid > after)

    def envelopes(self, uids: Sequence[int]) -> list[Envelope]:
        given = self._fetch(uids, "HEADER.FIELDS (FROM)", _ENOUGH) if uids else []
        return [envelope for envelope, _ in given]

    def message(self, uid: int) -> Message | None:
        found = self._fetch([uid], "", LARGEST)
        return _mail(*found[0]) if found else None

    def close(self) -> None:
        """Say goodbye. Never an error: there was nothing to save."""
        _leave(self._connection)

    def _fetch(self, uids: Sequence[int], section: str, most: int) -> list[tuple[Envelope, bytes]]:
        """Those that are still there, each with the first ``most`` bytes of what is asked for."""
        numbers = ",".join(map(str, uids))
        what = f"UID INTERNALDATE RFC822.SIZE BODY.PEEK[{section}]"
        kind, said = self._ask("FETCH", numbers, f"({what}<0.{most}>)")
        if kind == "BAD":  # it may only be the limit that it doesn't know. ``_ROOM`` is still there
            kind, said = self._ask("FETCH", numbers, f"({what})")
        is_gone = kind == "OK"
        if kind == "NO":  # « Some messages could not be FETCHed »: the others were
            is_gone = "EXPUNGEISSUED" in _text(said)
            said = self._connection.untagged_responses.pop("FETCH", [])
        found = {}
        for about, content in _by_message(said):
            envelope = _envelope(about, content, most)
            if envelope is not None:
                found[envelope.uid] = envelope, content
        if not found and (any(said) or not is_gone):
            log.warning("the mailbox gives nothing that Scout can read of %d messages", len(uids))
            raise MailboxUnreachableError(_NOT_NOW)
        if len(found) < len(uids):
            log.info("the mailbox gives %d of the %d messages asked for", len(found), len(uids))
        return [found[uid] for uid in uids if uid in found]

    def _ask(self, command: str, *args: str) -> tuple[str, list[Any]]:
        """« OK », « NO » or « BAD », and its words. A failure is ``MailboxUnreachableError``."""
        kind, said = "", []
        try:
            kind, said = self._connection.uid(command, *args)
        except _TROUBLE as error:
            if type(error) is imaplib.IMAP4.error:  # and none of its kinds, which end the talk
                log.info("the mailbox doesn't understand what is asked of it: %s", command)
                kind, said = "BAD", [str(error).encode()]
            else:
                log.info("the mailbox doesn't answer: %s", type(error).__name__)
        if not kind or (kind != "OK" and _meaning(_text(said), "") is None):
            raise MailboxUnreachableError(_NOT_NOW)
        return kind, said


def _by_message(said: Iterable[Any]) -> Iterator[tuple[bytes, bytes]]:
    """What the server says about each, and its content. ``imaplib`` gives them in pieces."""
    about, content = [], b""
    for piece in said:
        words, given = piece if isinstance(piece, tuple) else (piece or b"", b"")
        if about and re.match(rb"\d+ \(", words):  # the next one
            yield b" ".join(about), content
            about, content = [], b""
        about.append(words)
        content = given or content
    if about:
        yield b" ".join(about), content


def _envelope(about: bytes, content: bytes, most: int) -> Envelope | None:
    """None when something is missing: a server also says, unasked, that a message was read. Or
    when its date can't be one: this message is then lost alone."""
    uid = re.search(rb"\bUID (\d{1,10})\b", about)
    size = re.search(rb"\bRFC822\.SIZE (\d{1,15})\b", about)
    received = re.search(rb'\bINTERNALDATE "([^"]{1,40})"', about)
    if not (uid and size and received):
        return None
    try:
        sent_at = parsedate_to_datetime(received[1].decode("latin-1"))
        sent_at = sent_at.replace(tzinfo=sent_at.tzinfo or UTC).astimezone(UTC)
    except (ValueError, OverflowError):
        return None
    head, _ = _halves(content)
    return Envelope(
        uid=int(uid[1]),
        sender=_sender(head) if len(content) < most else "",  # what is cut may be another address
        sent_at=sent_at,
        size=int(size[1]),
    )


def _sender(head: bytes) -> str:
    """The address between the chevrons: a name may say anything, the address of another too."""
    values = _values(head, b"from")
    if len(values) != 1:
        return ""
    bare = _QUOTED_OR_COMMENT.sub("", values[0][:_ENOUGH]).strip()
    found = _FROM.fullmatch(bare)
    return found[2].lower() if found else ""


def _mail(envelope: Envelope, raw: bytes) -> Message:
    """As well as it can be read. Nothing that a stranger writes makes this fail, nor last."""
    head, _ = _halves(raw)
    texts = _texts(raw)
    return Message(
        envelope=envelope,
        subject=_title(_first(head, b"subject")),
        html="\n".join(texts["text/html"]),
        text="\n".join(texts["text/plain"]),
    )


def _texts(raw: bytes) -> dict[str, list[str]]:
    """What is written in it, by kind. What is attached to it is left aside.

    Not with ``email``, whose time grows with the lines times the parts that hold one another: a
    message of 300 000 bytes takes it eight seconds.
    """
    found: dict[str, list[str]] = {"text/html": [], "text/plain": []}
    waiting = [raw]
    for _ in range(_MOST_PARTS):
        if not waiting:
            break
        head, body = _halves(waiting.pop())
        about = _first(head, b"content-type") or "text/plain"
        kind = about.partition(";")[0].strip().lower()
        place = _first(head, b"content-disposition").lower()
        if kind.startswith("multipart/"):
            if boundary := _BOUNDARY.search(about):
                waiting += reversed([*_parts(body, boundary[1] or boundary[2])])
        elif kind in found and not place.startswith("attachment"):
            charset = _CHARSET.search(about)
            written = _decoded(body, _first(head, b"content-transfer-encoding"))
            found[kind].append(_letters(written, charset[1] if charset else ""))
    return found


def _halves(raw: bytes) -> tuple[bytes, bytes]:
    """The headers and the content, on each side of the first empty line."""
    empty = re.search(rb"(?:\A|\n)\r?\n", raw)
    if empty is None:
        return raw, b""
    return raw[: empty.start()], raw[empty.end() :]


def _values(head: bytes, name: bytes) -> list[str]:
    """Those of a header, each on one line, with a letter for each byte: see ``_letters``."""
    found = re.findall(rb"(?im)^%b[ \t]*:(.*(?:\n[ \t].*)*)" % name, head)
    return [b" ".join(value.split()).decode("latin-1") for value in found]


def _first(head: bytes, name: bytes) -> str:
    return next(iter(_values(head, name)), "")[:_ENOUGH]


def _parts(body: bytes, boundary: str) -> Iterator[bytes]:
    """What stands between the lines that hold the boundary. « -- » ends the last of them."""
    body = b"\n" + body
    line = rb"\n--%b(--)?[ \t]*\r?(?:\n|\Z)" % re.escape(boundary.encode("latin-1"))
    start = None
    for found in re.finditer(line, body):
        if start is not None:
            yield body[start : found.start()].removesuffix(b"\r")
        if found[1]:
            return
        start = found.end()
    if start is not None:
        yield body[start:]


def _decoded(body: bytes, encoding: str) -> bytes:
    """Damaged, it gives what can still be read."""
    encoding = encoding.lower()
    if "quoted-printable" in encoding:
        return quopri.decodestring(body)
    if "base64" not in encoding:
        return body
    runs = re.findall(rb"[^=]{2,}", re.sub(rb"[^A-Za-z0-9+/=]+", b"", body))
    # A letter alone at the end of four stands for less than a byte.
    whole = (run[: len(run) - (len(run) % 4 == 1)] for run in runs)
    return b"".join(binascii.a2b_base64(run + b"==") for run in whole)


def _letters(raw: bytes, charset: str) -> str:
    """Its own bytes tell more than the alphabet that it names, often a wrong one."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        if b"\xc3" in raw:  # most accents start with it in UTF-8, and no French word holds « Ã »
            return raw.decode("utf-8-sig", errors="replace")
        with_euro = charset.lower() in ("iso-8859-15", "latin-9", "latin9")
        return raw.decode("iso-8859-15" if with_euro else "cp1252", errors="replace")


def _title(value: str) -> str:
    try:
        pieces = decode_header(value)
    except HeaderParseError:
        pieces = [(value, None)]
    letters = (
        _letters(piece.encode("latin-1") if isinstance(piece, str) else piece, charset or "")
        for piece, charset in pieces
    )
    return " ".join("".join(letters).split())
