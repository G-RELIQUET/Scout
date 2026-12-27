"""The site of an agency that no other reader knows: where its homes for sale are.

Nobody told Scout how such a site is made. It goes by what most of them have in common: a site
map, a link « Acheter », and addresses made alike for all the listings. Addresses that look
alike are a family, and what they share is a shape:

- « * » is anything within one folder, « @ » a word such as « maison » or « t3 »;
- « # » is the reference of the listing, which becomes its ``external_id``;
- « ?ref » names the part of the query that does the same.

« /annonces/*-# » stands for « /annonces/maison-nantes-1204 », and « /bien.html?ref » for
« /bien.html?ref=1204 ». What the agency adds tomorrow will have the same shape. The next
article of its blog will not.
"""

import asyncio
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import chain, islice
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

from scout.core.agency import Clues
from scout.core.errors import PageClosedError, PageGoneError, SiteChangedError
from scout.core.french import bare
from scout.core.geo import load_towns, name_key
from scout.core.listing import Channel, Kind, ListingDraft, Origin
from scout.core.state import SourceInfo
from scout.search.local.anypage import read_any
from scout.search.local.base import (
    MOST_PAGES,
    AgencySource,
    goes_on,
    named_links,
    next_page,
    own_path,
    page_number,
    secure,
    tells_area,
)
from scout.search.sources.base import GONE, Fetch, Page
from scout.search.sources.sitemap import read_sitemap
from scout.search.sources.structured import read_html
from scout.search.sources.text import facts

_MOST_FILES = 4  # site maps, their index included
_MOST_NAMED = 500  # in an index. A survey refuses more
_MOST_LISTS = 3
_MOST_ADDRESSES = 100_000  # to put in families, in three seconds. The largest site has 87 000
_MOST_OPENED = 10  # listings

_KINDS = {
    "maison": Kind.HOUSE,
    "maisons": Kind.HOUSE,
    "appartement": Kind.APARTMENT,
    "appartements": Kind.APARTMENT,
    "studio": Kind.APARTMENT,
    "studios": Kind.APARTMENT,
    "terrain": Kind.LAND,
    "terrains": Kind.LAND,
    "immeuble": Kind.BUILDING,
    "immeubles": Kind.BUILDING,
}
# All these are compared with ``bare`` words.
_HOMES = (
    r"maisons?|appartements?|appart|studios?|terrains?|immeubles?|villas?|duplex|triplex|lofts?"
    r"|longeres?|pavillons?|chalets?|manoirs?|chateaux?|fermes?|fermettes?|demeures?|pieces?"
    r"|chambres?|[tf][1-9]"
)
_SALES = r"ventes?|vendre|achats?|acheter"
_RENTALS = r"locations?|louer|rentals?"
_HOME = re.compile(rf"\b(?:{_HOMES})\b")
_SALE = re.compile(rf"\b(?:{_SALES})\b")
_LISTING = re.compile(
    r"\b(?:biens?|annonces?|offres?|proprietes?|property|properties|details?|fiches?|produits?"
    r"|products?|listings?|estate|immobilier|catalogue|ancien|transactions?|mandats?)\b"
)
_ELSEWHERE = re.compile(
    r"\b(?:blog|actualites?|actus?|articles?|news|conseils?|guides?|agences?|equipe|contact"
    r"|estimations?|estimer|avis|temoignages?|quartiers?|villes?|cit(?:y|ies)|tags?|types?"
    r"|categor(?:y|ies?)|authors?|auteurs?|alertes?|secteurs?|residences?|pages?|syndic|gestion"
    r"|gerer|agents?|conseillers?|realisations?|projets?|services?|programmes?|neufs?"
    r"|recrutement|emplois?|parkings?|locaux|commerces?|bureaux|fonds|honoraires?|tarifs?"
    r"|baremes?)\b"
)
_FOR_RENT = re.compile(rf"(?:\A|\ba )(?:{_RENTALS})\b")
_NO_HOME = re.compile(  # when a folder begins with it
    r"(?:biens? )?(?:vendue?s?|louee?s?)\b|sous (?:compromis|offre)\b"
    r"|(?:parkings?|garages?|box|stationnements?|caves?|local|locaux|commerces?|bureaux?|entrepots?"
    r"|fonds|murs (?:a|et|fonds|commerciaux)|programmes?|immobilier (?:d ?)?(?:entreprise|pro"
    r"|professionnel))\b"
)
# Anywhere in a folder, and only with nothing but a figure after it: « maison-vendu-44190-clisson ».
# « Appartement vendu loué » and « appartement loué » are for sale, with their tenant.
_TAKEN = re.compile(
    rf"\b(?:{_HOMES}) (?:vendue?s?|locations?)(?=\Z| \d{{4}}| ref\b| par nos soins\b)"
)
_OPENING = re.compile(rf"(?:(?:\d{{1,12}}|a|de|nos|ref|{_SALES}) )*")
_BUILDER = re.compile(r"\b(?:constructeurs?|promoteurs?)\b")

