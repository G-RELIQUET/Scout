"""The sites of ``scout demo``: networks, local agencies, and the way to them.

They make up what they are asked for, and remember nothing: the same address always gives the
same listing. Whatever the search, its towns get some.
"""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from scout.core.agency import Agency, Clues, Standing
from scout.core.clock import Clock
from scout.core.errors import PageGoneError, SiteRefusedError, SiteUnreachableError, SoldError
from scout.core.french import bare
from scout.core.geo import Town, Towns
from scout.core.listing import Channel, Kind, ListingDraft, Origin, Transaction
from scout.core.state import RequestPurpose, SourceInfo
from scout.demo.homes import AGAIN, Invented
from scout.search.sources.base import Fetch, Page, Survey, Target
from scout.search.sources.text import facts
from scout.store import Store

_EVERYTHING = frozenset({Kind.HOUSE, Kind.APARTMENT, Kind.LAND, Kind.BUILDING})

SITES = (
    (
        SourceInfo(
            key="demo-exemple",
            label="Agence Exemple",
            home="https://agence-exemple.example",
            kinds=_EVERYTHING,
        ),
        (0, 1),
    ),
    (
        SourceInfo(
            key="demo-temoin",
            label="Réseau Témoin",
            home="https://reseau-temoin.example",
            kinds=_EVERYTHING - {Kind.BUILDING},
        ),
        (2,),
    ),
    (
        SourceInfo(
            key="demo-refus",
            label="Toits Fictifs",
            home="https://toits-fictifs.example",
            kinds=_EVERYTHING,
        ),
        (),
    ),
)
"""Each network and, out of every three homes, the ones that it sells. The last one refuses."""

AGENCIES = {
    "Les Clés en Papier": Standing.READ,
    "Cabinet Imaginaire": Standing.READ,
    "Immobilière Factice": Standing.CONDITIONS,
    "Pierre et Carton": Standing.READ,
    "Un Air de Maison": Standing.UNREADABLE,
    "Au Toit Dessiné": Standing.READ,
    "Agence Fantôme": Standing.SILENT,
    "Maisons de Théâtre": Standing.READ,
    "Façades et Compagnie": Standing.REFUSED,
    "Murs pour Rire": Standing.CONDITIONS,
}
"""The local agencies, wherever the user looks, and what Scout finds there."""

_NO_NOTICE = "Murs pour Rire"  # the other one has a clause
_CLAUSE = "Il est interdit d'extraire les annonces de ce site, par un robot ou autrement."
_FATES = {SITES[-1][0].label: Standing.REFUSED, **AGENCIES}


