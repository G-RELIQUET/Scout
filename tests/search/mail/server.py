"""A mailbox that answers on this computer, ciphered like a real one.

It knows the few commands that Scout has the right to send, keeps all those that it receives, and
says anything else instead of the usual when told to: see ``Server.answers``.
"""

import base64
import re
import socket
import ssl
import textwrap
import threading
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Self

from scout.core.mailbox import Mailbox

# For 127.0.0.1 until 2120. They were made for these tests and open nothing. Kept without the
# lines that name them: some tools would take the second for a secret that got away.
CERTIFICATE = """
MIIBojCCAUegAwIBAgIUBYUkRlaaJ+0wOabhCDRMl1XTSI0wCgYIKoZIzj0EAwIwJTEjMCEGA1UEAwwaU2NvdXQgdG
VzdHMsIHdvcnRoIG5vdGhpbmcwIBcNMjAwMTAxMDAwMDAwWhgPMjEyMDAxMDEwMDAwMDBaMCUxIzAhBgNVBAMMGlNj
b3V0IHRlc3RzLCB3b3J0aCBub3RoaW5nMFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEkffN6c5bgv4Z5pjvur5dYg
O4ZS6fqB8+/fAN8KNX7Lvh1f7VqdK/ha0tyCrbIT9BioIpkfKySe6/E3aaj5HOv6NTMFEwDwYDVR0RBAgwBocEfwAA
ATAPBgNVHRMBAf8EBTADAQH/MA4GA1UdDwEB/wQEAwIChDAdBgNVHQ4EFgQULFpd8xq6Cmc6lx4Da24G9jkE4rswCg
YIKoZIzj0EAwIDSQAwRgIhAOHlg3rWE/8YI8vH4xAQsDuzVcpie1gHO27yUSzQT+lfAiEAndUoI1AKiV/YRFR/oiep
1/AnCHrNeyD9+SViYoszu1w=
"""
KEY = """
MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgP9R3Gn2IPOu03CzIrScd6JtvIpJn/qMo+0L2qlmizy
uhRANCAASR983pzluC/hnmmO+6vl1iA7hlLp+oHz798A3wo1fsu+HV/tWp0r+FrS3IKtshP0GKgimR8rJJ7r8TdpqP
kc6/
"""

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
SEARCH = re.compile(r"UID SEARCH SINCE (\d{1,2})-([A-Z][a-z]{2})-(\d{4})")
FETCH = re.compile(
    r"UID FETCH (\d+(?:,\d+)*) \(UID INTERNALDATE RFC822\.SIZE"
    r" BODY\.PEEK\[(HEADER\.FIELDS \(FROM\))?\](?:<0\.(\d+)>)?\)"
)
HARMLESS = re.compile(
    r'CAPABILITY|LOGIN "[^\r\n]*"|AUTHENTICATE PLAIN [\w+/=]+|EXAMINE "[^"]*"|LOGOUT'
    rf"|{SEARCH.pattern}|{FETCH.pattern}"
)
"""All that Scout may ever send. None of it changes anything in a mailbox."""

HANGS_UP = None
SAYS_NOTHING = ()


@dataclass(kw_only=True)
class Mail:
    raw: bytes
    received_at: datetime


