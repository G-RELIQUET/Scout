"""What a reader of agency sites is, and the source that it makes of one of them.

A network has a file of its own in ``scout.search.sources``. An agency shares its reader with
all those whose sites come from the same software, or from anywhere.
"""

import asyncio
import re
from collections import Counter
from collections.abc import AsyncIterator, Iterable
from dataclasses import replace
from itertools import islice
from typing import Protocol
from urllib.parse import parse_qsl, urljoin, urlsplit

from scout.core.agency import Clues
from scout.core.errors import (
    DailyLimitError,
    PageClosedError,
    PageGoneError,
    SiteChangedError,
    SoldError,
)
from scout.core.french import bare
from scout.core.listing import Kind, ListingDraft
from scout.core.state import SourceInfo
from scout.search.sources.base import CHANGED, Fetch, Page, Source, Survey, Target
from scout.search.sources.sitemap import SitemapSource, age, distinct, read_sitemap
from scout.search.sources.structured import one_line, read_html

MOST_PAGES = 40
"""In one list. The largest agency seen so far has twenty."""

MOST_TRIES = 6
"""Pages opened for a first look. Two are enough, unless sold homes come first."""
LONGEST = 300
"""Characters of an address, without the name of its site: a real one has 160 at most."""
_MOST_LINKS = 5_000  # of one page: a real one has 3 300 at most

_PAGE_NAMES = frozenset({"page", "p", "pg", "paged"})
_DRAWN = re.compile(r"twbsPagination\(\s{0,9}\{(.{0,900})", re.S)
"""How a common program is told to draw the links to the other pages of a list."""
_LAST = re.compile(r"\btotalPages\W{1,4}(\d{1,4})\b")
_WAY = re.compile(r"""\bhref\W{0,3}["']([^"'#{]{0,200})\{\{\w{1,12}\}\}([^"'#{]{0,200})["']""")
"""« ?page={{number}}&tri=prix »."""
_HOMES = "(?:annonces?|biens?|resultats?|offres?|proprietes?|logements?|maisons?|appartements?)"
_COUNTED = re.compile(
    rf"\b(?:{_HOMES} \d{{1,4}} au? (\d{{1,4}}) sur (\d{{1,5}})"
    rf"|\d{{1,4}} au? (\d{{1,4}}) sur (\d{{1,5}}) {_HOMES}|page (\d{{1,3}}) sur (\d{{1,3}}))\b"
)


class Reader(Protocol):
    """One way to read the sites of agencies. Without memory: it serves for all of them."""

    key: str  # "netty", kept in the database

    def knows(self, home: Page) -> bool:
        """Whether this site comes from its software, by its home page."""
        ...

    async def look(self, info: SourceInfo, home: Page, fetch: Fetch) -> Clues | None:
        """Where the homes for sale are, tried on a few of them. None: this reader finds none.

        It answers with ``Clues`` only once ``source`` has read two listings with the
        essential: a price, an area and a town. One is enough on a site that has a single one
        for sale. The area may be only in the description (``tells_area``). Three pages of
        listings at most when the software says where they are, ten when everything has to be
        guessed.

        What goes wrong with the site as a whole comes out: ``SiteRefusedError``,
        ``SiteUnreachableError``, ``DailyLimitError``. A page that is gone, closed by
        ``robots.txt`` or unreadable is only one more that says nothing.
        """
        ...

    def source(self, info: SourceInfo, clues: Clues) -> Source:
        """This site, read from then on like any other: most often an ``AgencySource``."""
        ...


