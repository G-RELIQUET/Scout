"""The door to the web, on invented sites, over days that last a moment."""

import asyncio
import errno
import functools
import gzip
import json
import logging
import os
import socket
import tracemalloc
from contextlib import suppress
from dataclasses import replace
from datetime import timedelta
from email.utils import format_datetime
from ipaddress import ip_address
from pathlib import Path

import httpx2
import pytest

from scout import __version__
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
from scout.core.french import when
from scout.core.listing import Kind
from scout.core.settings import SearchSettings
from scout.core.state import RequestPurpose, SourceInfo, SourceStatus, Texts
from scout.search.fetch import Web
from scout.search.sources.base import Page
from scout.store import Store
from tests.fakes import START, FakeClock

SECOND, MINUTE = timedelta(seconds=1), timedelta(minutes=1)
HOUR, DAY = timedelta(hours=1), timedelta(days=1)
HOME = "https://www.exemple.example"
ROBOTS, LISTING, LIST = f"{HOME}/robots.txt", f"{HOME}/annonces/1", f"{HOME}/plan.xml"
RESULTS = f"{HOME}/maisons/nantes"
SITE = SourceInfo(key="exemple", label="Réseau Exemple", home=HOME, kinds=frozenset({Kind.HOUSE}))
OTHER = replace(SITE, key="autre", label="Autre réseau", home="https://autre.example")
PUBLIC, PUBLIC_6 = "93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"
NEVER = timedelta(days=9_999)


def says(status=200, *body, after=None, **headers):
    """An answer. In its body, sent piece by piece, a length is a wait and an error cuts it."""

    async def pieces(clock):
        try:
            for piece in body:
                if isinstance(piece, timedelta):
                    await clock.sleep(piece.total_seconds())
                elif isinstance(piece, Exception):
                    raise piece
                else:
                    yield piece
        finally:
            for _ in range(3):  # to hang up takes a moment
                await asyncio.sleep(0)

    async def answer(clock):
        if after is not None:
            await clock.sleep(after.total_seconds())
        named = [(name.replace("_", "-").encode(), said.encode()) for name, said in headers.items()]
        return httpx2.Response(status, headers=named, content=pieces(clock))

    return answer


def rules(*lines):
    return says(200, "\n".join(("User-agent: *", *lines)).encode())


def html(title, *body):
    """A web page. Its words are repeated to be as long as the page of a listing."""
    text = "".join(body) or "<p>Maison inventée avec jardin.</p>" * 200
    return f"<!DOCTYPE html><html><title>{title}</title><body>{text}</body></html>".encode()


class FakeSites(httpx2.AsyncBaseTransport):
    """Every site of a test. An address gives its answers in turn, then the last one for ever.

    Checks at each request what must be true of all of them.
    """

    def __init__(self, clock, store):
        self._clock = clock
        self._store = store
        self.answers = {}
        self.requests = []
        self.sent = []  # (seconds since the start, address)

    async def handle_async_request(self, request):
        host = request.headers["host"]
        url = f"https://{host}{request.url.raw_path.decode()}"
        key = SITE.key if host.endswith("exemple.example") else OTHER.key
        mine, *before = self._store.requests.latest(1_000, key)
        assert (mine.url, mine.ended_at) == (url, None), "in the journal before it leaves"
        assert all(row.ended_at for row in before), "one at a time"
        self.requests.append(request)
        self.sent.append(((self._clock.now() - START).total_seconds(), url))
        answers = self.answers.get(url, [says(404)])
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return await answer(self._clock)


class World:
    """One data folder, its clock, and the sites around it."""

    def __init__(self, folder):
        self.clock = FakeClock()
        self.store = Store.open(folder / "scout.db")
        self.store.sources.register([SITE, OTHER])
        self.folder = folder / "cache"
        self.sites = FakeSites(self.clock, self.store)
        self.hosts = [PUBLIC]
        self.restart()

    def restart(self, **settings):
        """Only what is on the disk remains."""
        self.web = Web(
            self.store,
            self.folder,
            SearchSettings(**settings),
            self.clock,
            transport=self.sites,
            lookup=self._look_up,
        )

    async def _look_up(self, name):
        if isinstance(self.hosts, Exception):
            raise self.hosts
        return self.hosts

    def on(self, url, *answers):
        self.sites.answers[url] = list(answers)

    async def result(self, call):
        """What comes out of it, after as long as it takes: less than an hour."""
        task = asyncio.ensure_future(call)
        await self.clock.advance()
        for _ in range(3_600):
            if task.done():
                return task.result()
            await self.clock.advance(SECOND)
        raise AssertionError("still waiting")

    async def page(self, url=LISTING, site=SITE):
        return await self.result(self.web.site(site).page(url))

    async def results(self, url=RESULTS):
        return await self.result(self.web.site(SITE).results(url))

    async def file(self, url=LIST, site=SITE):
        return await self.result(self.web.site(site).file(url))

    def take_sent(self):
        """The paths asked for since the last time."""
        paths = [url.removeprefix(HOME) for _, url in self.sites.sent]
        self.sites.sent.clear()
        return paths

    @property
    def moments(self):
        return [seconds for seconds, _ in self.sites.sent]

    @property
    def state(self):
        return self.store.sources.get(SITE.key)

    @property
    def journal(self):
        """From the oldest: what was asked for, and what came back."""
        rows = self.store.requests.latest(1_000, SITE.key)[::-1]
        return [(row.url.removeprefix(HOME), row.status) for row in rows]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture(autouse=True)
def quiet(caplog):
    """No test expects a bug, and asyncio reports those that nobody waits for."""
    yield
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []


def simulated(test):
    @functools.wraps(test)
    def run(*args, **fixtures):
        asyncio.run(test(*args, **fixtures))

    return run


# Who it is


@simulated
async def test_every_request_says_who_scout_is_and_nothing_more(world, tmp_path, monkeypatch):
    netrc = tmp_path / "netrc"
    netrc.write_text("default login jeanne password secret", encoding="utf-8")
    monkeypatch.setenv("NETRC", str(netrc))
    world.on(ROBOTS, says(200, b"", set_cookie="visite=1; Path=/"))
    world.on(LISTING, says(302, location="/annonces/2", set_cookie="visite=2; Path=/"))
    world.on(f"{HOME}/annonces/2", says(200, html("Maison")))
    await world.page()
    await world.file(f"{HOME}/annonces/2")
    assert len(world.sites.requests) == 4
    for request in world.sites.requests:
        assert (request.method, request.content) == ("GET", b"")
        assert dict(request.headers) == {
            "host": "www.exemple.example",
            "user-agent": f"ScoutImmo/{__version__} (+https://github.com/G-RELIQUET/Scout)",
            "accept": "*/*",
            "accept-encoding": "gzip",
            "connection": "close",
        }