class Server:
    """One client at a time, from ``with`` to the end of it."""

    def __init__(self, folder: Path) -> None:
        self.address, self.password = "mes.alertes@exemple.fr", "abcd efgh"
        self.capabilities = "IMAP4rev1 AUTH=PLAIN SASL-IR"
        self.validity = 7
        self.mails: dict[int, Mail] = {}
        self.about_first = True  # what it says of a message comes before its content, or after
        self.can_cut = True  # it can give the first bytes of something, and not only the whole
        self.received: list[str] = []
        self.left_open = 0
        self.answers: dict[str, Iterable[bytes | None]] = {}
        """By command, and "" for its first word. Sent as they are, one after another."""

        self.certificate, key = folder / "certificate.pem", folder / "key.pem"
        self.certificate.write_text(_pem("CERTIFICATE", CERTIFICATE), encoding="ascii")
        key.write_text(_pem("PRIVATE KEY", KEY), encoding="ascii")
        self._context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._context.load_cert_chain(self.certificate, key)
        self._listener = socket.create_server(("127.0.0.1", 0))
        self._thread = threading.Thread(target=self._listen, daemon=True)
        self._is_over = False

    def mailbox(self, *, server: str = "127.0.0.1", folder: str = "INBOX") -> Mailbox:
        port = self._listener.getsockname()[1]
        return Mailbox(address=self.address, server=server, port=port, folder=folder)

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._is_over = True
        socket.create_connection(self._listener.getsockname()).close()  # it waits for someone
        self._thread.join()
        self._listener.close()

    def _listen(self) -> None:
        while True:
            client, _ = self._listener.accept()
            with client:
                if self._is_over:
                    return
                client.settimeout(10)
                try:
                    with self._context.wrap_socket(client, server_side=True) as ciphered:
                        self._talk(ciphered)
                except TimeoutError:
                    self.left_open += 1
                except OSError:  # it left in the middle of a word, or doesn't trust this one
                    pass

    def _talk(self, client: ssl.SSLSocket) -> None:
        """Until the client has hung up, which it has to do in the end."""
        with client.makefile("rb") as lines:
            if not self._say(client, "", ""):
                lines.read()
                return
            for line in lines:
                tag, _, command = line.decode().removesuffix("\r\n").partition(" ")
                self.received.append(command)
                if not self._say(client, command, tag):
                    lines.read()
                    return

    def _say(self, client: ssl.SSLSocket, command: str, tag: str) -> bool:
        """False once it has hung up."""
        name = " ".join(command.split(" ")[: 2 if command.startswith("UID ") else 1])
        for piece in self.answers.get(name, self._usual(name, command)):
            if piece is HANGS_UP:
                client.shutdown(socket.SHUT_WR)
                return False
            client.sendall(piece.replace(b"{tag}", tag.encode()))
        return True

    def _usual(self, name: str, command: str) -> Iterator[bytes]:
        done = b"{tag} OK done\r\n"
        if not name:
            yield b"* OK hello\r\n"
        elif name == "CAPABILITY":
            yield b"* CAPABILITY %b\r\n" % self.capabilities.encode() + done
        elif name in ("LOGIN", "AUTHENTICATE"):
            known = self._known(command) == (self.address, self.password)
            yield done if known else b"{tag} NO [AUTHENTICATIONFAILED] Invalid credentials\r\n"
        elif command == 'EXAMINE "INBOX"':
            yield b"* FLAGS (\\Seen)\r\n* %d EXISTS\r\n* 0 RECENT\r\n" % len(self.mails)
            yield b"* OK [UIDVALIDITY %d] UIDs valid\r\n{tag} OK [READ-ONLY] ok\r\n" % self.validity
        elif name == "EXAMINE":
            yield b"{tag} NO [NONEXISTENT] Unknown Mailbox\r\n"
        elif found := SEARCH.fullmatch(command):
            yield self._search(*found.groups()) + done
        elif (found := FETCH.fullmatch(command)) and (self.can_cut or not found[3]):
            yield from self._fetch(*found.groups())
            yield done
        elif name == "LOGOUT":
            yield b"* BYE bye\r\n" + done
        else:
            yield b"{tag} BAD what?\r\n"

    def _known(self, command: str) -> tuple[str, ...]:
        """The address and the password, as a server understands them."""
        if command.startswith("AUTHENTICATE PLAIN "):
            _, address, password = base64.b64decode(command.split()[2]).decode().split("\0")
            return address, password
        words = re.findall(r'"((?:[^"\\]|\\.)*)"', command)
        return tuple(re.sub(r"\\(.)", r"\1", word) for word in words)

    def _search(self, day: str, month: str, year: str) -> bytes:
        since = (int(year), MONTHS.index(month) + 1, int(day))
        found = [uid for uid, one in self.mails.items() if one.received_at.timetuple()[:3] >= since]
        return b" ".join([b"* SEARCH", *(b"%d" % uid for uid in found)]) + b"\r\n"

    def _fetch(self, uids: str, section: str | None, most: str | None) -> Iterator[bytes]:
        for number, (uid, mail) in enumerate(self.mails.items(), 1):
            if str(uid) not in uids.split(","):
                continue
            raw = _senders(mail.raw) if section else mail.raw
            raw = raw[: int(most)] if most else raw
            start = b"<0>" if most else b""
            content = b"BODY[%b]%b {%d}\r\n" % ((section or "").encode(), start, len(raw)) + raw
            received_at, size = _told(mail.received_at), len(mail.raw)
            about = f'UID {uid} INTERNALDATE "{received_at}" RFC822.SIZE {size}'
            told = [about.encode(), content][:: 1 if self.about_first else -1]
            yield b"* %d FETCH (%b)\r\n" % (number, b" ".join(told))


def _pem(name: str, content: str) -> str:
    lines = "\n".join(textwrap.wrap("".join(content.split()), 64))
    return f"-----BEGIN {name}-----\n{lines}\n-----END {name}-----\n"


def _senders(raw: bytes) -> bytes:
    head = raw.partition(b"\r\n\r\n")[0] + b"\r\n"
    return b"".join(re.findall(rb"(?im)^from:.*\n(?:[ \t].*\n)*", head)) + b"\r\n"


def _told(moment: datetime) -> str:
    return f"{moment.day:2}-{MONTHS[moment.month - 1]}-{moment:%Y %H:%M:%S %z}"
