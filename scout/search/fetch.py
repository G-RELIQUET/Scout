"""Scout's only door to the web. It applies the rules of docs/sources.md to every site."""

import asyncio
import html
import json
import logging
import os
import re
import socket
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import aclosing, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from functools import partial
from hashlib import sha256
from ipaddress import IPv4Address, IPv6Address, IPv6Network, ip_address
from pathlib import Path
from typing import NoReturn

import httpx2

from scout import __version__
from scout.core.clock import Clock, to_text
from scout.core.errors import (
    DailyLimitError,
    PageClosedError,
    PageGoneError,
    SiteBrokenError,
    SiteChangedError,
    SiteRefusedError,
    SiteUnreachableError,
    SourceError,
)
from scout.core.french import bare, when
from scout.core.settings import SearchSettings
from scout.core.state import PAGES, RequestPurpose, SourceInfo
from scout.search.closed import is_closed
from scout.search.robots import Robots
from scout.search.sources.base import Fetch, Page
from scout.store import Store

log = logging.getLogger(__name__)

ROBOT = "ScoutImmo"
"""The name that ``robots.txt`` files may use to speak to Scout."""

AGENT = f"{ROBOT}/{__version__} (+https://github.com/G-RELIQUET/Scout)"

Lookup = Callable[[str], Awaitable[Sequence[str]]]
"""From the name of a host to its addresses, as « 93.184.216.34 »."""

_DAY, _WEEK, _MONTH = timedelta(days=1), timedelta(days=7), timedelta(days=30)
_MOST_REDIRECTIONS = 5
_LARGEST = {  # in bytes, once unzipped
    RequestPurpose.ROBOTS: 5_000_000,
    RequestPurpose.PAGE: 5_000_000,
    RequestPurpose.RESULTS: 5_000_000,
    RequestPurpose.LIST: 100_000_000,
}
# In seconds.
_LONGEST_DELAY = 5 * 60
_LONGEST_SILENCE = 60
_LONGEST_ANSWER = 5 * 60
_SECOND_TRY_AFTER = 60
_REFUSAL = "Ce site a demandé à Scout de ne plus le consulter."
_REPAIRS = "Ce site est fermé pour le moment et demande de revenir plus tard."


