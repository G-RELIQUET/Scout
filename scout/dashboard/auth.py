"""Who may use the dashboard: the person at this computer, and nobody else.

It only listens on ``127.0.0.1``. That is not enough: any page open in the browser, and
any program of any user of this computer, can knock at that address too.
"""

import asyncio
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import mkstemp
from typing import Any, Self

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocketClose

from scout.core.clock import Clock
from scout.core.codec import from_plain, to_plain
from scout.core.errors import StoreError
from scout.dashboard.schemas import Problem

TICKET_LASTS = timedelta(minutes=5)
MAX_BODY = 1_000_000  # bytes
MAX_PAGE = 5_000_000  # bytes, for a page that the extension sends
PATIENCE = 30  # seconds. It all comes from this computer

_DRIFT = timedelta(seconds=5)  # a clock may be set right between two readings


class Keys:
    """The key of the dashboard, and the tickets that give it to a browser.

    The key is random, 256 bits. The pages keep it in ``localStorage`` and send it with
    each request to the API, as « Authorization: Bearer … ». Not in a cookie: a browser
    sends those to every program that listens on this computer, whatever its port.

    It never appears in an address, where histories and logs would keep it. An address
    carries a ticket instead: good once, for ``TICKET_LASTS``. A ticket is signed with
    the key, so that ``scout dashboard`` can write one without asking the server.
    """

    def __init__(self, key: str, clock: Clock) -> None:
        self._key = key
        self._clock = clock
        self._since = clock.now().replace(microsecond=0)
        self._used: set[str] = set()  # nothing leaves it: one short text per visit
        self._lock = threading.Lock()

    @classmethod
    def load(cls, file: Path, clock: Clock) -> Self:
        """The key of this file, or a new one written there.

        Kept across restarts, so that an open page goes on working. The file is readable
        by the user only (0600, not on Windows), and never half written. Damaged, or
        readable by others: replaced. ``StoreError`` when the disk refuses.

        Only for the server to be, which holds ``Home.dashboard_lock``: two at once would
        write two keys. The port of the last one goes: another program may have it now.
        """
        kept = _read(file)
        keys = cls(kept.key if kept else secrets.token_urlsafe(32), clock)
        keys.save(file)
        return keys

    def save(self, file: Path, port: int | None = None) -> None:
        """With the port of the server once it has one, for ``of_server`` to find."""
        try:
            handle, name = mkstemp(dir=file.parent, prefix=f"{file.name}.")  # 0600 from the start
            draft = Path(name)
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as opened:
                    json.dump(to_plain(_Kept(self._key, port)), opened)
                _in_turn(lambda: draft.replace(file))
            finally:
                draft.unlink(missing_ok=True)
        except OSError as error:
            raise _unusable(file) from error

    @classmethod
    def of_server(cls, file: Path, clock: Clock) -> tuple[Self, int] | None:
        """The keys and the port of the server that runs. None as long as it has no port."""
        kept = _read(file)
        return (cls(kept.key, clock), kept.port) if kept and kept.port else None

    def ticket(self) -> str:
        """Safe in an address, and different each time."""
        words = f"{int(self._clock.now().timestamp())}.{secrets.token_hex(16)}"
        return f"{words}.{self._sign(words)}"

    def redeem(self, ticket: str) -> str | None:
        """The key, the first time that a good ticket is shown. None in any other case."""
        words, _, signature = ticket.rpartition(".")
        if not _same(signature, self._sign(words)):
            return None
        written = datetime.fromtimestamp(int(words.partition(".")[0]), UTC)
        now = self._clock.now()
        if not written - _DRIFT <= now <= written + TICKET_LASTS:
            return None
        if written < self._since <= now:  # used before a restart, for all we know
            return None
        with self._lock:
            if ticket in self._used:
                return None
            self._used.add(ticket)
        return self._key

    def fits(self, key: str) -> bool:
        """Compared in constant time."""
        return _same(key, self._key)

    def _sign(self, words: str) -> str:
        return hmac.new(_bytes(self._key), _bytes(words), "sha256").hexdigest()


@dataclass(frozen=True, slots=True)
class _Kept:
    """What the file holds."""

    key: str
    port: int | None = None

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[\w-]{43}", self.key, re.ASCII):  # an empty one, anybody can guess
            raise ValueError("not a key")


def _read(file: Path) -> _Kept | None:
    """None when it is missing, damaged, or readable by others: they may know the key."""
    try:
        with _in_turn(lambda: file.open("rb")) as opened:
            if sys.platform != "win32" and os.fstat(opened.fileno()).st_mode & 0o077:
                return None
            return from_plain(_Kept, json.load(opened))
    except (FileNotFoundError, ValueError):
        return None
    except OSError as error:
        raise _unusable(file) from error