class AgencySource(SitemapSource):
    """The site of one agency. Its reader only has to say how an address and a page are read.

    On top of the rules of ``Source``, for every reader
    - Only homes for sale: a rental, a shop, an office or a holiday let is ``NoHomeError``.
    - An address says no more than what is sure: a town when its postcode is there too, or
      when it stands where the software always writes it. Most say nothing, and Scout opens
      these pages all the same: the agency is around there, and has few of them.
    - ``external_id`` is the reference in the address when there is a plain one, else its path.
    - Nothing on the page is taken for a field unless its label is there. A figure found alone
      in a sentence is left to Claude.
    """

    mixed = True  # an agency may have nothing for sale in one of its files

    def __init__(self, info: SourceInfo, clues: Clues) -> None:
        self.info = info
        self.clues = clues
        self.lists = clues.maps

    async def discover(self, target: Target, fetch: Fetch) -> Survey:
        """From its site maps, else from its lists, followed to their last page.

        ``unplaced`` is always 0: nothing is left aside for want of a town (``Target.local``).
        Lists take half of the daily limit at most, but a survey that has begun goes to its end.
        """
        if self.clues.maps:
            return replace(await super().discover(target, fetch), unplaced=0)
        if not fetch.results_left():
            raise DailyLimitError(
                "Scout garde la moitié de ses pages du jour pour les annonces elles-mêmes."
                " La liste de ce site attendra demain."
            )
        leads: dict[str, ListingDraft] = {}
        for first in self.clues.lists:
            async for page in self._pages_of(first, fetch):
                for lead in await asyncio.to_thread(self.read_list, page):
                    leads.setdefault(lead.external_id, lead)
        if not leads:
            raise SiteChangedError(CHANGED) from LookupError("no listing in any of its lists")
        # Most lists show the latest first. In a survey it comes last.
        wanted = [lead for lead in reversed(leads.values()) if target.wants(lead)]
        if self.numbered:
            wanted.sort(key=age)
        return Survey(leads=tuple(wanted), listed=len(leads))

    def read_entry(self, url: str, title: str) -> ListingDraft | None:
        return self.read_address(secure(url))

    def read_list(self, page: Page) -> list[ListingDraft]:
        """The listings that a page of a list shows, each one once.

        A reader that knows how the cards are made adds what they say: price, town, area.
        """
        return list(distinct(links(page), self.read_address))

    def next_page(self, page: Page, first: str, number: int) -> str | None:
        """The address of page ``number`` of the list that begins at ``first``. None: no more."""
        return next_page(page, first, number)

    async def _pages_of(self, first: str, fetch: Fetch) -> AsyncIterator[Page]:
        url: str | None = first
        seen: set[str] = set()
        while url is not None and url not in seen:
            if len(seen) >= MOST_PAGES:
                raise SiteChangedError(CHANGED) from LookupError(f"{MOST_PAGES} pages, and no end")
            seen.add(url)
            page = await fetch.results(url)
            yield page
            url = await asyncio.to_thread(self.next_page, page, first, len(seen) + 1)
        if await asyncio.to_thread(goes_on, page):
            # All those of its other pages would be taken for withdrawn.
            raise SiteChangedError(CHANGED) from LookupError("a list that says it goes on")


async def is_readable(source: AgencySource, fetch: Fetch, *, placed: bool = True) -> bool:
    """Whether two of its listings come out with the essential, or the only one for sale.

    For a program whose map, or whose lists, are always at the same place. A home that is sold
    says nothing of its reader, but a second page that fails is one too many. ``placed=False``
    for a program that does not always give the town: an area or a town is then enough.
    """
    try:
        leads = await asyncio.to_thread(_in_turn, await _published(source, fetch))
    except (SiteChangedError, PageGoneError, PageClosedError):
        return False
    good, failed, on_sale = 0, 0, len(leads)
    for lead in leads[:MOST_TRIES]:
        try:
            page = await fetch.page(lead.url or "")
            draft = await asyncio.to_thread(source.read_page, page)
        except SoldError:
            on_sale -= 1
        except (PageGoneError, PageClosedError, SiteChangedError):
            failed += 1
        else:
            signs = (draft.known.city is not None, tells_area(draft))
            is_good = draft.known.price and (all(signs) if placed else any(signs))
            good, failed = (good + 1, failed) if is_good else (good, failed + 1)
        if good >= min(2, on_sale) or failed > 1:
            break
    return 0 < good >= min(2, on_sale)


async def _published(source: AgencySource, fetch: Fetch) -> Iterable[ListingDraft]:
    """The listings of its map, else those that its first lists show: a few are enough."""
    if source.lists:
        body = await fetch.file(source.lists[0])
        found = await asyncio.to_thread(read_sitemap, body)
        return distinct(found.addresses, lambda url: source.read_entry(url, ""))
    leads: dict[str, ListingDraft] = {}
    for first in source.clues.lists:
        if len(leads) < MOST_TRIES:
            for lead in await asyncio.to_thread(source.read_list, await fetch.results(first)):
                leads.setdefault(lead.external_id, lead)
    return leads.values()


def tells_area(draft: ListingDraft) -> bool:
    """In a field, or in its description. « 112 m² » in a sentence may be that of the garden: it
    is no fact, and it proves all the same that the page is that of a home."""
    known = draft.known
    in_words = re.search(r"\d ?m(?:²|2\b)", draft.description or "", re.I)
    return bool(known.living_area or known.land_area or in_words)


def _in_turn(found: Iterable[ListingDraft]) -> list[ListingDraft]:
    """One listing of each kind, the most common first, then a second one of each.

    The latest references first: an old listing may well be of a home that is sold. Without the
    sales of a special form: some of them have no price.
    """
    leads = [lead for lead in found if not lead.known.sale_forms]
    many = Counter(lead.known.kind for lead in leads)
    before: Counter[Kind | None] = Counter()
    turns = []
    for lead in sorted(leads, key=_reference, reverse=True):
        kind = lead.known.kind
        turns.append((before[kind], -many[kind], lead))
        before[kind] += 1
    return [lead for _, _, lead in sorted(turns, key=lambda turn: turn[:2])]