def test_the_proxies_and_certificates_of_the_system_are_ignored(world, monkeypatch):
    reached = []

    def refuse(self, address):
        reached.append(address)
        raise ConnectionRefusedError

    async def scenario():
        # Not before: on Windows, the loop itself connects two sockets when it starts.
        monkeypatch.setattr(socket.socket, "connect", refuse)
        world.web = Web(
            world.store, world.folder, SearchSettings(), world.clock, lookup=world._look_up
        )
        with pytest.raises(SiteUnreachableError):
            await world.page()
        await world.web.close()

    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.setenv("SSL_CERT_FILE", str(world.folder / "missing.pem"))
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(scenario())
    assert reached == [(PUBLIC, 443)] * 2


# What it may open


@simulated
async def test_robots_txt_is_read_first_and_again_after_24_hours(world):
    world.on(ROBOTS, rules("Disallow: /annonces/2"), rules("Disallow: /annonces/1"))
    world.on(LISTING, says(200, html("Maison")))
    await world.page()
    assert world.take_sent() == ["/robots.txt", "/annonces/1"]
    await world.clock.advance(DAY - 5 * SECOND)
    await world.page()
    assert world.take_sent() == ["/annonces/1"]
    await world.clock.advance(5 * SECOND)
    with pytest.raises(PageClosedError):
        await world.page()
    assert world.take_sent() == ["/robots.txt"]


@simulated
async def test_the_rules_do_not_last_longer_when_the_computer_goes_back_in_time(world):
    world.on(LISTING, says(200, html("Maison")))
    await world.page()
    world.clock.computer_sleeps(-30 * DAY)
    await world.page()
    assert world.take_sent() == ["/robots.txt", "/annonces/1"] * 2


@simulated
async def test_what_robots_txt_closes_is_never_asked_for(world):
    world.on(
        ROBOTS, says(200, b"User-agent: *\nAllow: /\n\nUser-agent: ScoutImmo\nDisallow: /*1\n")
    )
    world.on(LIST, says(200, b"<urlset/>"))
    with pytest.raises(PageClosedError, match="Ce site"):
        await world.page()
    with pytest.raises(PageClosedError):
        await world.file(LISTING)
    assert world.take_sent() == ["/robots.txt"]
    assert await world.file() == b"<urlset/>"


@simulated
async def test_nothing_ever_leaves_for_a_site_that_scout_never_opens(world):
    portal = replace(SITE, key="portail", home="https://www.leboncoin.fr")
    world.store.sources.register([SITE, OTHER, portal])
    for call in (world.file, world.page):
        with pytest.raises(PageClosedError, match="n'accepte pas"):
            await call("https://www.leboncoin.fr/annonces/1", portal)
    assert world.sites.sent == []


@simulated
async def test_what_a_site_asks_about_its_texts_is_kept_and_follows_its_changes(world):
    world.on(ROBOTS, rules("Content-Signal: use=reference"), rules("Allow: /"))
    world.on(LISTING, says(200, html("Maison")))
    await world.page()
    assert world.store.sources.get(SITE.key).texts is Texts.EXTRACT
    await world.clock.advance(DAY)
    await world.page()
    assert world.store.sources.get(SITE.key).texts is Texts.FREE


@pytest.mark.parametrize("status", [400, 404, 410])
@simulated
async def test_without_robots_txt_everything_is_open(world, status):
    world.on(ROBOTS, says(status, b"User-agent: *\nDisallow: /"))
    world.on(LISTING, says(200, html("Maison")))
    assert (await world.page()).url == LISTING


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (says(500), SiteBrokenError),
        (says(503), SiteBrokenError),
        (httpx2.ReadError("cut"), SiteUnreachableError),
        (says(302, location="https://ailleurs.example/robots.txt"), SiteChangedError),
        (says(301, location="/robots.txt"), SiteChangedError),
        (says(300), SiteChangedError),
        (says(200, b"\x8b\x02\x80", content_encoding="br"), SiteChangedError),
    ],
)
@simulated
async def test_when_robots_txt_can_not_be_read_nothing_is_open(world, answer, error):
    world.on(ROBOTS, rules(), answer)
    world.on(LISTING, says(200, html("Maison")))
    await world.page()
    await world.clock.advance(DAY)
    world.take_sent()
    for _ in range(2):  # the old rules are too old to serve again
        with pytest.raises(error):
            await world.page()
    assert set(world.take_sent()) == {"/robots.txt"}


@pytest.mark.parametrize(
    "url",
    [
        "http://www.exemple.example/annonces/1",
        "https://ailleurs.example/annonces/1",
        "https://immo.exemple.example/annonces/1",
        "https://www.exemple.example.ailleurs.example/annonces/1",
        "https://ailleurs.example\\@www.exemple.example/annonces/1",
        "https://www.exemple.example@ailleurs.example/annonces/1",
        "https://jeanne:secret@www.exemple.example/annonces/1",
        "https://www.exemple.example:8443/annonces/1",
        f"https://{PUBLIC}/annonces/1",
        "//ailleurs.example/annonces/1",
        "/annonces/1",
        "file:///etc/hosts",
        "https://",
        "https://[::1",
        "https://www.exemple.example/\n",
        "https://www.exemple.example/\ud800",
        "",
    ],
)
@simulated
async def test_only_the_site_itself_is_opened(world, url):
    for call in (world.page, world.file):
        with pytest.raises(SiteChangedError):
            await call(url)
    assert set(world.take_sent()) <= {"/robots.txt"}


@pytest.mark.parametrize(
    ("site", "url"),
    [
        (SITE, "https://exemple.example/annonces/1"),
        (OTHER, "https://www.autre.example/annonces/1"),
        (SITE, "https://WWW.Exemple.Example:443/annonces/1"),
    ],
)
@simulated
async def test_a_site_is_the_same_with_or_without_www(world, site, url):
    world.on(str(httpx2.URL(url)), says(200, html("Maison")))
    assert (await world.page(url, site)).url == str(httpx2.URL(url))


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@simulated
async def test_redirections_are_followed_one_by_one(world, status):
    for step in range(1, 6):
        world.on(f"{HOME}/annonces/{step}", says(status, location=f"{step + 1}"))
    world.on(f"{HOME}/annonces/6", says(200, html("Maison")))
    assert (await world.page()).url == f"{HOME}/annonces/6"
    assert world.moments == [0, 3, 6, 9, 12, 15, 18]
    assert world.journal == [
        ("/robots.txt", 404),
        *((f"/annonces/{step}", status) for step in range(1, 6)),
        ("/annonces/6", 200),
    ]


