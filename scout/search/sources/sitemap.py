"""Site maps: the lists of addresses that a site publishes for robots."""

import asyncio
import gzip
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from io import BytesIO
from itertools import chain
from typing import BinaryIO, TypeVar
from urllib.parse import urlsplit
from xml.parsers import expat

from scout.core.errors import SiteChangedError
from scout.core.listing import ListingDraft
from scout.core.state import SourceInfo
from scout.search.sources.base import Fetch, Page, Survey, Target

_UNREADABLE = (
    "La liste des annonces de ce site est illisible ou incomplète. Scout réessaiera au prochain"
    " passage. Si ce message reste, mettez Scout à jour."
)
_CHANGED = (
    "Ce site ne présente plus ses annonces de la même façon, et Scout ne les trouve plus."
    " Mettez Scout à jour."
)

T = TypeVar("T")

_MEGABYTE = 1_000_000
_LARGEST = 200  # megabytes, once unzipped
_DEEPEST = 10  # tags inside tags. An ordinary file has five at most
_MOST = 1_000_000  # addresses on a site. The largest one so far has a hundred thousand
_LONGEST = 2_048  # characters in an address, as sitemaps.org asks
_MOST_FILES = 500  # at three seconds each, already half an hour


@dataclass(frozen=True, slots=True)
class Sitemap:
    """What one file holds: pages, or other files when it is an index.

    Not their dates (``lastmod``): many sites change them every day for nothing.
    """

    is_index: bool
    addresses: tuple[str, ...]
    # What some sites write under the first picture of an address: « Maison à vendre, 312 000 € ».
    titles: Mapping[str, str]


def read_sitemap(body: bytes) -> Sitemap:
    """Read a site map or an index, zipped or not. Any fault is a ``SiteChangedError``.

    - Forty thousand addresses and 30 MB are ordinary: about a second, and not many
      times the size of the file in memory.
    - Complete or nothing: a file that ends before its last tag, holds no address, or
      is a web page is refused. Listings missing from it would be taken for withdrawn.
    - Hostile files do no harm: a small zip that becomes huge stops at 200 MB or at a
      million addresses, an XML that defines its own entities is refused.
    - Addresses come out as a browser would use them: « &amp; » is « & », spaces and
      line breaks around are dropped. Only ``http`` and ``https`` ones are kept, of 2 048
      characters at most. The other languages of a page (``xhtml:link``) don't count.
    - The rule wants nothing before the first tag, and some sites leave an empty line there.
    """
    zipped = body.startswith(b"\x1f\x8b")
    reader = _Reader()
    try:
        with gzip.open(BytesIO(body)) if zipped else BytesIO(body) as file:
            reader.read(file)
    except (ValueError, OSError, EOFError, zlib.error, expat.ExpatError) as error:
        raise SiteChangedError(_UNREADABLE) from error
    return Sitemap(reader.is_index, tuple(reader.addresses), reader.titles)


class SitemapSource:
    """A source whose site publishes the whole list of its listings in site maps.

    Such a site only has to say where its files are, and how to read an address and
    a page: see ``safti.py``.
    """

    info: SourceInfo
    lists: tuple[str, ...]  # its files. In an index, those that ``follows`` accepts
    numbered = False  # whether its references are numbers that grow with time
    mixed = False  # whether one of its files may well hold no listing for sale

    def follows(self, url: str) -> bool:
        """Whether to read this file of an index. All of them, unless the site mixes others."""
        return True

    def read_address(self, url: str) -> ListingDraft | None:
        raise NotImplementedError

    def read_entry(self, url: str, title: str) -> ListingDraft | None:
        """All that the list says of one listing. ``title`` is empty for most sites."""
        return self.read_address(url)

    def read_page(self, page: Page) -> ListingDraft:
        raise NotImplementedError

    async def discover(self, target: Target, fetch: Fetch) -> Survey:
        """Read every file, then every address, and keep what the target wants.

        - One file missing or faulty, and the whole survey fails. So does a list in which
          ``read_address`` knows no address: the site has changed them. For a ``mixed``
          site, that is when no file has any.
        - An index leads to files, never to another index. A file is read once.
        - The same listing in two files, or twice in one, counts once.
        - An address on another site is not a listing of this one.
        - ``unplaced`` counts the listings whose town ``target.towns`` does not know.
        - The reading happens in a thread: the loop goes on beating.
        """
        files: dict[str, Sitemap] = {}
        waiting = list(dict.fromkeys(self.lists))
        for url in waiting:  # an index adds its files to the end
            held = await asyncio.to_thread(read_sitemap, await fetch.file(url))
            if not held.is_index:
                files[url] = held
                if sum(len(one.addresses) for one in files.values()) > _MOST:
                    raise SiteChangedError(_UNREADABLE) from ValueError("too many addresses")
                continue
            followed = [inner for inner in held.addresses if self.follows(inner)]
            if not followed or url not in self.lists:
                raise SiteChangedError(_CHANGED) from LookupError(f"index without a file: {url}")
            waiting += [inner for inner in dict.fromkeys(followed) if inner not in waiting]
            if len(waiting) > _MOST_FILES:
                raise SiteChangedError(_UNREADABLE) from ValueError("too many files")
        return await asyncio.to_thread(self._sort, files, target)

    def _sort(self, files: dict[str, Sitemap], target: Target) -> Survey:
        host = urlsplit(self.info.home).netloc.removeprefix("www.")
        own = tuple(
            f"{start}{host}/" for start in ("https://www.", "https://", "http://www.", "http://")
        )

        def read(entry: tuple[str, str]) -> ListingDraft | None:
            return self.read_entry(*entry) if entry[0].startswith(own) else None

        entries = {
            url: [(address, held.titles.get(address, "")) for address in held.addresses]
            for url, held in files.items()
        }
        if self.mixed:
            entries = {"any file": list(chain.from_iterable(entries.values()))}
        for url, held in entries.items():
            if not any(map(read, held)):
                raise SiteChangedError(_CHANGED) from LookupError(f"no listing known in {url}")
        leads: list[ListingDraft] = []
        listed = unplaced = 0
        answers: dict[tuple[str | None, ...], tuple[bool, bool]] = {}
        for lead in distinct(chain.from_iterable(entries.values()), read):
            known = lead.known
            place = (known.kind, known.insee, known.city, known.postcode)  # all ``wants`` looks at
            if place not in answers:  # finding a town is slow, and one may have hundreds of them
                answers[place] = bool(target.towns.of(known)), target.wants(lead)
            is_placed, is_wanted = answers[place]
            listed += 1
            unplaced += not is_placed
            if is_wanted:
                leads.append(lead)
        if self.numbered:
            leads.sort(key=age)
        return Survey(leads=tuple(leads), listed=listed, unplaced=unplaced)