def _reference(lead: ListingDraft) -> int:
    return int(re.sub(r"\D", "", lead.external_id) or 0)


def links(page: Page) -> list[str]:
    """Every address of its own site that a page leads to, in its order, each one once."""
    return list(dict.fromkeys(url for url, _ in named_links(page)))


def named_links(page: Page, tag: str = "a", holds: str = "href") -> list[tuple[str, str]]:
    """The same, with the words of each link: « Nos biens à vendre ». Some sites make theirs with
    buttons: « <button data-link="/acheter"> »."""
    soup = read_html(page.text)
    base = soup.find("base", href=True)
    start = urljoin(page.url, base["href"]) if base else page.url
    host, found = host_of(page.url), []
    for link in soup.find_all(tag, attrs={holds: True}, limit=_MOST_LINKS):
        try:
            url = secure(urljoin(start, link[holds].strip()).partition("#")[0])
            is_ours = url.startswith("https://") and host_of(url) == host
        except ValueError:  # « http://[ » is no address
            continue
        if is_ours:
            found.append((url, one_line(link)))
    return found


def next_page(page: Page, first: str, number: int) -> str | None:
    """Page ``number`` of the list that begins at ``first``, when this page leads there.

    « ?page=2 », « /page/2/ », « /page-2 », « /2 »… or the link that the site itself calls next.
    Where the link « 2 » leads to « ?page=1 », the site counts from 0.
    """
    soup = read_html(page.text)
    named = soup.select_one('a[rel~="next"][href], link[rel~="next"][href]')
    if named:
        url = secure(urljoin(page.url, named["href"].strip()).partition("#")[0])
        return url if host_of(url) == host_of(page.url) else None
    pages = [(page_number(url, first), url, words) for url, words in named_links(page)]
    ahead = Counter(  # what each link says, less what its address does
        int(said[0]) - found
        for found, _, words in pages
        if found is not None and (said := re.search(r"(?<!\d)\d{1,3}\Z", words))
    )
    wanted = number - 1 if ahead[1] > ahead[0] else number
    return next((url for found, url, _ in pages if found == wanted), _drawn_page(page, number))


def _drawn_page(page: Page, number: int) -> str | None:
    """The same, when its links are only drawn once the page is shown: their address is written in
    the page all the same."""
    for options in islice(_DRAWN.findall(page.text), 3):
        last, way = _LAST.search(options), _WAY.search(options)
        if last and way and number <= int(last[1]):
            url = secure(urljoin(page.url, f"{way[1]}{number}{way[2]}"))
            return url if host_of(url) == host_of(page.url) else None
    return None


def goes_on(page: Page) -> bool:
    """Whether a list says that it has more than what it shows: « Annonces 1 à 12 (sur 105) »,
    « Page 1 sur 22 ». When no link leads there, only a program does, and Scout runs none."""
    said = _COUNTED.finditer(bare(read_html(page.text).get_text(" ")))
    counts = (tuple(map(int, filter(None, one.groups()))) for one in said)
    return any(shown < last for shown, last in counts)


def page_number(url: str, first: str) -> int | None:
    """Which page of the list that begins at ``first`` this address leads to. None: no page of
    this list."""
    one, start = urlsplit(url), urlsplit(first)
    asked, always = dict(parse_qsl(one.query)), dict(parse_qsl(start.query))
    path, base = one.path.rstrip("/").lower(), start.path.rstrip("/").lower()
    if path == base:
        numbers = {asked.pop(name) for name in _PAGE_NAMES & asked.keys()}
        always = {name: value for name, value in always.items() if name not in _PAGE_NAMES}
        number = numbers.pop() if len(numbers) == 1 else ""
    else:
        base = base.removesuffix(".html").removesuffix(".htm")
        end = re.fullmatch(rf"{re.escape(base)}[/-](?:page|p)?[/-]?(\d+)(?:\.html?)?", path)
        number = end[1] if end else ""
    return int(number) if asked == always and re.fullmatch(r"\d{1,3}", number) else None


def secure(url: str) -> str:
    """Scout only opens ``https``, and some sites still write their own addresses without it."""
    return f"https://{url[7:]}" if url.startswith("http://") else url


def own_path(url: str, info: SourceInfo) -> str | None:
    """What follows the name of the site in one of its addresses.

    None: it is on another one, or far longer than any real one, only to be slow to read.
    """
    site, _, path = url.removeprefix("https://").partition("/")
    is_own = site.lower().removeprefix("www.") == host_of(info.home)
    return path if is_own and len(path) <= LONGEST else None


def host_of(url: str) -> str:
    """« agence.example » for any address of « www.agence.example »."""
    return urlsplit(url).netloc.lower().removeprefix("www.")