def _in_turn(act: Callable[[], Any]) -> Any:
    """Windows refuses a file that another command holds. It never holds it for long."""
    for _ in range(20 if sys.platform == "win32" else 0):
        try:
            return act()
        except PermissionError:
            time.sleep(0.05)
    return act()


def _unusable(file: Path) -> StoreError:
    return StoreError(
        f"Scout ne peut pas utiliser « {file} ». Vérifiez que vous avez le droit d'écrire dans ce"
        " dossier et que le disque n'est pas plein, puis réessayez."
    )


def _same(shown: str, expected: str) -> bool:
    return hmac.compare_digest(_bytes(shown), _bytes(expected))


def _bytes(text: str) -> bytes:
    """Whatever a stranger sends, this does not fail."""
    return text.encode(errors="replace")


def is_api(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


_SENDS_A_PAGE = ("POST", "/api/pages")
_ASKS_FOR_PROOFS = ("POST", "/api/proofs")
_AN_EXTENSION = re.compile(r"chrome-extension://[a-p]{32}|moz-extension://[0-9a-f-]{36}")


_PROTECTION = {
    "Content-Security-Policy": "; ".join(
        (
            "default-src 'none'",
            "script-src 'self'",
            "style-src 'self'",
            "connect-src 'self'",
            "font-src 'self'",
            "img-src 'self' https: data:",
            "form-action 'none'",
            "base-uri 'none'",
            "frame-ancestors 'none'",
            "require-trusted-types-for 'script'",
            "trusted-types 'none'",
        )
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": (  # there is no word for « everything »
        "accelerometer=(), autoplay=(), bluetooth=(), camera=(), clipboard-read=(),"
        " clipboard-write=(), display-capture=(), encrypted-media=(), fullscreen=(), gamepad=(),"
        " geolocation=(), gyroscope=(), hid=(), identity-credentials-get=(), idle-detection=(),"
        " local-fonts=(), magnetometer=(), microphone=(), midi=(), otp-credentials=(), payment=(),"
        " picture-in-picture=(), publickey-credentials-create=(), publickey-credentials-get=(),"
        " screen-wake-lock=(), serial=(), storage-access=(), usb=(), window-management=(),"
        " xr-spatial-tracking=()"
    ),
}

WITH_A_MAP = frozenset({"/bien", "/carte"})
"""The pages where Leaflet draws. They may create one policy, that of ``atlas.js``: all the
others may create none."""

_PROTECTION_WITH_A_MAP = _PROTECTION | {
    "Content-Security-Policy": _PROTECTION["Content-Security-Policy"].replace(
        "trusted-types 'none'", "trusted-types default"
    )
}


class Gate:
    """Stands before everything else, pages and errors included.

    Lets in
    - Only requests made to ``127.0.0.1`` and this port (« Host »): a site can give its
      own name the address of this computer. « localhost » is sent to ``127.0.0.1``,
      where the browser keeps the key. Anything else: 421.
    - Under ``/api``, only with the key, else 401. Except ``POST /api/session``, which
      turns a ticket into the key.
    - Never what another site sends: 403 when « Origin » or « Sec-Fetch-Site » say so.
      A link followed from elsewhere to a page is fine: a page holds nothing private.
    - ``POST /api/pages`` from an extension of a browser and from nobody else, with a token
      that lets it do this alone: ``scout.store.captures.Browsers``. The key does not open
      it, and this token opens nothing else. ``request.state.browser`` says whose it is.
      ``POST /api/proofs``, from an extension too, needs none: it comes ahead of the token.
    - Bodies of 1 MB at most, 5 MB for such a page: 413. All there in ``PATIENCE``, else 408.

    Adds to every answer
    - ``Content-Security-Policy``: only the files of Scout, plus photos from any
      ``https`` address. No inline script nor style, no frame, no form sent anywhere, no
      ``innerHTML`` (``require-trusted-types-for 'script'``).
    - ``Referrer-Policy: no-referrer``, so that a site never learns where a visit comes
      from, ``X-Content-Type-Options``, ``Cross-Origin-Opener-Policy`` and
      ``Cross-Origin-Resource-Policy`` for the same origin, a ``Permissions-Policy`` that
      refuses everything.
    - ``Cache-Control``: ``no-store`` under ``/api``, ``no-cache`` elsewhere, so that an
      update of Scout shows at once.
    """

    def __init__(
        self, app: ASGIApp, keys: Keys, port: int, browser_of: Callable[[str], int | None]
    ) -> None:
        self._app = app
        self._keys = keys
        self._browser_of = browser_of  # from the token of its extension
        self._port = port
        self._origin = f"http://127.0.0.1:{port}"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            return await self._app(scope, receive, send)
        if scope["type"] != "http":  # nothing in Scout uses WebSocket
            return await WebSocketClose(1008)(scope, receive, send)

        cache = "no-store" if is_api(scope["path"]) else "no-cache"

        protection = _PROTECTION_WITH_A_MAP if scope["path"] in WITH_A_MAP else _PROTECTION

        async def send_protected(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(protection | {"Cache-Control": cache})
            await send(message)

        if refusal := self._refusal(scope):
            return await refusal(scope, receive, send_protected)
        most = MAX_PAGE if _asks(scope) == _SENDS_A_PAGE else MAX_BODY
        try:
            async with asyncio.timeout(PATIENCE):
                messages = await _whole_request(receive, most)
        except TimeoutError:
            refusal = _refuse(scope, 408, "Cet envoi a mis trop de temps à arriver. Réessayez.")
            return await refusal(scope, receive, send_protected)
        if messages is None:
            refusal = _refuse(
                scope, 413, f"Cet envoi est trop gros pour Scout : {most // 1_000_000} Mo au plus."
            )
            return await refusal(scope, receive, send_protected)

        async def receive_again() -> Message:
            return messages.pop(0) if messages else await receive()

        return await self._app(scope, receive_again, send_protected)

    def _refusal(self, scope: Scope) -> Response | None:
        """What to answer to a request that must not come in."""
        headers = Headers(scope=scope)
        api = is_api(scope["path"])
        host = headers.getlist("host")
        if host == [f"localhost:{self._port}"] and not api:
            path, query = scope["raw_path"].decode(), scope["query_string"].decode()
            if path.startswith("/"):  # « @evil.example » after our address would lead there
                return RedirectResponse(self._origin + path + (f"?{query}" if query else ""))
        if host != [f"127.0.0.1:{self._port}"]:
            return _refuse(scope, 421, f"Le tableau de bord est à cette adresse : {self._origin}")
        if _asks(scope) in (_SENDS_A_PAGE, _ASKS_FOR_PROOFS):
            return self._refusal_of_an_extension(scope, headers)
        if self._comes_from_a_site(headers, api):
            return _refuse(scope, 403, _FROM_ELSEWHERE)
        gives_a_ticket = _asks(scope) == ("POST", "/api/session")
        if api and not gives_a_ticket and not self._has_the_key(headers):
            return _refuse(
                scope,
                401,
                "Cette page n'est plus reliée à Scout. Dans un terminal, tapez"
                " « scout dashboard » : elle s'ouvrira à nouveau.",
            )
        return None

    def _refusal_of_an_extension(self, scope: Scope, headers: Headers) -> Response | None:
        """Browsers don't agree on what « Sec-Fetch-Site » is for an extension. None lets a site
        write « Origin » itself."""
        origins = headers.getlist("origin")
        if len(origins) != 1 or not _AN_EXTENSION.fullmatch(origins[0]):
            return _refuse(scope, 403, _FROM_ELSEWHERE)
        if _asks(scope) == _ASKS_FOR_PROOFS:
            return None
        browser = self._browser_of(_bearer(headers))
        if browser is None:
            return _refuse(
                scope,
                401,
                "Ce navigateur n'est plus relié à Scout. Ouvrez votre tableau de bord, puis"
                " cliquez de nouveau sur cette icône.",
            )
        scope.setdefault("state", {})["browser"] = browser
        return None

    def _comes_from_a_site(self, headers: Headers, api: bool) -> bool:
        if any(origin != self._origin for origin in headers.getlist("origin")):
            return True
        if all(site in ("same-origin", "none") for site in headers.getlist("sec-fetch-site")):
            return False
        link = (headers.get("sec-fetch-mode"), headers.get("sec-fetch-dest"))
        return api or link != ("navigate", "document")

    def _has_the_key(self, headers: Headers) -> bool:
        return self._keys.fits(_bearer(headers))


_FROM_ELSEWHERE = "Scout n'accepte rien qui vienne d'un autre site."


def _asks(scope: Scope) -> tuple[str, str]:
    return scope["method"], scope["path"]


def _bearer(headers: Headers) -> str:
    """What « Authorization » holds. Empty when there is none, or another kind of it."""
    scheme, _, held = ", ".join(headers.getlist("authorization")).partition(" ")
    return held if scheme == "Bearer" else ""


async def _whole_request(receive: Receive, most: int) -> list[Message] | None:
    """All that it holds, counted as it comes: its « Content-Length » may lie. None: too big.

    In one piece, for it may come one letter at a time, each in a message a hundred times bigger.
    """
    body, comes = bytearray(), True
    while comes:
        message = await receive()
        body += message.get("body", b"")
        if len(body) > most:
            return None
        comes = message.get("more_body", False)
    whole = {"type": "http.request", "body": bytes(body), "more_body": False}
    if message["type"] == "http.request":
        return [whole]
    return [whole | {"more_body": True}, message]  # nobody there any more


def _refuse(scope: Scope, code: int, sentence: str) -> Response:
    if is_api(scope["path"]):
        return JSONResponse(Problem(message=sentence).model_dump(), code)
    return PlainTextResponse(sentence, code)