# And these with addresses and pages, as they are.
_REFERENCE = r"(?:\d|[a-z]{1,9}\d\d)[a-z\d]{0,15}"  # « 1204 », « vm1204 », « 1204B12 »
_NAMES_ONE = re.compile(
    r"id\Z|^(?:id|ref|cle|num)|annonce|bien|mandat|fiche|property|produit", re.I
)
_LANGUAGE = re.compile(r"[a-z]{2}", re.I)
_ENDING = re.compile(r"\.(?:html?|php|aspx?)\Z", re.I)
_SCRIPT = re.compile(r"\A/index\.php(?=/.)", re.I)
_PAGED = re.compile(r"/(?:page|p)[-/=]?\d{1,4}(?:\.html?)?/?\Z", re.I)


class Generic:
    """The last resort: it knows every site, and reads those it can make sense of."""

    key = "generic"

    def knows(self, home: Page) -> bool:
        return True

    async def look(self, info: SourceInfo, home: Page, fetch: Fetch) -> Clues | None:
        """Eighteen requests at the very most: ``robots.txt``, four site maps, three lists and
        ten listings."""
        return await _Visit(info, home, fetch).learn()

    def source(self, info: SourceInfo, clues: Clues) -> "GenericSource":
        return GenericSource(info, clues)


class GenericSource(AgencySource):
    """A site whose listings are known by the shape of their address, and by nothing else."""

    def __init__(self, info: SourceInfo, clues: Clues) -> None:
        super().__init__(info, clues)
        self._shapes = tuple(map(_Shape, clues.shapes))
        self.numbered = all(shape.has_reference for shape in self._shapes)

    def read_address(self, url: str) -> ListingDraft | None:
        if own_path(url, self.info) is None or not _may_be_a_home(url):
            return None
        found = next(filter(None, (shape.id_of(url) for shape in self._shapes)), None)
        if found is None:
            return None
        folders = _folders(url)
        return ListingDraft(
            source=self.info.key,
            external_id=found,
            channel=Channel.SITE,
            url=url,
            facts=facts(Origin.ADDRESS, kind=_kind(folders), **_place(folders)),
        )

    def read_page(self, page: Page) -> ListingDraft:
        lead = self.read_address(page.url)
        if lead is None:
            raise PageGoneError(GONE)
        return read_any(page, source=self.info.key, external_id=lead.external_id)

    def next_page(self, page: Page, first: str, number: int) -> str | None:
        """Many sites have a way of their own to number their pages: « /r16-i2-acheter.html »."""
        return next_page(page, first, number) or next(
            (
                url
                for url, words in named_links(page)
                if words == str(number)
                and _start(url) == _start(first)
                and re.search(rf"(?<!\d){number}(?!\d)", url)
                and self.read_address(url) is None
            ),
            None,
        )


class _Shape:
    """A shape, to be compared with addresses."""

    def __init__(self, text: str) -> None:
        path, _, self._name = text.partition("?")
        self.has_reference = "#" in path or bool(self._name)
        wild = {
            "/*": "/[^/]+",  # the last folder, or « /vente/ » would be a listing too
            "*": "[^/]*",
            "@": f"(?:{_HOMES})",
            "#": f"(?P<reference>{_REFERENCE})",
        }
        pieces = re.split(r"(/\*\Z|[*@#])", path)
        self._path = re.compile(
            "".join(wild.get(piece) or re.escape(piece) for piece in pieces) + "/?", re.I
        )

    def id_of(self, url: str) -> str | None:
        """What tells this listing from the others. None when its address has another shape."""
        path = _path(url)
        found = self._path.fullmatch(path)
        if found is None:
            return None
        if self._name:
            return dict(parse_qsl(urlsplit(url).query)).get(self._name)
        return found.groupdict().get("reference") or path.strip("/")