class Web:
    """Gives each site its own door. One object for the whole life of the loop.

    Who it is
    - Every request says ``AGENT``, and nothing that a browser would say. No cookie is
      kept or sent, and the settings of the system (proxies, passwords) are ignored.

    What it may open
    - Nothing at all of a big portal, nor of a network that forbids it: ``closed``. Not
      even its ``robots.txt``.
    - ``robots.txt`` is read before anything else, and again after 24 hours. It is
      obeyed for ``ROBOT``, else for ``*``. Missing (4xx other than a refusal): all is
      allowed. A failure of the site: nothing is, ``SiteUnreachableError``. What it lets be
      done with its texts goes to ``store.sources.lets``.
    - Only ``https``, and only the site itself: its host in ``SourceInfo.home``, with
      or without « www. ». Redirections are followed by hand, five at most, each one
      checked like a new address. One that leaves the site means that the page is gone,
      and one that leaves ``https`` that the site has changed.
    - Never an address of the local network: the host is looked up first, every address
      it has must be public, and the connection goes to the one that was checked.

    How fast
    - One request at a time for each site, whatever the number of callers, and at least
      ``seconds_between_requests`` from the end of one to the start of the next, or the
      ``Crawl-delay`` of ``robots.txt`` when it is longer (five minutes at most). Kept
      across a restart, thanks to ``store.requests``. Two sites never wait for each other.
    - Every request is written in ``store.requests`` before it leaves, redirections and
      ``robots.txt`` included, and completed when it ends, even cancelled.
    - ``max_pages_per_source_per_day`` pages in any 24 hours, redirections and second
      tries included. Files do not count. Pages of results take half of them at most.

    When the site says no
    - 401, 403, 407, 429 or 451, a page to sign in, or a captcha in place of the page: a
      refusal, also on ``robots.txt``. The site is paused for 24 hours, or a week when the
      last turn already ended that way (``refusals``), or longer if ``Retry-After`` asks
      for it, a month at most. ``store.sources.refused`` records it, then
      ``SiteRefusedError``. Until the pause ends, nothing leaves for that site: the same
      error comes back at once, also after a restart.
    - A page that holds a captcha for its contact form is an ordinary page.

    When it does not answer
    - No answer, or 5xx: one more try after a minute, then ``SiteUnreachableError``, or
      ``SiteBrokenError`` when the last answer was a 5xx.
    - A 5xx whose ``Retry-After`` asks for longer: after that long, five minutes at most.
      Beyond, the site is closed for repairs: nothing leaves until then, a month at most.
      ``store.sources.closed`` records it, then ``SiteRefusedError``. It is no refusal:
      ``refusals`` does not move.
    - Beyond 60 seconds without a byte, 5 minutes in all, 5 MB for a page or 100 MB for
      a file, both once unzipped: it is cut. ``SiteBrokenError`` for the last two.

    Copies of the files, in ``folder``
    - A file is asked for with ``If-None-Match`` and ``If-Modified-Since`` when its last
      answer allows it, and a 304 gives the copy back. A copy is only replaced by a
      complete download, never half written.
    - Files not asked for in 30 days are removed.

    ``transport`` and ``lookup`` replace the network and the names in tests.
    """

    def __init__(
        self,
        store: Store,
        folder: Path,
        settings: SearchSettings,
        clock: Clock,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        lookup: Lookup | None = None,
    ) -> None:
        # A transport alone, without the client around it: that one would add cookies,
        # headers and redirections of its own.
        self._transport = transport or httpx2.AsyncHTTPTransport(trust_env=False)
        self._new_door = partial(
            _Door,
            store=store,
            settings=settings,
            clock=clock,
            transport=self._transport,
            lookup=lookup or _ask_the_system,
            copies=_Copies(folder, clock),
        )
        self._doors: dict[str, _Door] = {}

    def site(self, info: SourceInfo) -> Fetch:
        """The door of this site. The same one each time, so that its pace is shared."""
        if info.key not in self._doors:
            self._doors[info.key] = self._new_door(info)
        return self._doors[info.key]

    async def close(self) -> None:
        """Close what is still open. Safe to repeat."""
        await self._transport.aclose()


@dataclass(frozen=True, slots=True)
class _Answer:
    """What came back for one request."""

    url: httpx2.URL
    status: int
    headers: httpx2.Headers
    body: bytes  # empty when the status says it all

    @property
    def leads_to(self) -> httpx2.URL | None:
        """Where a redirection sends Scout. None for any other answer."""
        if self.status in (301, 302, 303, 307, 308) and "location" in self.headers:
            with suppress(httpx2.InvalidURL):
                return self.url.join(self.headers["location"])
        return None

    @property
    def text(self) -> str:
        """In the alphabet that the answer names, or that the page names in its head."""
        head = self.body[:_HEAD].partition(b"</head")[0].decode("latin-1")
        said = _CHARSET.search(self.headers.get("content-type", ""))
        name = said or _PAGE_CHARSET.search(head)
        alphabet = _OLD_ALPHABETS.get(name[1].lower(), "utf-8-sig") if name else "utf-8-sig"
        return self.body.decode(alphabet, errors="replace")