@simulated
async def test_a_sixth_redirection_is_one_too_many(world):
    for step in range(1, 8):
        world.on(f"{HOME}/annonces/{step}", says(302, location=f"/annonces/{step + 1}"))
    for call in (world.page, world.file):
        with pytest.raises(SiteChangedError):
            await call(LISTING)
    assert "/annonces/7" not in world.take_sent()


@pytest.mark.parametrize(
    ("location", "page_error", "file_error"),
    [
        ("https://ailleurs.example/", PageGoneError, SiteChangedError),
        ("//ailleurs.example/annonces/1", PageGoneError, SiteChangedError),
        ("https://immo.exemple.example/annonces/1", PageGoneError, SiteChangedError),
        # Where some sites send the listings that are sold.
        ("/prive/1", PageGoneError, PageClosedError),
        ("http://www.exemple.example/annonces/2", SiteChangedError, SiteChangedError),
        ("https://www.exemple.example:8443/", SiteChangedError, SiteChangedError),
        ("https://[::1", SiteChangedError, SiteChangedError),
    ],
)
@simulated
async def test_a_redirection_is_checked_like_a_new_address(world, location, page_error, file_error):
    world.on(ROBOTS, rules("Disallow: /prive"))
    world.on(LISTING, says(302, location=location))
    with pytest.raises(page_error):
        await world.page()
    with pytest.raises(file_error):
        await world.file(LISTING)
    assert world.take_sent() == ["/robots.txt", "/annonces/1", "/annonces/1"]


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "239.255.255.250",
        "255.255.255.255",
        "::",
        "::1",
        "fe80::1%1",
        "fc00::1",
        "fec0::1",
        "ff02::1",
        "ff0e::1",
        "2001:db8::1",
        "::ffff:127.0.0.1",
        "::127.0.0.1",
        "64:ff9b::7f00:1",
        "64:ff9b::192.168.1.1",
        "2002:7f00:1::",
        "2002:c0a8:101::1",
    ],
)
@simulated
async def test_an_address_of_the_local_network_is_never_reached(world, host):
    for hosts in ([host], [PUBLIC, host], [host, PUBLIC_6]):
        world.hosts = hosts
        with pytest.raises(SiteUnreachableError, match="Votre réseau"):
            await world.page()
    assert (world.take_sent(), world.journal) == ([], [])


@pytest.mark.parametrize(
    "host",
    [PUBLIC, PUBLIC_6, "64:ff9b::5db8:d822", "::ffff:93.184.216.34", "2002:5db8:d822::1"],
)
@simulated
async def test_the_connection_goes_to_the_address_that_was_checked(world, host):
    world.hosts = [host]
    world.on(LISTING, says(200, html("Maison")))
    await world.page()
    for request in world.sites.requests:
        # Compared as addresses: Python 3.11.9, the last 3.11 for Windows, spells some differently.
        assert ip_address(request.url.host) == ip_address(host)
        assert request.headers["host"] == "www.exemple.example"
        assert request.extensions["sni_hostname"] == "www.exemple.example"


@simulated
async def test_the_name_is_looked_up_before_each_request(world):
    world.on(LISTING, says(200, html("Maison")))
    await world.page()
    world.hosts = ["127.0.0.1"]
    with pytest.raises(SiteUnreachableError):
        await world.page()
    assert world.take_sent() == ["/robots.txt", "/annonces/1"]


@simulated
async def test_the_names_are_those_that_the_system_knows(world):
    web = Web(world.store, world.folder, SearchSettings(), world.clock, transport=world.sites)
    door = web.site(replace(SITE, home="https://localhost"))
    with pytest.raises(SiteUnreachableError, match="Votre réseau"):
        await door.page("https://localhost/annonces/1")


@simulated
async def test_the_next_address_is_tried_when_one_can_not_be_reached(world):
    world.hosts = [PUBLIC_6, PUBLIC]
    world.on(ROBOTS, httpx2.ConnectError("refused"), says(404))
    world.on(LISTING, says(200, html("Maison")))
    await world.page()
    assert [request.url.host for request in world.sites.requests] == [PUBLIC, PUBLIC_6, PUBLIC]
    assert world.journal == [("/robots.txt", 404), ("/annonces/1", 200)]


# How fast


@simulated
async def test_callers_wait_for_each_other_then_for_the_pace(world):
    world.on(ROBOTS, says(404, after=2 * SECOND))
    world.on(LISTING, says(200, b"a", 2 * SECOND, b"b"))
    door = world.web.site(SITE)
    pages = await world.result(asyncio.gather(*(door.page(LISTING) for _ in range(3))))
    assert [page.text for page in pages] == ["ab"] * 3
    assert world.moments == [0, 5, 10, 15]  # two seconds to answer, and three of rest


@pytest.mark.parametrize(
    ("asked", "set_to", "seconds"), [("1", 3, 3), ("10", 3, 10), ("10", 20, 20), ("9999", 3, 300)]
)
@simulated
async def test_the_longest_of_the_two_delays_is_kept(world, asked, set_to, seconds):
    world.restart(seconds_between_requests=set_to)
    world.on(ROBOTS, rules(f"Crawl-delay: {asked}"))
    world.on(LISTING, says(200, html("Maison")))
    await world.page()
    await world.page()
    assert world.moments == [0, seconds, 2 * seconds]


@simulated
async def test_a_restart_does_not_shorten_the_wait(world):
    world.clock.computer_sleeps(0.9 * SECOND)  # the database only keeps whole seconds
    world.on(LISTING, says(200, html("Maison")))
    await world.page()
    await world.clock.advance(SECOND)
    world.restart()
    await world.page()
    _, page, robots, _ = world.moments
    assert 3 <= robots - page <= 4