@dataclass(frozen=True, slots=True)
class _Family:
    shape: str
    members: tuple[str, ...]
    promise: int


class _Visit:
    """One look at a site: what it opens, what it learns there, and what is worth keeping."""

    def __init__(self, info: SourceInfo, home: Page, fetch: Fetch) -> None:
        self.info = info
        self.home = home
        self.fetch = fetch
        self.maps: dict[str, list[str]] = {}  # the site maps opened, with their addresses
        self.asked: set[str] = set()
        self.files: list[str] = []  # all that ``robots.txt`` and the indexes name
        self.lists: dict[str, Page] = {}
        self.links: dict[str, list[str]] = {}  # the addresses on the home page and on the lists
        self.words: dict[str, list[str]] = {}  # and the words that lead to each
        self.opened = 0  # listings

    async def learn(self) -> Clues | None:
        if await asyncio.to_thread(_builds_houses, self.home):
            return None
        await self._open_maps()
        await self._note(self.home)
        await self._open_lists()
        for family in await asyncio.to_thread(self._families):
            read = await self._read_some(family)
            if read:
                return await asyncio.to_thread(self._conclude, family.shape, read)
        return None

    # What the site publishes

    async def _open_maps(self) -> None:
        """Those that ``robots.txt`` names, else those that most sites have."""
        root = urljoin(self.home.url, "/")
        rules = (await self._file(f"{root}robots.txt") or b"").decode("utf-8", "replace")
        lines = (line.partition(":") for line in rules.splitlines())
        await self._open_best([url for key, _, url in lines if key.strip().lower() == "sitemap"])
        for name in ("sitemap.xml", "sitemap_index.xml", "wp-sitemap.xml"):
            if not self.maps:
                await self._open_map(root + name)

    async def _open_best(self, files: Sequence[str]) -> None:
        """« property-sitemap.xml » rather than « post-sitemap.xml »."""
        files = [secure(url.strip()) for url in files[:_MOST_NAMED]]
        self.files += files
        best = max(map(_promise_of_file, files), default=0)
        for url in files:
            if _promise_of_file(url) == best:
                await self._open_map(url)

    async def _open_map(self, url: str) -> None:
        if url in self.asked or len(self.asked) >= _MOST_FILES:
            return
        self.asked.add(url)
        body = await self._file(url)
        try:
            held = await asyncio.to_thread(read_sitemap, body or b"")
        except SiteChangedError:
            return
        if held.is_index:
            await self._open_best(held.addresses)
        else:
            self.maps[url] = [secure(one) for one in held.addresses]

    async def _file(self, url: str) -> bytes | None:
        try:
            return await self.fetch.file(url)
        except (SiteChangedError, PageGoneError, PageClosedError):
            return None

    # What it shows

    async def _open_lists(self) -> None:
        for url in await asyncio.to_thread(self._best_lists):
            try:
                page = await self.fetch.results(url)
            except (SiteChangedError, PageGoneError, PageClosedError):
                continue
            self.lists[page.url] = page
            await self._note(page)

    def _best_lists(self) -> list[str]:
        at_home = (self.home.url, urljoin(self.home.url, "/"))
        promises = {
            url: points
            for url, words in self.words.items()
            if url not in at_home and (points := _promise_of_list(url, words)) > 0
        }
        return sorted(promises, key=promises.get, reverse=True)[:_MOST_LISTS]

    async def _note(self, page: Page) -> None:
        held = self.links[page.url] = []
        for url, words in await asyncio.to_thread(named_links, page):
            held.append(url)
            self.words.setdefault(url, []).append(words)

    # What is worth opening

    def _families(self) -> list[_Family]:
        """The addresses that go together, the most likely homes for sale first. Ten families at
        most, for each costs a page."""
        held: dict[str, dict[str, None]] = {}
        for url in islice(chain(self.words, *self.maps.values()), _MOST_ADDRESSES):
            if _may_be_a_home(url) and (frame := _frame(url)):
                held.setdefault(frame, {})[url] = None
        found = []
        for frame, urls in held.items():
            shape, members = _refine(frame, list(urls)), tuple(urls)
            found.append(_Family(shape, members, self._promise(shape, members)))
        found.sort(key=lambda one: (one.promise, len(one.members)), reverse=True)
        return [one for one in found[:_MOST_OPENED] if one.promise > 2]

    def _promise(self, shape: str, members: tuple[str, ...]) -> int:
        """Under 3, it is not worth a page."""
        words = bare(re.sub(r"[*@#]", " ", shape))
        if not re.search(r"[*@#?]", shape) or _ELSEWHERE.search(words):
            return 0
        homes = sum(bool(_HOME.search(" ".join(_folders(url)))) for url in members)
        return sum(
            (
                2 * bool(_SALE.search(words)),
                2 * bool(_LISTING.search(words)),
                2 * (homes > len(members) / 2),
                2 * (sum(map(_is_numbered, members)) > len(members) / 2),
                len(members) > 4,
                3 * (sum("€" in " ".join(self.words.get(url, ())) for url in members) > 1),
            )
        )

    def _samples(self, family: _Family) -> Iterable[str]:
        """What its lists show, then its home page, where some boast of the homes they sold, then
        a bit of its site maps."""
        members = set(family.members)
        pages = [self.links[url] for url in (*self.lists, self.home.url)]
        shown = [[url for url in urls if url in members] for urls in pages]
        return dict.fromkeys(chain.from_iterable(map(_both_ends, (*shown, family.members))))

    async def _read_some(self, family: _Family) -> set[str]:
        """Two of its listings read in full, or the only one for sale. Else nothing."""
        source = GenericSource(self.info, Clues(shapes=(family.shape,)))
        read: set[str] = set()
        tried: set[str] = set()
        missed = refused = 0
        for url in self._samples(family):
            lead = source.read_address(url)
            if lead is None or lead.external_id in tried:  # two addresses of one home
                continue
            if self.opened >= _MOST_OPENED or missed > 1 or refused > 3:
                break
            tried.add(lead.external_id)
            self.opened += 1
            try:
                page = await self.fetch.page(url)
                is_whole = _is_whole(await asyncio.to_thread(source.read_page, page))
            except (PageGoneError, PageClosedError):  # sold, rented, a shop: the next may not be
                refused += 1
                continue
            except SiteChangedError:
                is_whole = False
            if is_whole:
                read.add(url)
            else:
                missed += 1
            if len(read) > 1:
                return read
        return set() if missed else read

    # What is worth keeping

    def _conclude(self, shape: str, read: set[str]) -> Clues | None:
        """Its site maps, unless they miss a home that a list of the site shows.

        They often keep homes sold years ago: the page of each says so, and is opened once a
        month. But some are no longer kept up, and what they miss is what is new. The list is
        read instead, when it is not too long to be followed to its end.
        """
        source = GenericSource(self.info, Clues(shapes=(shape,)))

        def known(urls: Iterable[str]) -> set[str]:
            return {lead.external_id for url in urls if (lead := source.read_address(url))}

        held = {url: found for url, urls in self.maps.items() if (found := known(urls))}
        names = {_without_digits(url) for url in held}
        others = [u for u in self.files if u not in self.maps and _without_digits(u) in names]
        maps = tuple(dict.fromkeys((*held, *others)))
        by_maps = Clues(maps=maps, shapes=(shape,)) if maps else None
        # A list without any of the homes read may be that of the homes sold.
        sure = known(read)
        shown = {url: found for url in self.lists if sure & (found := known(self.links[url]))}
        for url in [one for one in shown if source.next_page(self.lists[one], one, 2) is None]:
            if goes_on(self.lists[url]):
                del shown[url]

        def size(url: str) -> int:
            """About, by the last page that it names: « Nos exclusivités » may show as many homes
            on its first page as « Acheter »."""
            least = 2 if source.next_page(self.lists[url], url, 2) else 1
            others = (one for one in self.links[url] if source.read_address(one) is None)
            return len(shown[url]) * max([least, *(page_number(one, url) or 0 for one in others)])

        best = max(shown, key=size, default=None)
        mapped = set().union(*held.values())
        if best is None or shown[best] <= mapped or len(mapped) > MOST_PAGES * len(shown[best]):
            return by_maps
        # « Vente appartement » holds no house, and says nothing of the list beside it that does.
        of_a_kind = _of_any_kind(best)
        beside = [url for url in self.lists if url != best and _of_any_kind(url) == of_a_kind]
        beside = [url for url in beside if known(self.links[url])]
        return Clues(lists=(best, *beside), shapes=(shape,))