class _Door:
    """One site, for all who ask: they wait for each other. ``Web`` says the rules."""

    def __init__(
        self,
        info: SourceInfo,
        *,
        store: Store,
        settings: SearchSettings,
        clock: Clock,
        transport: httpx2.AsyncBaseTransport,
        lookup: Lookup,
        copies: "_Copies",
    ) -> None:
        self._info = info
        self._home = httpx2.URL(info.home)
        self._site = _site_of(self._home)
        self._store = store
        self._settings = settings
        self._clock = clock
        self._transport = transport
        self._lookup = lookup
        self._copies = copies
        self._turn = asyncio.Lock()
        self._robots = Robots()
        self._robots_read_at: datetime | None = None
        self._ended_at: datetime | None = None  # the last request, to the microsecond
        self._silence = 0  # seconds since the last byte

    async def file(self, url: str) -> bytes:
        address = self._parse(url)
        async with self._turn:
            await self._get_ready()
            copy = self._copies.find(address)
            conditions = copy.conditions if copy else {}
            answer = await self._open(address, RequestPurpose.LIST, conditions)
            if copy and answer.status == 304:
                return copy.body
            self._expect_content(answer, RequestPurpose.LIST)
            self._copies.keep(address, answer)
            return answer.body

    async def page(self, url: str) -> Page:
        return await self._read_as(url, RequestPurpose.PAGE)

    async def results(self, url: str) -> Page:
        return await self._read_as(url, RequestPurpose.RESULTS)

    async def _read_as(self, url: str, purpose: RequestPurpose) -> Page:
        address = self._parse(url)
        async with self._turn:
            await self._get_ready()
            answer = await self._open(address, purpose)
        self._expect_content(answer, purpose)
        return Page(str(answer.url), answer.text)

    def pages_left(self) -> int:
        opened = self._store.requests.pages_in_a_day(self._info.key, self._clock.now())
        return max(self._settings.max_pages_per_source_per_day - opened, 0)

    def results_left(self) -> int:
        opened = self._store.requests.pages_in_a_day(
            self._info.key, self._clock.now(), [RequestPurpose.RESULTS]
        )
        half = (self._settings.max_pages_per_source_per_day + 1) // 2
        return min(max(half - opened, 0), self.pages_left())

    async def _get_ready(self) -> None:
        """Nothing leaves during a pause, and nothing else before ``robots.txt`` is read."""
        state = self._store.sources.get(self._info.key)
        if state is None:
            raise ValueError(f"{self._info.key} is not registered: no pause could be kept")
        now = self._clock.now()
        if state.paused_until and now < state.paused_until:
            raise self._left_alone(state.problem or _REFUSAL, state.paused_until)
        if not (self._robots_read_at and timedelta() <= now - self._robots_read_at < _DAY):
            self._robots = await self._read_robots()
            self._robots_read_at = now
            self._store.sources.lets(self._info.key, self._robots.texts)

    async def _read_robots(self) -> Robots:
        answer = await self._open(self._home.join("/robots.txt"), RequestPurpose.ROBOTS)
        if 400 <= answer.status < 500:
            return Robots()  # no such file: all is allowed
        self._expect_content(answer, RequestPurpose.ROBOTS)
        return Robots.read(answer.text, ROBOT)

    async def _open(
        self,
        address: httpx2.URL,
        purpose: RequestPurpose,
        conditions: Mapping[str, str] | None = None,
    ) -> _Answer:
        """What is there, or where the site leads from there."""
        for _ in range(1 + _MOST_REDIRECTIONS):
            self._check(address, purpose)
            answer = await self._ask(address, purpose, conditions or {})
            target = answer.leads_to
            if target is None:
                return answer
            address = target
            if _leads_to_a_barrier(address):
                raise self._refused(answer)
            if _site_of(address) != self._site:
                raise self._gone(purpose)
            if purpose in PAGES and not self._robots.allows(str(address)):
                raise self._gone(purpose)  # « /bien-indisponible », closed to robots
        raise self._changed("more redirections than Scout follows")

    def _parse(self, url: str) -> httpx2.URL:
        try:
            return httpx2.URL(url)
        except (httpx2.InvalidURL, ValueError):
            raise self._changed("an address that is not one") from None

    def _check(self, address: httpx2.URL, purpose: RequestPurpose) -> None:
        """Only this site, only over https, and only what its ``robots.txt`` leaves open."""
        if is_closed(self._site):
            raise PageClosedError(
                "Ce site n'accepte pas les programmes comme Scout, qui ne l'ouvre jamais."
            )
        found = (address.scheme, address.port, address.userinfo, _site_of(address))
        if found != ("https", None, b"", self._site):
            raise self._changed(f"not its own: {address.scheme}://{_site_of(address)}")
        if purpose is not RequestPurpose.ROBOTS and not self._robots.allows(str(address)):
            raise PageClosedError(
                "Ce site demande aux robots de ne pas ouvrir cette page. Scout ne l'ouvre pas."
            )

    def _expect_content(self, answer: _Answer, purpose: RequestPurpose) -> None:
        if answer.status in (404, 410):
            raise self._gone(purpose)
        if not 200 <= answer.status < 300:
            raise self._changed(f"HTTP {answer.status}")

    async def _ask(
        self, address: httpx2.URL, purpose: RequestPurpose, conditions: Mapping[str, str]
    ) -> _Answer:
        """Once more after a minute when nothing comes back, or a failure of the site."""
        trouble, wait = SiteUnreachableError, 0
        for _ in range(2):
            if wait:
                await self._clock.sleep(wait)
            wait = _SECOND_TRY_AFTER
            try:
                answer = await self._send(address, purpose, conditions)
            except (OSError, httpx2.RequestError) as error:
                log.info("%s: no answer, %r", self._info.key, error)
                trouble = SiteUnreachableError
                continue
            if _says_no(answer):
                raise self._refused(answer)
            if answer.status < 500:
                return answer
            log.info("%s: HTTP %s", self._info.key, answer.status)
            trouble = SiteBrokenError
            pause = _asked_pause(answer, self._clock.now())
            if pause > timedelta(seconds=_LONGEST_DELAY):
                raise self._closed(pause)
            wait = max(wait, pause.total_seconds())
        raise trouble("Ce site ne répond pas. Scout réessaiera au prochain passage.")

    async def _send(
        self, address: httpx2.URL, purpose: RequestPurpose, conditions: Mapping[str, str]
    ) -> _Answer:
        """One request, at its turn, and cut when it drags on."""
        if purpose in PAGES and not self.pages_left():
            most = self._settings.max_pages_per_source_per_day
            raise DailyLimitError(
                f"Scout a déjà ouvert {most} page{'s' if most > 1 else ''} de ce site"
                " en 24 heures, sa limite. Les suivantes attendront demain."
            )
        await self._rest()
        job = asyncio.create_task(self._exchange(address, purpose, conditions))
        alarm = asyncio.create_task(self._ring())
        try:
            await asyncio.wait({job, alarm}, return_when=asyncio.FIRST_COMPLETED)
            return (job if job.done() else alarm).result()
        finally:
            job.cancel()
            alarm.cancel()
            await asyncio.gather(job, alarm, return_exceptions=True)

    async def _rest(self) -> None:
        """Wait until the last request is old enough."""
        now = self._clock.now()
        ended = self._ended_at
        if ended is None:  # after a restart
            ended = self._store.requests.last_moment(self._info.key)
            if ended is None:
                return
            ended += timedelta(seconds=1)  # the database drops what follows the second
        delay = max(
            self._settings.seconds_between_requests, min(self._robots.delay or 0, _LONGEST_DELAY)
        )
        # An end in the future means that the time of the computer has changed.
        wait = delay - max((now - ended).total_seconds(), 0)
        if wait > 0:
            await self._clock.sleep(wait)

    async def _ring(self) -> NoReturn:
        """Always ends by raising: after a minute without a byte, or five in all.

        Counts by itself, because the time of the computer may change meanwhile.
        """
        self._silence = 0
        for _ in range(_LONGEST_ANSWER):
            await self._clock.sleep(1)
            self._silence += 1
            if self._silence > _LONGEST_SILENCE:
                raise TimeoutError("a minute without a byte")
        raise self._cut("five minutes")

    async def _exchange(
        self, address: httpx2.URL, purpose: RequestPurpose, conditions: Mapping[str, str]
    ) -> _Answer:
        """In the journal from before it leaves until it ends, whatever the end."""
        hosts = await self._find_hosts(address)
        row = self._store.requests.start(self._info.key, purpose, str(address), self._clock.now())
        status = None
        try:
            async with aclosing(await self._call(address, hosts, conditions)) as response:
                self._silence = 0
                status = response.status_code
                body = b""
                if response.is_success or response.is_server_error:
                    body = await self._read(response, _LARGEST[purpose])
                return _Answer(address, status, response.headers, body)
        finally:
            self._ended_at = self._clock.now()
            self._store.requests.end(row, status, self._ended_at)

    async def _find_hosts(self, address: httpx2.URL) -> list[IPv4Address | IPv6Address]:
        """A single address outside the Internet, and none is used."""
        name = address.raw_host.decode()
        hosts = [ip_address(text) for text in await self._lookup(name)]
        if not all(_is_public(host) for host in hosts):
            log.warning("%s: %s leads to %s", self._info.key, name, ", ".join(map(str, hosts)))
            raise SiteUnreachableError(
                "Votre réseau remplace l'adresse de ce site par une adresse"
                " locale, que Scout n'ouvre jamais. Vérifiez votre connexion Internet."
            )
        if not hosts:
            raise OSError(f"no address for {name}")
        return sorted(hosts, key=lambda host: host.version)  # IPv6 often leads nowhere at home

    async def _call(
        self,
        address: httpx2.URL,
        hosts: Sequence[IPv4Address | IPv6Address],
        conditions: Mapping[str, str],
    ) -> httpx2.Response:
        """Connect to the host that was checked: looked up again, the name could lead elsewhere."""
        name = address.raw_host.decode()
        headers = {
            "Host": name,
            "User-Agent": AGENT,
            "Accept": "*/*",
            "Accept-Encoding": "gzip",
            "Connection": "close",  # a shared one was opened in the name of another site
            **conditions,
        }

        def request(host: IPv4Address | IPv6Address) -> Awaitable[httpx2.Response]:
            return self._transport.handle_async_request(
                httpx2.Request(
                    "GET",
                    address.copy_with(host=str(host)),
                    headers=headers,
                    extensions={"sni_hostname": name},  # the certificate must be for this name
                )
            )

        for host in hosts[:-1]:
            with suppress(httpx2.ConnectError):
                return await request(host)
        return await request(hosts[-1])

    async def _read(self, response: httpx2.Response, most: int) -> bytes:
        """Counted once unzipped and piece by piece: a small answer may hold a huge one."""
        zipped = response.headers.get("content-encoding", "identity").lower()
        if zipped == "x-gzip":  # its old name, that httpx2 does not know
            zipped = response.headers["content-encoding"] = "gzip"
        if zipped not in ("identity", "gzip"):
            raise self._changed(f"unasked, and unreadable: {zipped}")
        pieces, size = [], 0
        async with aclosing(response.aiter_bytes()) as stream:
            async for piece in stream:
                self._silence = 0
                size += len(piece)
                if size > most:
                    raise self._cut(f"{most} bytes")
                pieces.append(piece)
        return b"".join(pieces)

    def _refused(self, answer: _Answer) -> SiteRefusedError:
        """Noted before anything else: nothing leaves until then, even after a restart."""
        now = self._clock.now()
        state = self._store.sources.get(self._info.key)
        pause = max(_WEEK if state.refusals else _DAY, _asked_pause(answer, now))
        until = now + min(pause, _MONTH)
        log.warning("%s: refused with HTTP %s", self._info.key, answer.status)
        self._store.sources.refused(self._info.key, now, until, _REFUSAL)
        return self._left_alone(_REFUSAL, until)

    def _closed(self, pause: timedelta) -> SiteRefusedError:
        """Noted in the same way: it said when to come back."""
        now = self._clock.now()
        until = now + min(pause, _MONTH)
        log.warning("%s: closed for %s", self._info.key, pause)
        self._store.sources.closed(self._info.key, now, until, _REPAIRS)
        return self._left_alone(_REPAIRS, until)

    def _left_alone(self, problem: str, until: datetime) -> SiteRefusedError:
        end = when(until, self._clock.now())
        return SiteRefusedError(f"{problem} Scout le laisse tranquille jusqu'à {end}.")

    def _gone(self, purpose: RequestPurpose) -> SourceError:
        """A listing may go. The list of all of them may not."""
        if purpose in PAGES:
            return PageGoneError("Cette page n'est plus sur ce site.")
        return self._changed("a file that is no longer there")

    def _changed(self, detail: str) -> SiteChangedError:
        log.warning("%s: %s", self._info.key, detail)
        return SiteChangedError(
            "Ce site a changé, et Scout ne sait plus le lire. Si cela dure, mettez Scout à jour."
        )

    def _cut(self, limit: str) -> SiteBrokenError:
        log.warning("%s: cut after %s", self._info.key, limit)
        return SiteBrokenError(
            "Ce site a envoyé une réponse trop longue, que Scout a coupée."
            " Il réessaiera au prochain passage."
        )