@simulated
async def test_a_last_request_in_the_future_costs_no_more_than_the_usual_wait(world):
    row = world.store.requests.start(SITE.key, RequestPurpose.LIST, LIST, START + 90 * DAY)
    world.store.requests.end(row, 200, START + 90 * DAY)
    world.on(LISTING, says(200, html("Maison")))
    await world.page()
    assert world.moments == [3, 6]


@simulated
async def test_two_sites_never_wait_for_each_other(world):
    world.on(ROBOTS, says(404, after=50 * SECOND))
    world.on(f"{OTHER.home}/annonces/1", says(200, html("Maison")))
    slow = asyncio.ensure_future(world.web.site(SITE).page(LISTING))
    await world.page(f"{OTHER.home}/annonces/1", OTHER)
    assert not slow.done()
    assert world.moments == [0, 0, 3]
    slow.cancel()


@simulated
async def test_the_journal_tells_how_each_request_ended(world):
    world.on(LISTING, httpx2.ConnectError("refused"), says(200, html("Maison"), 2 * SECOND))
    await world.page()
    world.on(LIST, says(200, b"<urlset/>"))
    await world.file()
    rows = world.store.requests.latest(10, SITE.key)[::-1]
    assert [(row.purpose, row.status, row.sent_at, row.ended_at) for row in rows] == [
        (RequestPurpose.ROBOTS, 404, START, START),
        (RequestPurpose.PAGE, None, START + 3 * SECOND, START + 3 * SECOND),
        (RequestPurpose.PAGE, 200, START + 63 * SECOND, START + 65 * SECOND),
        (RequestPurpose.LIST, 200, START + 68 * SECOND, START + 68 * SECOND),
    ]


@pytest.mark.parametrize(
    ("answer", "journal"),
    [
        (says(200, after=NEVER), [("/robots.txt", 404), ("/annonces/1", None)]),
        (says(200, b"<html>", NEVER), [("/robots.txt", 404), ("/annonces/1", 200)]),
    ],
)
@simulated
async def test_a_request_that_is_cancelled_is_completed_and_leaves_its_turn(world, answer, journal):
    world.on(LISTING, answer, says(200, html("Maison")))
    door = world.web.site(SITE)
    task = asyncio.ensure_future(door.page(LISTING))
    await world.clock.advance(20 * SECOND)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert world.journal == journal
    assert world.store.requests.last_moment(SITE.key) == START + 20 * SECOND
    await world.page()
    assert world.moments == [0, 3, 23]


@simulated
async def test_a_cancelled_wait_leaves_no_trace(world):
    world.on(LISTING, says(200, html("Maison")))
    door = world.web.site(SITE)
    calls = [asyncio.ensure_future(door.page(LISTING)) for _ in range(2)]
    await world.clock.advance(SECOND)
    for call in calls:
        call.cancel()
    await asyncio.gather(*calls, return_exceptions=True)
    assert world.journal == [("/robots.txt", 404)]
    await world.page()
    assert world.moments == [0, 3]


@simulated
async def test_only_so_many_pages_are_opened_in_24_hours(world):
    world.restart(max_pages_per_source_per_day=3)
    world.on(LISTING, says(200, html("Maison")))
    world.on(f"{HOME}/annonces/2", says(302, location="/annonces/1"))
    world.on(LIST, says(200, b"<urlset/>"))
    door = world.web.site(SITE)
    assert door.pages_left() == 3
    await world.file()
    await world.page()
    assert door.pages_left() == 2
    await world.page(f"{HOME}/annonces/2")
    assert (door.pages_left(), len(world.take_sent())) == (0, 5)
    with pytest.raises(DailyLimitError, match="3 pages"):
        await world.page()
    assert world.take_sent() == []
    await world.file()
    assert world.web.site(OTHER).pages_left() == 3
    await world.clock.advance(DAY)
    await world.page()
    assert door.pages_left() == 2


@simulated
async def test_pages_of_results_take_half_of_the_day_at_most(world):
    world.restart(max_pages_per_source_per_day=5)
    world.on(LISTING, says(200, html("Maison")))
    world.on(RESULTS, says(200, html("Maisons à Nantes")))
    door = world.web.site(SITE)
    assert (door.pages_left(), door.results_left()) == (5, 3)
    assert await world.results() == Page(RESULTS, html("Maisons à Nantes").decode())
    assert (door.pages_left(), door.results_left()) == (4, 2)
    for _ in range(3):  # a search begun goes to its end
        await world.results()
    assert (door.pages_left(), door.results_left()) == (1, 0)
    await world.page()
    with pytest.raises(DailyLimitError, match="5 pages"):
        await world.results()
    assert [row.purpose for row in world.store.requests.latest(2)] == ["page", "results"]


@simulated
async def test_there_are_no_more_results_than_pages(world):
    world.restart(max_pages_per_source_per_day=4)
    world.on(LISTING, says(200, html("Maison")))
    for _ in range(3):
        await world.page()
    assert world.web.site(SITE).results_left() == 1


@simulated
async def test_a_limit_that_was_lowered_counts_at_once(world):
    world.on(LISTING, says(200, html("Maison")))
    for _ in range(3):
        await world.page()
    world.restart(max_pages_per_source_per_day=1)
    assert world.web.site(SITE).pages_left() == 0
    with pytest.raises(DailyLimitError, match="1 page de ce site"):
        await world.page()


# When the site says no


@pytest.mark.parametrize("status", [401, 403, 407, 429, 451])
@pytest.mark.parametrize("url", [ROBOTS, LISTING, LIST])
@simulated
async def test_a_refusal_stops_everything_for_24_hours(world, url, status):
    world.on(LISTING, says(200, html("Maison")))
    world.on(LIST, says(200, b"<urlset/>"))
    world.on(url, says(status))
    with pytest.raises(SiteRefusedError) as refusal:
        await world.page()
        await world.file()
    refused_at = world.clock.now()
    state = world.state
    assert (state.status, state.refusals) == (SourceStatus.PAUSED, 1)
    assert (state.tried_at, state.paused_until) == (refused_at, refused_at + DAY)
    assert state.problem == "Ce site a demandé à Scout de ne plus le consulter."
    end = when(refused_at + DAY, refused_at)
    assert str(refusal.value) == f"{state.problem} Scout le laisse tranquille jusqu'à {end}."

    world.take_sent()
    await world.clock.advance(DAY - SECOND)
    for _ in range(2):  # the same Scout, then one that has just started
        for call in (world.page, world.file):
            with pytest.raises(SiteRefusedError, match="Ce site"):
                await call()
        world.restart()
    assert world.take_sent() == []
    assert world.state == state
    assert world.clock.now() == refused_at + DAY - SECOND  # at once