# How likely an address is to lead to homes for sale


def _promise_of_file(url: str) -> int:
    words = " ".join(_folders(url))
    speaks_of_homes = any(one.search(words) for one in (_SALE, _LISTING, _HOME))
    return 2 * speaks_of_homes - bool(_ELSEWHERE.search(words))


def _promise_of_list(url: str, texts: list[str]) -> int:
    """« Nos biens à vendre » more than « Vente maison Nantes », and never « Vendre »."""
    folders = _folders(url)
    if not _may_be_a_home(url) or (_HOME.search(folders[-1]) and _is_numbered(url)):
        return 0  # a home of its own is no list
    points = 0
    for words in {" ".join(folders), *map(bare, texts)}:
        if (
            len(words.split()) > 9
            or _ELSEWHERE.search(words)
            or re.search(r"(?<!\ba )\bvendre\b", words)
        ):
            points -= 2
        else:
            points += 3 * bool(_SALE.search(words))
            points += bool(re.search(r"\b(?:biens|annonces|offres)\b", words))
    return points


def _both_ends(urls: Sequence[str]) -> Iterator[str]:
    """First, last, second, last but one… Homes sold, or not built yet, often stand together."""
    return chain.from_iterable(zip(urls, reversed(urls), strict=True))


def _of_any_kind(url: str) -> str:
    """The same for « /vente-maison.asp » and « /vente-appartement.asp »."""
    return re.sub(rf"\b(?:{_HOMES})\b", "@", bare(unquote(url)))