_CONDITIONS = {"etag": "If-None-Match", "last-modified": "If-Modified-Since"}


@dataclass(frozen=True, slots=True)
class _Copy:
    body: bytes
    conditions: Mapping[str, str]  # the headers that ask for it only if it has changed


class _Copies:
    """The last complete download of each file, and what its site said of it, side by side."""

    def __init__(self, folder: Path, clock: Clock) -> None:
        self._folder = folder
        self._clock = clock

    def find(self, address: httpx2.URL) -> _Copy | None:
        """None as soon as something is missing or damaged: the file will come in full."""
        self._forget_old_ones()
        file, notes = self._places(address)
        try:
            said, body = json.loads(notes.read_bytes()), file.read_bytes()
            if said["sha256"] != sha256(body).hexdigest():
                raise ValueError("not the file it was")
            self._stamp(file, notes)
            return _Copy(body, {name: said[name] for name in _CONDITIONS.values() if name in said})
        except (OSError, ValueError, LookupError, TypeError) as error:
            log.debug("no copy to use: %r", error)
            return None

    def keep(self, address: httpx2.URL, answer: _Answer) -> None:
        """In place of the one before. A full disk is no reason to lose the answer."""
        file, notes = self._places(address)
        conditions = {
            name: value
            for header, name in _CONDITIONS.items()
            if (value := answer.headers.get(header, "")) and value.isascii()
        }
        # Without its length, a download that the network has cut looks complete.
        is_whole = "content-length" in answer.headers or "transfer-encoding" in answer.headers
        try:
            if not (conditions and is_whole):
                file.unlink(missing_ok=True)
                notes.unlink(missing_ok=True)
                return
            said = {
                "url": str(address),
                "date": to_text(self._clock.now()),
                "sha256": sha256(answer.body).hexdigest(),
                **conditions,
            }
            self._folder.mkdir(parents=True, exist_ok=True)
            self._write(file, answer.body)
            self._write(notes, json.dumps(said, indent=2).encode())
            self._stamp(file, notes)
        except OSError as error:
            log.warning("a copy could not be kept: %r", error)

    def _places(self, address: httpx2.URL) -> tuple[Path, Path]:
        name = sha256(str(address).encode()).hexdigest()
        return self._folder / f"{name}.copy", self._folder / f"{name}.copy.json"

    def _write(self, path: Path, content: bytes) -> None:
        """Whole or not at all."""
        draft = path.with_name(f"{path.name}.part")
        try:
            draft.write_bytes(content)
            draft.replace(path)
        finally:
            draft.unlink(missing_ok=True)

    def _stamp(self, *paths: Path) -> None:
        """The date of the files on disk says when they were last asked for."""
        now = self._clock.now().timestamp()
        for path in paths:
            os.utime(path, (now, now))

    def _forget_old_ones(self) -> None:
        limit = (self._clock.now() - _MONTH).timestamp()
        for path in self._folder.glob("*.copy*"):
            with suppress(OSError):  # held by another program: next time
                if path.stat().st_mtime < limit:
                    path.unlink()