@simulated
async def test_nobody_insists_behind_a_refusal(world):
    world.on(LISTING, says(403))
    door = world.web.site(SITE)
    calls = asyncio.gather(*(door.page(LISTING) for _ in range(4)), return_exceptions=True)
    assert [type(error) for error in await world.result(calls)] == [SiteRefusedError] * 4
    assert world.take_sent() == ["/robots.txt", "/annonces/1"]
    assert world.state.refusals == 1


@pytest.mark.parametrize(("status", "error"), [(403, SiteRefusedError), (404, PageGoneError)])
@simulated
async def test_nobody_insists_when_the_page_of_a_clear_answer_is_cut(world, status, error):
    world.on(LISTING, says(status, httpx2.ReadError("cut")))
    with pytest.raises(error):
        await world.page()
    assert world.take_sent() == ["/robots.txt", "/annonces/1"]


@simulated
async def test_a_second_refusal_in_a_row_lasts_a_week(world):
    world.on(LISTING, says(403))
    for pause in (DAY, 7 * DAY, 7 * DAY):
        with pytest.raises(SiteRefusedError):
            await world.page()
        assert world.state.paused_until == world.clock.now() + pause
        await world.clock.advance(pause)
    world.store.sources.worked(SITE.key, world.clock.now())
    with pytest.raises(SiteRefusedError):
        await world.page()
    assert world.state.paused_until == world.clock.now() + DAY


@pytest.mark.parametrize(
    ("said", "pause"),
    [
        ("60", DAY),
        (str(3 * 86_400), 3 * DAY),
        (str(90 * 86_400), 30 * DAY),
        ("9" * 40, 30 * DAY),
        ("9" * 5_000, DAY),
        (format_datetime(START + 5 * DAY + 3 * SECOND, usegmt=True), 5 * DAY),
        (format_datetime(START - 5 * DAY, usegmt=True), DAY),
        (format_datetime(START + 900 * DAY, usegmt=True), 30 * DAY),
        ("Sat, 26 Dec 2026 09:00:03 -0000", DAY),  # nobody knows where
        ("-5", DAY),
        ("bientôt", DAY),
        ("", DAY),
    ],
)
@simulated
async def test_the_site_may_ask_for_a_longer_pause_a_month_at_most(world, said, pause):
    world.on(LISTING, says(429, retry_after=said))
    with pytest.raises(SiteRefusedError):
        await world.page()
    assert world.state.paused_until == START + 3 * SECOND + pause


BARRIERS = {
    "Cloudflare": html(
        "Just a moment...",
        "<noscript>Enable JavaScript and cookies to continue</noscript>",
        "<script>window._cf_chl_opt = {cvId: '3'};</script>",
    ),
    "DataDome": html(
        "exemple.example",
        "<p>Please enable JS and disable any ad blocker</p>",
        '<script src="https://ct.captcha-delivery.com/c.js"></script>',
    ),
    "PerimeterX": html("Vérification", '<div id="px-captcha"></div>'),
    "hCaptcha": html("Exemple", '<div class="h-captcha" data-sitekey="x"></div>'),
    "reCAPTCHA": html("Exemple", '<form><div class="g-recaptcha"></div></form>'),
    "a title alone": html("Acc&egrave;s refus&eacute;", "<p>Référence 123</p>"),
    "a title over a page of excuses": html(
        "Attention Required! | Exemple", "<p>Sorry, you have been blocked.</p>" * 27
    ),
    "all in capitals": b"<HTML><HEAD><TITLE>ACCESS DENIED</TITLE></HEAD><BODY>403</BODY></HTML>",
    "code around few words": html(
        "Êtes-vous un robot ?", f"<style>{'a b ' * 500}</style><script>{'a b ' * 500}</script>"
    ),
    "a form to sign in": html(
        "Bonjour", '<form><input name="nom"><input type="password" name="passe"></form>'
    ),
    "a long page to sign in": html("Connexion | Réseau Exemple"),
}


@pytest.mark.parametrize("url", [ROBOTS, LISTING, LIST])
@pytest.mark.parametrize("page", BARRIERS.values(), ids=BARRIERS)
@simulated
async def test_a_page_that_stands_in_the_way_is_a_refusal(world, page, url):
    world.on(LISTING, says(200, html("Maison")))
    world.on(url, says(200, page))
    with pytest.raises(SiteRefusedError):
        await world.page()
        await world.file()
    assert world.state.status is SourceStatus.PAUSED


@pytest.mark.parametrize(
    "answer",
    [
        says(503, html("Just a moment...", "<p>Checking your browser</p>")),
        says(404, cf_mitigated="challenge"),
        says(202, x_amzn_waf_action="challenge"),
        says(302, location="/mon-compte/connexion?retour=/annonces/1"),
        says(302, location="/login.php"),
        says(302, location="https://geo.captcha-delivery.com/captcha/?cid=1"),
    ],
)
@simulated
async def test_a_refusal_may_hide_behind_another_code(world, answer):
    world.on(LISTING, answer)
    with pytest.raises(SiteRefusedError):
        await world.page()
    assert world.take_sent() == ["/robots.txt", "/annonces/1"]


CONTACT = (
    '<header><form action="/connexion"><input type="password"></form></header>'
    + "<p>Maison inventée avec jardin, cave et captcha.</p>" * 100
    + '<form><div class="g-recaptcha"></div><div class="h-captcha"></div></form>'
    + '<script src="https://www.google.com/recaptcha/api.js"></script>'
    + '<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script>'
)


@pytest.mark.parametrize(
    "page",
    [
        html("Maison 5 pièces à Nantes", CONTACT),
        html("Maison avec un robot de piscine", CONTACT),
        html("Maison 5 pièces - Connexion Immobilier", CONTACT),
        html("Maison 5 pièces", "<p>Une fiche très courte.</p>"),
        html(
            "Nos ventes",
            "<p>Maison à Nantes, 5 pièces, 243 000 €.</p>" * 15  # 120 words: nine homes, no more
            + '<form><input name="email"><div class="g-recaptcha"></div></form>',
        ),
        f"<html><body><svg><title>Connexion</title></svg>{CONTACT}</body></html>".encode(),
        html("robots.txt", "<p>User-agent: *</p>"),
        b"",
    ],
)
@simulated
async def test_an_ordinary_page_may_hold_a_captcha_or_a_box_to_sign_in(world, page):
    world.on(LISTING, says(200, page))
    assert (await world.page()).text == page.decode()