def _without_digits(url: str) -> str:
    """The same for « property-sitemap.xml » and « property-sitemap2.xml »."""
    return re.sub(r"\d", "", url)


def _start(url: str) -> str:
    """The first folder, up to its first digit: « r » for « /r16-i1-acheter.html »."""
    return re.match(r"(?:/[a-z]{2}(?=/))?/?([^/\d]*)", _path(url), re.I)[1]


# What an address says


def _path(url: str) -> str:
    """« /achat/maison-1204 » for « /index.php/achat/maison-1204 » too: many sites answer to both,
    and their map does not write what their lists do."""
    return _SCRIPT.sub("", unquote(urlsplit(url).path))


def _folders(url: str) -> list[str]:
    return [bare(one) for one in _path(url).strip("/").split("/")]


def _subject(folder: str) -> str:
    """What it begins with, past « à vendre »."""
    return folder[_OPENING.match(folder).end() :]


def _may_be_a_home(url: str) -> bool:
    """Whether nothing in this address says that it is a rental, a shop, a home already sold, or
    one more page of a list."""
    return not _PAGED.search(url) and not any(
        _FOR_RENT.search(one) or _TAKEN.search(one) or _NO_HOME.match(_subject(one))
        for one in _folders(url)
    )


def _is_numbered(url: str) -> bool:
    """Whether it ends with a figure of its own: a reference, rooms, an area. Not a postcode."""
    one = urlsplit(url)
    last = bare(unquote(f"{one.path.rstrip('/').rpartition('/')[2]} {one.query}"))
    return bool(re.search(r"\d", re.sub(r"\b\d{5}\b", "", last)))


def _kind(folders: list[str]) -> Kind | None:
    """Only when it comes first and alone: « villa-avec-terrain » is no land."""
    named = {kind for one in folders for word in one.split() if (kind := _KINDS.get(word))}
    first = {_KINDS.get(_subject(one).partition(" ")[0]) for one in folders}
    return next(iter(named)) if len(named) == 1 and named <= first else None


def _place(folders: list[str]) -> dict[str, str]:
    """A town, when its name and its postcode stand side by side: « maison-nantes-44000 »."""
    for one in folders:
        for code in re.finditer(r"\b\d{5}\b", one):
            names = _names_at(code[0])
            before, after = one[: code.start()].split(), one[code.end() :].split()
            # No name has more than eight words.
            runs = (run for n in range(8, 0, -1) for run in (before[-n:], after[:n]))
            for run in runs:  # the longest first: « Clisson » ends « Saint-Hilaire-de-Clisson »
                if name := names.get(name_key(" ".join(run))):
                    return {"city": name, "postcode": code[0]}
    return {}


@lru_cache(1000)
def _names_at(postcode: str) -> dict[str, str]:
    """The towns there. Empty for a figure that is no postcode, even when it is the INSEE code
    of a town."""
    towns = (town for town in load_towns().named("", postcode) if postcode in town.postcodes)
    names = {name_key(town.name): town.name for town in towns}
    # « lyon-69003 » is « Lyon 3 ».
    return {key.rstrip("0123456789"): name for key, name in names.items()} | names