async def _ask_the_system(name: str) -> list[str]:
    found = await asyncio.get_running_loop().getaddrinfo(name, 443, type=socket.SOCK_STREAM)
    return [host[0] for *_, host in found]


def _site_of(address: httpx2.URL) -> str:
    """The name of its host, the same with and without « www. »."""
    return address.raw_host.decode().removeprefix("www.")


_PUBLIC_IPV6 = IPv6Network("2000::/3")
_IPV4_THROUGH_IPV6 = IPv6Network("64:ff9b::/96")


def _is_public(host: IPv4Address | IPv6Address) -> bool:
    """Whether it is on the Internet, and not this computer or the network around it."""
    if isinstance(host, IPv6Address):
        hidden = host.ipv4_mapped or host.sixtofour
        if host in _IPV4_THROUGH_IPV6:
            hidden = IPv4Address(host.packed[-4:])
        if hidden is None:
            return host in _PUBLIC_IPV6 and host.is_global
        host = hidden
    return host.is_global and not host.is_multicast


def _asked_pause(answer: _Answer, now: datetime) -> timedelta:
    """``Retry-After`` holds a number of seconds, or a date. Zero when it makes no sense."""
    said = answer.headers.get("retry-after", "")
    try:
        if said.isdecimal():
            return timedelta(seconds=min(int(said), 10**9))
        return parsedate_to_datetime(said) - now
    except (TypeError, ValueError, OverflowError):
        return timedelta()