@simulated
async def test_a_file_that_is_no_web_page_may_name_a_captcha(world):
    world.on(ROBOTS, rules("Disallow: /h-captcha/", "Disallow: /captcha-delivery.com/"))
    world.on(LIST, says(200, b"<urlset><loc>g-recaptcha</loc></urlset>"))
    assert b"g-recaptcha" in await world.file()


@simulated
async def test_an_address_that_only_speaks_of_signing_in_is_ordinary(world):
    world.on(LISTING, says(301, location="/annonces/maison-connexion-fibre"))
    world.on(f"{HOME}/annonces/maison-connexion-fibre", says(200, html("Maison")))
    assert (await world.page()).url.endswith("maison-connexion-fibre")


# When it does not answer


TROUBLES = {
    "nobody there": httpx2.ConnectError("refused"),
    "no name": socket.gaierror(8, "unknown"),
    "cut": says(200, b"<html>", httpx2.ReadError("cut")),
    "shorter than said": says(200, b"<html>", httpx2.RemoteProtocolError("incomplete")),
    "badly zipped": says(200, b"not a zip", content_encoding="gzip"),
    "a broken site": says(500),
    "a site under repair": says(503, html("Maintenance", "<p>De retour bientôt.</p>")),
    "silence": says(200, after=NEVER),
    "silence half way": says(200, b"<html>", NEVER),
}


@pytest.mark.parametrize(("name", "trouble"), TROUBLES.items(), ids=TROUBLES)
@simulated
async def test_a_site_that_does_not_answer_gets_one_more_try(world, name, trouble):
    world.on(LISTING, trouble, says(200, html("Maison")))
    assert (await world.page()).url == LISTING
    world.on(LISTING, trouble)
    world.take_sent()
    with pytest.raises(SiteUnreachableError, match="Ce site") as error:
        await world.page()
    assert (error.type is SiteBrokenError) == name.startswith("a "), "it did answer"
    assert world.take_sent() == ["/annonces/1"] * 2
    assert world.state.refusals == 0


@simulated
async def test_the_last_try_tells_whether_the_site_answers(world):
    lost = httpx2.ConnectError("refused")
    for tries, error in (
        ((says(500), lost), SiteUnreachableError),
        ((lost, says(500)), SiteBrokenError),
    ):
        world.on(LISTING, *tries)
        with pytest.raises(SiteUnreachableError) as raised:
            await world.page()
        assert raised.type is error


@simulated
async def test_the_second_try_comes_a_minute_later(world):
    world.on(LISTING, says(500))
    with pytest.raises(SiteUnreachableError):
        await world.page()
    assert world.moments == [0, 3, 63]


@pytest.mark.parametrize(
    ("said", "wait"), [("5", 60), ("60", 60), ("90", 90), ("300", 300), ("bientôt", 60)]
)
@simulated
async def test_the_second_try_comes_when_the_site_asks(world, said, wait):
    world.on(LISTING, says(503, retry_after=said), says(200, html("Maison")))
    assert (await world.page()).url == LISTING
    assert world.moments == [0, 3, 3 + wait]


@pytest.mark.parametrize("url", [ROBOTS, LISTING, LIST])
@pytest.mark.parametrize(
    ("said", "pause"),
    [("301", timedelta(seconds=301)), ("7200", 2 * HOUR), (str(90 * 86_400), 30 * DAY)],
)
@simulated
async def test_a_site_closed_for_repairs_is_left_alone_until_it_says(world, url, said, pause):
    """« Back in two hours »: neither a try in a minute, nor at the next pass. No refusal."""
    world.on(LISTING, says(200, html("Maison")))
    world.on(LIST, says(200, b"<urlset/>"))
    world.on(url, says(503, html("Maintenance"), retry_after=said))
    with pytest.raises(SiteRefusedError) as closed:
        await world.page()
        await world.file()
    until = world.clock.now() + pause
    state = world.state
    assert (state.status, state.refusals) == (SourceStatus.UNREACHABLE, 0)
    assert state.paused_until == until
    assert state.problem == "Ce site est fermé pour le moment et demande de revenir plus tard."
    end = when(until, world.clock.now())
    assert str(closed.value) == f"{state.problem} Scout le laisse tranquille jusqu'à {end}."

    world.take_sent()
    await world.clock.advance(pause - SECOND)
    for _ in range(2):
        with pytest.raises(SiteRefusedError, match="est fermé"):
            await world.page()
        world.restart()
    assert world.take_sent() == []
    await world.clock.advance(SECOND)
    world.on(url, says(200, b"User-agent: *" if url == ROBOTS else html("Maison")))
    assert (await world.page()).url == LISTING


@simulated
async def test_a_name_that_leads_nowhere_gets_one_more_try_too(world):
    for world.hosts in ([], socket.gaierror(8, "unknown")):
        begin = world.clock.now()
        with pytest.raises(SiteUnreachableError):
            await world.page()
        assert world.clock.now() - begin == MINUTE
    assert (world.take_sent(), world.journal) == ([], [])


@simulated
async def test_a_minute_without_a_byte_is_cut(world):
    slow = (59 * SECOND, b"<html>", 59 * SECOND, b"</html>")
    world.on(LISTING, says(200, *slow, after=59 * SECOND))
    assert (await world.page()).text == "<html></html>"
    world.on(LISTING, says(200, *slow, 65 * SECOND, b"."), says(200, html("Maison")))
    await world.page()
    cut = world.store.requests.latest(2)[1]
    silence = cut.ended_at - cut.sent_at - 2 * 59 * SECOND
    assert MINUTE <= silence <= MINUTE + SECOND


@simulated
async def test_five_minutes_in_all_are_enough(world):
    world.on(LISTING, says(200, *(b".", 30 * SECOND) * 9), says(200, *(b".", 30 * SECOND) * 11))
    assert (await world.page()).text == "." * 9
    world.take_sent()
    begin = world.clock.now()
    with pytest.raises(SiteBrokenError, match="trop longue"):
        await world.page()
    assert world.clock.now() - begin == 3 * SECOND + 5 * MINUTE
    assert world.take_sent() == ["/annonces/1"]  # as long the next time: no second try