def offices(codes: Iterable[str], towns: Towns) -> tuple[Agency, ...]:
    """The agencies of these towns, two by two in the largest ones, a street apart."""
    largest = _largest(codes, towns)
    if not largest:
        return ()
    found = []
    for rank, name in enumerate(AGENCIES):
        town = largest[rank // 2 % len(largest)]
        site = f"{bare(name).replace(' ', '-')}-{town.insee.lower()}.example"
        street = (town.latitude + rank / 1_000, town.longitude)
        found.append(Agency(site=site, name=name, home=f"https://{site}/", offices=(street,)))
    return tuple(found)


def _largest(codes: Iterable[str], towns: Towns) -> list[Town]:
    known = [town for town in map(towns.get, codes) if town and town.postcodes]
    return sorted(known, key=lambda town: (-town.population, town.insee))[:12]


# --- The way to them --------------------------------------------------------------


class InventedWeb:
    """Doors that open on nothing, but whose requests are written in the journal."""

    def __init__(self, store: Store, clock: Clock, pause: float) -> None:
        self._store, self._clock, self._pause = store, clock, pause

    def site(self, info: SourceInfo) -> Fetch:
        return _Door(self._store, self._clock, self._pause, info)


@dataclass(frozen=True, slots=True)
class _Door:
    store: Store
    clock: Clock
    pause: float
    info: SourceInfo

    async def file(self, url: str) -> bytes:
        await self._ask(RequestPurpose.LIST, url)
        return b""

    async def page(self, url: str) -> Page:
        await self._ask(RequestPurpose.PAGE, url)
        return Page(url, "")

    async def results(self, url: str) -> Page:
        """The home page of an agency, or its legal notice."""
        name, is_home = self.info.label, url == self.info.home
        is_there = is_home or name != _NO_NOTICE
        await self._ask(RequestPurpose.RESULTS, url, 200 if is_there else 404)
        if not is_there:
            raise PageGoneError("Cette page n'est plus sur ce site.")
        if is_home:
            return Page(url, f"<h1>{name}</h1><p>Nos biens à vendre dans la région.</p>")
        clause = _CLAUSE if _FATES[name] is Standing.CONDITIONS else ""
        notice = f"{name}, au capital de 1 €. Site hébergé nulle part : il est inventé. {clause}"
        return Page(url, f"<h1>Mentions légales</h1><p>{notice}</p>")

    def pages_left(self) -> int:
        return 300 - self.store.requests.pages_in_a_day(self.info.key, self.clock.now())

    def results_left(self) -> int:
        return self.pages_left() // 2

    async def _ask(self, purpose: RequestPurpose, url: str, answer: int = 200) -> None:
        fate = _FATES.get(self.info.label)
        status = {Standing.REFUSED: 403, Standing.SILENT: None}.get(fate, answer)
        row = self.store.requests.start(self.info.key, purpose, url, self.clock.now())
        await self.clock.sleep(self.pause)
        self.store.requests.end(row, status, self.clock.now())
        if fate is Standing.REFUSED:
            until = self.clock.now() + timedelta(hours=24)
            problem = "Ce site a refusé l'accès à Scout, qui n'insiste pas."
            self.store.sources.refused(self.info.key, self.clock.now(), until, problem)
            raise SiteRefusedError(problem)
        if fate is Standing.SILENT:
            raise SiteUnreachableError("Ce site ne répond pas.")


# --- What they sell ---------------------------------------------------------------

_ADDRESS = re.compile(r"https://[^/]+/vente/(\w+)/[a-z0-9-]*-\d{5}/(\w{5})-(\d+)")
_OF_A_TOWN = re.compile(r"-(\w{5})\.example")


class Network:
    """A source like the others, except that it makes up its listings."""

    listed = 1_840  # those of the rest of the country

    def __init__(
        self,
        info: SourceInfo,
        share: tuple[int, ...],
        clock: Clock,
        opening: datetime,
        towns: Towns,
    ) -> None:
        self.info = info
        self._share = share
        self._clock = clock
        self._opening = opening
        self._towns = towns

    async def discover(self, target: Target, fetch: Fetch) -> Survey:
        await fetch.file(f"{self.info.home.rstrip('/')}/annonces.xml")
        now = self._clock.now()
        leads = {
            made.external_id: self.read_address(self._address(made))
            for zone in target.scope.zones
            for kind in sorted(zone.kinds & self.info.kinds)
            for made in self._made(kind, zone.towns)
            if made.is_online(now)
        }
        return Survey(leads=tuple(leads.values()), listed=self.listed + len(leads))

    def read_address(self, url: str) -> ListingDraft | None:
        made = self._from(url)
        if made is None:
            return None
        return ListingDraft(
            source=self.info.key,
            external_id=made.external_id,
            channel=Channel.SITE,
            url=url,
            facts=facts(
                Origin.ADDRESS,
                transaction=Transaction.SALE,
                kind=made.kind,
                city=made.town.name,
                postcode=made.town.postcodes[0],
            ),
        )

    def read_page(self, page: Page) -> ListingDraft:
        made = self._from(page.url)
        if not made.is_online(self._clock.now()):
            raise SoldError
        return replace(
            self.read_address(page.url),
            title=made.title,
            description=made.description,
            published_at=made.published_at,
            photos=made.photos,
            facts=facts(Origin.FIELD, **made.fields(self._clock.now())),
        )

    def _made(self, kind: Kind, codes: frozenset[str]) -> Iterator[Invented]:
        """More in the largest towns, and always enough to have something to sort."""
        for rank, town in enumerate(_largest(codes, self._towns)):
            for index in self._numbers(town, rank, max(14 - 2 * rank, 3)):
                made = Invented(kind, town, index, self._opening, self.info.key)
                yield made
                if made.comes_back:
                    yield replace(made, index=index + AGAIN)

    def _numbers(self, town: Town, rank: int, homes: int) -> Iterable[int]:
        """Its share, and one in four of the others: that home is sold by both networks."""
        return (n for n in range(homes) if n % 3 in self._share or (n + rank) % 4 == 1)

    def _address(self, made: Invented) -> str:
        town = f"{bare(made.town.name).replace(' ', '-')}-{made.town.postcodes[0]}"
        home = self.info.home.rstrip("/")
        return f"{home}/vente/{made.kind}/{town}/{made.town.insee}-{made.index}"

    def _from(self, url: str) -> Invented | None:
        found = _ADDRESS.fullmatch(url)
        town = self._towns.get(found[2]) if found else None
        if town is None:
            return None
        return Invented(Kind(found[1]), town, int(found[3]), self._opening, self.info.key)


class Shop(Network):
    """A local agency: a few homes of its town that no one else has, and one that a network has."""

    listed = 0

    def _numbers(self, town: Town, rank: int, homes: int) -> Iterable[int]:
        found = _OF_A_TOWN.search(self.info.key)
        if found is None or found[1].upper() != town.insee:
            return ()
        place = list(AGENCIES).index(self.info.label)
        own = 100 * (place + 1)
        return (place % homes, *range(own, own + 4))


class ShopReader:
    """Knows every invented agency, as if they all came from one program."""

    key = "demo"

    def __init__(self, clock: Clock, opening: datetime, towns: Towns) -> None:
        self._parts = clock, opening, towns

    def knows(self, home: Page) -> bool:
        return True

    async def look(self, info: SourceInfo, home: Page, fetch: Fetch) -> Clues | None:
        if _FATES[info.label] is Standing.UNREADABLE:
            return None
        return Clues(maps=(f"{info.home}annonces.xml",))

    def source(self, info: SourceInfo, clues: Clues) -> Shop:
        return Shop(info, (), *self._parts)