# All the rest is read as UTF-8. Browsers too read « iso-8859-1 » as « cp1252 », which has
# the same letters, and « € » and « œ » besides.
_OLD_ALPHABETS = {
    "iso-8859-1": "cp1252",
    "latin1": "cp1252",
    "windows-1252": "cp1252",
    "iso-8859-15": "iso-8859-15",
}
_CHARSET = re.compile(r"charset=[\"']?([\w-]+)", re.IGNORECASE)
_PAGE_CHARSET = re.compile(r"<meta\b[^>]{0,200}?charset=[\"']?([\w-]+)", re.IGNORECASE)
_HEAD = 65_536  # bytes. Some sites put their styles and their scripts first

# What stands in place of a page when the site doubts that a person is asking.
_SIGN_IN = frozenset(
    {
        "authentification",
        "connectez vous",
        "connexion",
        "identification",
        "identifiez vous",
        "log in",
        "login",
        "se connecter",
        "sign in",
        "signin",
    }
)
_DOUBTS = (  # in the title
    "access denied",
    "acces refuse",
    "attention required",
    "captcha",
    "has been denied",
    "human verification",
    "just a moment",
    "not a robot",
    "pardon our interruption",
    "security check",
    "un instant",
    "un robot",
    "verification de securite",
)
_CHALLENGES = (  # in the code: DataDome, Cloudflare, PerimeterX, Imperva, AWS, Google, hCaptcha
    "captcha-delivery.com",
    "_cf_chl_opt",
    "cf-turnstile",
    "px-captcha",
    "_incapsula_resource",
    "gokuprops",
    "g-recaptcha",
    "h-captcha",
    'type="password"',
)
_CHALLENGE_HEADERS = ("cf-mitigated", "x-amzn-waf-action")
# What a barrier shows at most, by what gives it away. Measured on 3 300 real pages of 200 sites
# and on 70 refusals. A single one of these came with a page, of 133 words, under a title that
# said it. Around a captcha or a box for a password, no real page has less than 123.
_FEW_WORDS = 200  # under a title that says it
_HARDLY_ANY = 100  # around a captcha
_HTML = re.compile(rb"<(?:!doctype\s+)?html", re.IGNORECASE)
_TITLE = re.compile(r"<title[^<>]*>([^<]{0,300})")
_TITLE_PARTS = re.compile(r"[|:·•–—]|\s-\s")
_NOT_SHOWN = re.compile(r"<(script|style)\b.*?(?:</\1|\Z)|<[^<>]*>", re.DOTALL)