@simulated
async def test_a_page_beyond_5_mb_is_cut_and_a_file_beyond_100(world):
    piece = bytes(1_000_000)
    world.on(LISTING, says(200, *[piece] * 5), says(200, *[piece] * 5, b".", AssertionError("!")))
    assert len((await world.page()).text) == 5_000_000
    with pytest.raises(SiteBrokenError, match="trop longue"):
        await world.page()
    world.on(LIST, says(200, *[piece] * 6), says(200, *[piece] * 100, b".", AssertionError("!")))
    assert len(await world.file()) == 6_000_000
    world.take_sent()
    with pytest.raises(SiteBrokenError, match="trop longue"):
        await world.file()
    assert world.take_sent() == ["/plan.xml"]


@simulated
async def test_a_small_zip_that_becomes_huge_is_cut_on_the_way(world):
    bomb = gzip.compress(bytes(50_000_000), compresslevel=1)
    world.on(LISTING, says(200, bomb, content_encoding="gzip"))
    tracemalloc.start()
    try:
        with pytest.raises(SiteBrokenError, match="trop longue"):
            await world.page()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 20_000_000


# Copies of the files


@pytest.mark.parametrize(
    ("given", "asked"),
    [
        ({"etag": '"v1"'}, {"if-none-match": '"v1"'}),
        (
            {"last_modified": "Tue, 22 Dec 2026 04:00:00 GMT"},
            {"if-modified-since": "Tue, 22 Dec 2026 04:00:00 GMT"},
        ),
        (
            {"etag": 'W/"v1"', "last_modified": "Tue, 22 Dec 2026 04:00:00 GMT"},
            {"if-none-match": 'W/"v1"', "if-modified-since": "Tue, 22 Dec 2026 04:00:00 GMT"},
        ),
    ],
)
@simulated
async def test_a_file_that_has_not_changed_comes_from_its_copy(world, given, asked):
    world.on(LIST, says(200, b"<url", b"set/>", **given), says(304))
    assert await world.file() == b"<urlset/>"
    for _ in range(2):  # the same Scout, then one that has just started
        assert await world.file() == b"<urlset/>"
        headers = world.sites.requests[-1].headers
        assert {name: headers[name] for name in headers if name.startswith("if-")} == asked
        world.restart()
    assert [status for path, status in world.journal if path == "/plan.xml"] == [200, 304, 304]


@simulated
async def test_a_file_found_at_another_address_has_its_copy_too(world):
    world.on(LIST, says(301, location="/plans/1.xml"))
    world.on(f"{HOME}/plans/1.xml", says(200, b"<urlset/>", etag="v1"), says(304))
    assert [await world.file() for _ in range(2)] == [b"<urlset/>"] * 2
    assert world.sites.requests[-1].headers["if-none-match"] == "v1"


@simulated
async def test_a_file_that_has_changed_replaces_its_copy(world):
    world.on(LIST, says(200, b"1", etag="v1"), says(200, b"2", etag="v2"), says(304))
    assert [await world.file() for _ in range(3)] == [b"1", b"2", b"2"]
    assert world.sites.requests[-1].headers["if-none-match"] == "v2"


def cut_short(clock):
    """A site that announces no length: nothing tells a whole answer from the beginning of one."""

    async def answer():
        response = await says(200, b"<urls", etag="v2")(clock)
        del response.headers["transfer-encoding"]
        return response

    return answer()


@pytest.mark.parametrize(
    "answer", [says(200, b"2"), says(200, b"2", etag='"é"'), cut_short], ids=str
)
@simulated
async def test_without_a_sure_way_to_compare_the_file_comes_in_full_each_time(world, answer):
    world.on(LIST, says(200, b"1", etag="v1"), answer)
    await world.file()
    await world.file()
    await world.file()
    assert "if-none-match" in world.sites.requests[-2].headers
    assert "if-none-match" not in world.sites.requests[-1].headers


@pytest.mark.parametrize(
    "trouble",
    [says(200, b"<urls", httpx2.ReadError("cut"), etag="v2"), says(500), says(403), says(404)],
)
@simulated
async def test_only_a_complete_download_replaces_a_copy(world, trouble):
    world.on(LIST, says(200, b"<urlset/>", etag="v1"), trouble)
    await world.file()
    with pytest.raises(SourceError):
        await world.file()
    await world.clock.advance(DAY)
    world.on(LIST, says(304))
    assert await world.file() == b"<urlset/>"


@simulated
async def test_a_download_cancelled_half_way_leaves_no_trace(world):
    world.on(LIST, says(200, b"<urls", NEVER, etag="v1"))
    task = asyncio.ensure_future(world.web.site(SITE).file(LIST))
    await world.clock.advance(10 * SECOND)
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    assert not world.folder.exists() or list(world.folder.iterdir()) == []


def damage(change):
    def apply(folder):
        (body,) = folder.glob("*.copy")
        (notes,) = folder.glob("*.json")
        change(body, notes)

    return apply


@pytest.mark.parametrize(
    "harm",
    [
        damage(lambda body, notes: body.write_bytes(b"<urls")),
        damage(lambda body, notes: body.unlink()),
        damage(lambda body, notes: notes.unlink()),
        damage(lambda body, notes: notes.write_bytes(b"")),
        damage(lambda body, notes: notes.write_bytes(b"\xff{")),
        damage(lambda body, notes: notes.write_text("[]", encoding="utf-8")),
        damage(lambda body, notes: notes.write_text("{}", encoding="utf-8")),
    ],
)
@simulated
async def test_a_damaged_copy_is_ignored(world, harm):
    world.on(LIST, says(200, b"<urlset/>", etag="v1"))
    await world.file()
    harm(world.folder)
    assert await world.file() == b"<urlset/>"
    assert "if-none-match" not in world.sites.requests[-1].headers
    await world.file()
    assert world.sites.requests[-1].headers["if-none-match"] == "v1"


@simulated
async def test_a_disk_that_refuses_the_copy_does_not_lose_the_file(world):
    world.folder.write_text("not a folder", encoding="utf-8")
    world.on(LIST, says(200, b"<urlset/>", etag="v1"))
    assert [await world.file() for _ in range(2)] == [b"<urlset/>"] * 2