def distinct(
    entries: Iterable[T], read: Callable[[T], ListingDraft | None]
) -> Iterator[ListingDraft]:
    """The listings among these addresses, each one once, in the order of the file."""
    seen: set[str] = set()
    for lead in map(read, entries):
        if lead is not None and lead.external_id not in seen:
            seen.add(lead.external_id)
            yield lead


def age(lead: ListingDraft) -> tuple[int, str]:
    """To sort references that grow with time: « 1520264 », or « 1520264-5 ».

    Two numbers of the same length compare as texts.
    """
    number = lead.external_id.partition("-")[0]
    return len(number), number


class _Reader:
    """Listens to the XML parser, and keeps the addresses. What is wrong is a ``ValueError``."""

    def __init__(self) -> None:
        self.is_index = False
        self.addresses: list[str] = []
        self.titles: dict[str, str] = {}
        self._depth = 0
        self._loc = ""  # the name of this tag: some files put a prefix
        self._address = self._title = ""  # of the entry being read
        self._text: list[str] = []  # since the last tag

    def read(self, file: BinaryIO) -> None:
        parser = expat.ParserCreate()
        parser.buffer_text = True
        parser.StartDoctypeDeclHandler = self._refuse
        parser.StartElementHandler = self._start
        parser.EndElementHandler = self._end
        parser.CharacterDataHandler = self._text.append
        is_blank = True
        for _ in range(_LARGEST):
            piece = held = file.read(_MEGABYTE)
            if is_blank:
                piece = held.lstrip()
                is_blank = not piece
            parser.Parse(piece, not held)
            if not held:
                break
        else:
            raise ValueError(f"more than {_LARGEST} MB")
        if not self.addresses:
            raise ValueError("no address")

    def _refuse(self, name: str, *_: object) -> None:
        """Web pages have a DOCTYPE. In a site map, it could only define entities."""
        raise ValueError(f"<!DOCTYPE {name[:40]}>")

    def _start(self, tag: str, _: dict[str, str]) -> None:
        self._depth += 1
        self._text.clear()
        if self._depth == 1:
            prefix, colon, name = tag.rpartition(":")
            if name not in ("urlset", "sitemapindex"):
                raise ValueError(f"not a site map: <{tag[:40]}>")
            self.is_index = name == "sitemapindex"
            self._loc = f"{prefix}{colon}loc"
        elif self._depth == 2:
            self._address = self._title = ""
        elif self._depth > _DEEPEST:
            raise ValueError("too many tags inside each other")

    def _end(self, tag: str) -> None:
        self._depth -= 1
        if self._depth == 1:
            self._keep()
        elif self._depth == 2 and tag == self._loc:
            self._address = "".join(self._text).strip()
        elif self._depth == 3 and tag == "image:title" and not self._title:
            self._title = " ".join("".join(self._text).split())

    def _keep(self) -> None:
        address, title = self._address, self._title
        if not address.startswith(("https://", "http://")) or len(address) > _LONGEST:
            return
        self.addresses.append(address)
        if len(self.addresses) > _MOST:
            raise ValueError("too many addresses")
        if title and len(title) <= _LONGEST:
            self.titles[address] = title