def _says_no(answer: _Answer) -> bool:
    return (
        answer.status in (401, 403, 407, 429, 451)
        or any(name in answer.headers for name in _CHALLENGE_HEADERS)
        or (_HTML.search(answer.body, 0, 2_000) is not None and _is_barrier(answer.text))
    )


def _is_barrier(page: str) -> bool:
    """A captcha or a form to sign in, in place of the page rather than somewhere in it.

    Most sites put a captcha in the contact form of their listings: what tells them
    apart is that a barrier has next to nothing to read.
    """
    code = page.lower()
    found = _TITLE.search(code.partition("<body")[0])  # further on, icons have titles too
    title = html.unescape(found[1]) if found else ""
    if not _SIGN_IN.isdisjoint(map(bare, _TITLE_PARTS.split(title))):
        return True
    title = bare(title)
    if any(words in title for words in _DOUBTS):
        most = _FEW_WORDS
    elif any(mark in code for mark in _CHALLENGES):
        most = _HARDLY_ANY
    else:
        return False
    return len(_NOT_SHOWN.sub(" ", code).split()) < most


def _leads_to_a_barrier(address: httpx2.URL) -> bool:
    """The same, known by its address alone: « /mon-compte/connexion »."""
    steps = {bare(step.partition(".")[0]) for step in address.path.split("/")}
    return not steps.isdisjoint(_SIGN_IN | {"captcha"})