@simulated
async def test_a_disk_that_fills_up_leaves_the_copy_as_it_was(world, monkeypatch):
    world.on(LIST, says(200, b"<urlset/>", etag="v1"), says(200, b"<urlset></urlset>", etag="v2"))
    await world.file()
    before = {path.name: path.read_bytes() for path in world.folder.iterdir()}

    def write_half(path, content):
        with path.open("wb") as file:
            file.write(content[: len(content) // 2])
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(Path, "write_bytes", write_half)
    assert await world.file() == b"<urlset></urlset>"
    assert {path.name: path.read_bytes() for path in world.folder.iterdir()} == before


@simulated
async def test_a_file_not_asked_for_in_30_days_is_removed(world):
    world.clock.computer_sleeps(-900 * DAY)  # what the disk calls today does not count
    kept, left = f"{HOME}/a.xml", f"{HOME}/b.xml"
    for url in (kept, left):
        world.on(url, says(200, b"<urlset/>", etag="v1"), says(304))
        await world.file(url)
    abandoned = world.folder / f"{'0' * 64}.copy.part"  # by a computer switched off
    not_a_copy = world.folder / "autre.txt"
    for path in (abandoned, not_a_copy):
        path.write_bytes(b"<urls")
        os.utime(path, (0, 0))
    for _ in range(3):
        await world.clock.advance(15 * DAY - MINUTE)
        await world.file(kept)
    names = {json.loads(notes.read_bytes())["url"] for notes in world.folder.glob("*.json")}
    assert names == {kept}
    assert len(list(world.folder.iterdir())) == 3
    assert not_a_copy.exists()


# What comes out


@simulated
async def test_a_file_comes_as_it_is_and_a_page_as_a_text(world):
    zipped = gzip.compress(b"<urlset/>")
    world.on(f"{LIST}.gz", says(200, zipped, content_type="application/gzip"))
    world.on(LIST, says(200, zipped, content_encoding="gzip"))
    world.on(LISTING, says(200, html("Été")))
    assert await world.file(f"{LIST}.gz") == zipped
    assert await world.file() == b"<urlset/>"
    assert await world.page() == Page(LISTING, html("Été").decode())


@pytest.mark.parametrize("name", ["gzip", "GZip", "x-gzip"])
@simulated
async def test_a_zipped_answer_is_unzipped_whatever_the_name_of_the_zip(world, name):
    world.on(LISTING, says(200, gzip.compress(html("Maison")), content_encoding=name))
    assert (await world.page()).text == html("Maison").decode()


@pytest.mark.parametrize(
    ("said", "head", "alphabet"),
    [
        ("text/html; charset=UTF-8", "", "utf-8"),
        ("text/html", "", "utf-8"),
        ("text/html", "\ufeff", "utf-8"),
        ("text/html; charset=ISO-8859-1", "", "cp1252"),
        ("text/html;charset='windows-1252'", "", "cp1252"),
        ("text/html; charset=iso-8859-15", "", "iso-8859-15"),
        ("text/html", '<meta charset="iso-8859-1">', "cp1252"),
        ("text/html; charset=utf-8", '<meta charset="iso-8859-1">', "utf-8"),
        ("text/html; charset=inconnu", "", "utf-8"),
        ("text/html", f"<head>{' ' * 5_000}<meta charset='iso-8859-1'></head>", "cp1252"),
        ("text/html", '<meta content="text/html; charset=iso-8859-1">', "cp1252"),
        ("text/html", '<head><script charset="iso-8859-1"></script></head>', "utf-8"),
        ("text/html", '<head></head><meta charset="iso-8859-1">', "utf-8"),
    ],
)
@simulated
async def test_accents_and_euros_come_out_whole(world, said, head, alphabet):
    text = f"{head}<p>Maison rénovée à 350 000 €</p>"
    world.on(LISTING, says(200, text.encode(alphabet), content_type=said))
    assert (await world.page()).text == text.removeprefix("\ufeff")


@simulated
async def test_half_a_letter_does_not_lose_the_page(world):
    world.on(LISTING, says(200, b"<p>Maison r\xe9nov\xc3"))
    assert (await world.page()).text == "<p>Maison r\ufffdnov\ufffd"


@pytest.mark.parametrize(
    ("status", "page_error"),
    [
        (404, PageGoneError),
        (410, PageGoneError),
        (400, SiteChangedError),
        (418, SiteChangedError),
        (300, SiteChangedError),
        (302, SiteChangedError),
        (304, SiteChangedError),
    ],
)
@simulated
async def test_what_is_not_there(world, status, page_error):
    world.on(LISTING, says(status))
    with pytest.raises(page_error, match=r"[Cc]e site"):
        await world.page()
    with pytest.raises(page_error, match=r"[Cc]e site"):
        await world.results(LISTING)
    with pytest.raises(SiteChangedError, match="Ce site"):
        await world.file(LISTING)


@simulated
async def test_an_answer_zipped_in_another_way_is_not_understood(world):
    world.on(LISTING, says(200, b"\x8b\x02\x80", content_encoding="br"))
    with pytest.raises(SiteChangedError):
        await world.page()


# The object itself


@simulated
async def test_closing_twice_does_no_harm(world):
    web = Web(world.store, world.folder, SearchSettings(), world.clock)
    await web.close()
    await web.close()


def test_a_site_has_only_one_door(world):
    assert world.web.site(SITE) is world.web.site(replace(SITE)) is not world.web.site(OTHER)


@simulated
async def test_a_site_whose_pause_could_not_be_kept_is_not_opened(world):
    world.store.sources.register([OTHER])
    with pytest.raises(ValueError, match="not registered"):
        await world.page()
    assert world.take_sent() == []


@simulated
async def test_what_is_shown_to_the_user_holds_no_code(world):
    """Nor the name of the site: it is always written in front."""
    world.restart(max_pages_per_source_per_day=9)
    world.on(ROBOTS, rules("Disallow: /prive"))
    messages = {}
    for answer in (says(404), says(500), says(200, bytes(6_000_000)), says(418), says(403)):
        world.on(LISTING, answer)
        for url in (LISTING, f"{HOME}/prive"):
            with pytest.raises(SourceError) as error:
                await world.page(url)
            messages[str(error.value)] = type(error.value)
    world.restart(max_pages_per_source_per_day=1)
    await world.clock.advance(DAY)
    world.on(LISTING, says(200, html("Maison")))
    await world.page()
    with pytest.raises(DailyLimitError) as error:
        await world.page()
    messages[str(error.value)] = DailyLimitError
    assert len(messages) == 7
    for message in messages:
        assert "ce site" in message.lower() and "Exemple" not in message
        assert not {"404", "418", "500", "403", "HTTP"} & set(message.split())
        assert message.count(". ") <= 1 and message.endswith(".")