# From addresses to their shape


def _frame(url: str) -> str | None:
    """The shape of an address seen alone: enough to put those of one family together."""
    path = _path(url)
    if re.search(r"[*@#?]", path):
        return None
    for name, value in parse_qsl(urlsplit(url).query):
        if _NAMES_ONE.search(name) and re.search(r"\d", value):
            return f"{path}?{name}"
    first, *others = path.strip("/").split("/")
    start = "/"
    if others and _LANGUAGE.fullmatch(first):
        if first.lower() != "fr":  # the same homes, in another language
            return None
        start, first = f"/{first}/", others.pop(0)
    ending = _ENDING.search(path)
    ending = ending[0] if ending else ""
    if others:
        head = _head(first) if _HOME.search(bare(first)) else first
        middle = [one if _LISTING.fullmatch(bare(one)) else "*" for one in others[:-1]]
        return f"{start}{'/'.join([head, *middle, '*'])}{ending}"
    return f"{start}{_head(first.removesuffix(ending))}{ending}"


def _head(folder: str) -> str:
    """The words that others may begin with too: « vente-maison-nantes » is « vente-@-* »."""
    head = ""
    for piece in re.findall(r"[^\W_]+|[\W_]+", folder):
        word = bare(piece)
        if _HOME.fullmatch(word):
            head += "@"
        elif not word or word in ("a", "nos") or _SALE.fullmatch(word) or _LISTING.fullmatch(word):
            head += piece
        elif head:
            return f"{head}*"
        elif code := re.fullmatch(r"([a-z]{0,3})\d{1,12}", piece, re.I):  # « b1204 »
            head = f"{code[1]}#"
        else:
            return folder
    return head


def _refine(frame: str, urls: list[str]) -> str:
    """The same shape, with the place of the reference when these addresses have one."""
    if "?" in frame or "#" in frame:
        return frame
    ending = _ENDING.search(frame)
    ending = ending[0] if ending else ""
    folders = frame.removesuffix(ending).split("/")
    paths = [_path(url).strip("/").removesuffix(ending) for url in urls]
    held = [["", *path.split("/")] for path in dict.fromkeys(paths)]
    for place in reversed(range(len(folders))):
        if "*" in folders[place]:
            found = _with_reference(folders[place], [one[place] for one in held])
            if found:
                folders[place] = found
                break
    return "/".join(folders) + ending


def _with_reference(folder: str, values: list[str]) -> str | None:
    def found(pattern: str) -> list[str]:
        return [one[1] for value in values if (one := re.search(pattern, value, re.I))]

    if folder == "*" and _tell_apart(found(rf"\A({_REFERENCE})\Z"), values):
        return "#"
    if len(values) < 4:  # too few to be sure
        return None
    for mark in "-_+,":
        if _tell_apart(found(rf"[{mark}]({_REFERENCE})\Z"), values):
            return f"{folder}{mark}#"
    for mark in "-_+,":
        if folder == "*" and _tell_apart(found(rf"\A({_REFERENCE})[{mark}]"), values):
            return f"#{mark}*"
    return None


def _tell_apart(found: list[str], values: list[str]) -> bool:
    """Whether these are references: each address has its own, and it is no postcode.

    Those without any figure may have none: they lead to towns, or to programmes. As for the
    others, Scout would no longer see them, so they must be very few.
    """
    numbered = sum(bool(re.search(r"\d", one)) for one in values)
    return (
        len(found) >= max(2 / 3 * len(values), 0.98 * numbered)
        and len(set(found)) >= 0.9 * len(found)
        and sum(bool(_names_at(one)) for one in found) < len(found) / 2
    )


# What a page says


def _is_whole(draft: ListingDraft) -> bool:
    known = draft.known
    placed = known.city or known.postcode or known.insee
    return bool(known.price and placed and tells_area(draft))


def _builds_houses(home: Page) -> bool:
    """Its « maison + terrain » have a price, an area and a town, and nobody has built them."""
    soup = read_html(home.text)
    about = soup.find("meta", attrs={"name": "description"})
    title = soup.title.get_text(" ") if soup.title else ""
    return bool(_BUILDER.search(bare(f"{title} {about.get('content', '') if about else ''}")))
