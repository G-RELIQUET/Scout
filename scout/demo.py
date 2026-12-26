"""``scout demo``: the real Scout on invented listings, in a folder thrown away at the end.

The loop, its steps, the database and the dashboard are those of every day. Three things
are stand-ins: the sites, the way to them, and Claude with its gauge. Whatever the search,
its towns get listings: anyone can try the form with their own criteria.
"""

import asyncio
import re
import socket
import threading
import webbrowser
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import cached_property
from itertools import islice
from math import log10
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from typing import Any

from scout.brain.guard import Permission, Ruling
from scout.core.clock import Clock, SystemClock
from scout.core.criteria import (
    Between,
    Criterion,
    Level,
    OneOf,
    Place,
    Present,
    Search,
    Within,
    WorstClass,
)
from scout.core.decision import Choice, Decision, Refusal
from scout.core.errors import SiteRefusedError
from scout.core.french import bare, number
from scout.core.geo import Town, Towns, load_towns
from scout.core.listing import (
    Channel,
    Condition,
    EnergyClass,
    Heating,
    Kind,
    ListingDraft,
    Orientation,
    Origin,
    OutdoorSpace,
    StorageRoom,
    Transaction,
)
from scout.core.lock import FolderLock
from scout.core.logs import start_logging, stop_logging
from scout.core.paths import Home, prepare
from scout.core.settings import DashboardSettings, SearchSettings, Settings
from scout.core.state import Gauge, RequestPurpose, SourceInfo, Window
from scout.demo_claude import StandIn
from scout.demo_photos import addresses, drawn
from scout.search import service
from scout.search.loop import Loop
from scout.search.rules import judge
from scout.search.sources.base import Fetch, Page, Survey, Target
from scout.search.sources.text import facts
from scout.search.steps import Kit, ReadingPass, collect
from scout.store import Store
from scout.store.board import Tab

EXAMPLE = Search(
    name="Maison près de Nantes",
    criteria=(
        Criterion("kind", Level.REQUIRED, OneOf(frozenset({Kind.HOUSE}))),
        Criterion("radius", Level.REQUIRED, Within(Place("Nantes", 47.2382, -1.5603), 15)),
        Criterion("price", Level.REQUIRED, Between(maximum=390_000)),
        Criterion("price_margin", Level.WISHED, Between(maximum=5)),
        Criterion("living_area", Level.REQUIRED, Between(minimum=90)),
        Criterion("bedrooms", Level.REQUIRED, Between(minimum=3)),
        Criterion("garden", Level.WISHED, Present()),
        Criterion("parking", Level.WISHED, Present()),
        Criterion("energy_class", Level.WISHED, WorstClass(EnergyClass.D)),
    ),
    wishes=("Une rue calme", "Pas de gros travaux"),
)

EARLIER = (timedelta(days=5), timedelta(hours=26), timedelta(minutes=40))
"""Passes that « took place » before the user arrives: hence news, follow-up and drops."""


def run(
    say: Callable[[str], object],
    *,
    blank: bool = False,
    open_browser: Callable[[str], object] = webbrowser.open,
) -> None:
    """Until Ctrl-C. ``blank``: without any search, as on the first day."""
    from scout.dashboard.app import serve  # heavy: only for the commands that need it

    with TemporaryDirectory(prefix="scout-demo-", ignore_cleanup_errors=True) as folder:
        home = Home(Path(folder))
        prepare(home)
        start_logging(home)
        settings = Settings(
            search=SearchSettings(interval_minutes=1), dashboard=DashboardSettings(_free_port())
        )
        store, clock = Store.open(home.database), SystemClock()
        stage = Stage(store, clock.now())
        if not blank:
            stage.play_the_past()
        with FolderLock(home.lock):
            loop = stage.loop(settings, clock)
            thread = threading.Thread(target=asyncio.run, args=[loop.run()], name="loop")
            thread.start()
            try:
                say(
                    "Démonstration : les annonces, les sites, la jauge et les réponses de "
                    "Claude sont inventés."
                )
                claude = StandIn(store, clock, pause=2)
                serve(home, settings, say, open_browser=open_browser, demo=drawn, brain=claude)
            finally:
                loop.request_stop()
                thread.join(timeout=30)
                stop_logging()


def _free_port() -> int:
    """Never the one of the real dashboard, which may be open too."""
    with socket.create_server(("127.0.0.1", 0)) as found:
        return found.getsockname()[1]


class Stage:
    """The database of the demonstration, its invented sites, and its past."""

    def __init__(self, store: Store, opening: datetime, towns: Towns | None = None) -> None:
        self._store = store
        self._opening = opening
        self._towns = towns or load_towns()
        store.sources.register(info for info, _ in SITES)

    def loop(self, settings: Settings, clock: Clock) -> Loop:
        kit, sites, web = self._parts(clock, pause=0.3)
        reader = StandIn(self._store, clock, pause=2).reader
        return Loop(
            self._store,
            _InventedGauge(clock),
            service.tasks(settings, kit, sites, web, reader),
            clock,
            service.handlers(kit, sites),
            settings=settings,
        )

    def play_the_past(self) -> None:
        """A search, a few passes and a few choices, as after some days of use."""
        moments = [self._opening - before for before in EARLIER]
        search = self._store.searches.save(EXAMPLE, moments[0])
        for moment in moments:
            clock = _Stopped(moment)
            kit, sites, web = self._parts(clock, pause=0)
            asyncio.run(collect(kit, sites, web))
            asyncio.run(ReadingPass(kit, StandIn(self._store, clock, pause=0).reader).run())
        stock = self._store.board.inbox(search.id, Tab.STOCK).estates
        for estate, (choice, reason, note) in zip(stock, PAST_CHOICES, strict=False):
            decision = Decision(choice=choice, decided_at=moments[1], reason=reason, note=note)
            self._store.decisions.save(estate.id, decision)

    def _parts(self, clock: Clock, pause: float) -> tuple[Kit, tuple["_Site", ...], "_Web"]:
        kit = Kit(store=self._store, towns=self._towns, clock=clock, judge=judge)
        sites = tuple(_Site(*site, clock, self._opening, self._towns) for site in SITES)
        return kit, sites, _Web(self._store, clock, pause)


PAST_CHOICES = (
    (Choice.TO_CONTACT, None, "Appeler l'agence samedi matin."),
    (Choice.VISIT_PLANNED, None, "Visite mardi à 18 h. Demander l'âge de la toiture."),
    (Choice.DISCARDED, Refusal.PLACE, ""),
    (Choice.TO_CONTACT, None, ""),
    (Choice.VISITED, None, "Belle lumière, cuisine à refaire."),
)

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
"""Each site and, out of every three listings, the ones that it publishes. The last one refuses."""


# --- Stand-ins --------------------------------------------------------------------


class _Stopped:
    """A moment of the past, in which nothing has to be waited for."""

    def __init__(self, moment: datetime) -> None:
        self._moment = moment

    def now(self) -> datetime:
        return self._moment

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(0)


class _InventedGauge:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._resets_at = clock.now() + timedelta(hours=3, minutes=10)

    async def check(self) -> Ruling:
        now = self._clock.now()
        while self._resets_at <= now:
            self._resets_at += timedelta(hours=5)
        gauge = Gauge(
            five_hour=Window(34, self._resets_at),
            weekly=Window(12, self._resets_at + timedelta(days=4)),
            read_at=now,
        )
        return Ruling(permission=Permission.GO, gauge=gauge)


class _Web:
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
        refused = self.info is SITES[-1][0]
        await self._ask(RequestPurpose.LIST, url, 403 if refused else 200)
        if refused:
            until = self.clock.now() + timedelta(hours=24)
            problem = "Ce site a refusé l'accès à Scout, qui n'insiste pas."
            self.store.sources.refused(self.info.key, self.clock.now(), until, problem)
            raise SiteRefusedError(problem)
        return b""

    async def page(self, url: str) -> Page:
        await self._ask(RequestPurpose.PAGE, url, 200)
        return Page(url, "")

    def pages_left(self) -> int:
        return 300 - self.store.requests.pages_in_a_day(self.info.key, self.clock.now())

    async def _ask(self, purpose: RequestPurpose, url: str, status: int) -> None:
        row = self.store.requests.start(self.info.key, purpose, url, self.clock.now())
        await self.clock.sleep(self.pause)
        self.store.requests.end(row, status, self.clock.now())


# --- Sites that invent what they are asked for ------------------------------------

_ADDRESS = re.compile(r"https://[^/]+/vente/(\w+)/[a-z0-9-]*-\d{5}/(\w{5})-(\d+)")


class _Site:
    """A source like the others, except that it makes up its listings.

    The same address always gives the same listing: nothing is remembered.
    """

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
        await fetch.file(f"{self.info.home}/annonces.xml")
        now = self._clock.now()
        leads = {
            made.external_id: self.read_address(self._address(made))
            for zone in target.scope.zones
            for kind in sorted(zone.kinds & self.info.kinds)
            for made in self._made(kind, zone.towns)
            if made.is_online(now)
        }
        return Survey(leads=tuple(leads.values()), listed=1_840 + len(leads))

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
        return replace(
            self.read_address(page.url),
            title=made.title,
            description=made.description,
            published_at=made.published_at,
            photos=made.photos,
            facts=facts(Origin.FIELD, **made.fields(self._clock.now())),
        )

    def _made(self, kind: Kind, codes: frozenset[str]) -> Iterator["Invented"]:
        """More in the largest towns, and always enough to have something to sort."""
        towns = [town for town in map(self._towns.get, codes) if town and town.postcodes]
        towns.sort(key=lambda town: (-town.population, town.insee))
        for rank, town in enumerate(islice(towns, 12)):
            for index in range(max(14 - 2 * rank, 3)):
                if index % 3 in self._share:
                    yield Invented(kind, town, index, self._opening)

    def _address(self, made: "Invented") -> str:
        town = f"{bare(made.town.name).replace(' ', '-')}-{made.town.postcodes[0]}"
        return f"{self.info.home}/vente/{made.kind}/{town}/{made.town.insee}-{made.index}"

    def _from(self, url: str) -> "Invented | None":
        found = _ADDRESS.fullmatch(url)
        town = self._towns.get(found[2]) if found else None
        return Invented(Kind(found[1]), town, int(found[3]), self._opening) if town else None


@dataclass(frozen=True)
class Invented:
    """One listing: everything about it follows from its kind, its town and its number."""

    kind: Kind
    town: Town
    index: int
    opening: datetime  # of the demonstration

    @property
    def external_id(self) -> str:
        return f"{self.town.insee}-{self.kind}-{self.index}"

    def _dice(self, use: str) -> Random:
        """One per use, so that changing a sentence does not change the prices."""
        return Random(f"{self.external_id} {use}")  # noqa: S311, nothing secret

    # Its life on the site.

    @cached_property
    def published_at(self) -> datetime:
        """Two out of three were there before. The others are of the day, and a third of those
        arrive in the first twenty minutes, early rather than late: the user sees Scout find them.
        """
        dice = self._dice("life")
        if self.index % 3 < 2:
            return self.opening - timedelta(days=dice.uniform(5.5, 60))
        if dice.random() < 1 / 3:
            return self.opening + timedelta(minutes=1 + 19 * dice.random() ** 2)
        return self.opening - timedelta(minutes=dice.triangular(0, 25 * 60, 60))

    @cached_property
    def withdrawn_at(self) -> datetime | None:
        dice = self._dice("end")
        gone = self.index % 3 == 1 and dice.random() < 0.15
        return self.opening - timedelta(hours=dice.uniform(1, 25)) if gone else None

    def is_online(self, now: datetime) -> bool:
        return self.published_at <= now and not (self.withdrawn_at and self.withdrawn_at <= now)

    def price(self, now: datetime) -> int:
        """One in three gets cheaper on the day before the demonstration."""
        dice = self._dice("price")
        drop = dice.uniform(0.02, 0.06) if dice.random() < 0.33 else 0.0
        dropped = now >= self.opening - timedelta(hours=dice.uniform(1, 20))
        price = self._value * (1 - drop if dropped else 1)
        return round(price / 500) * 500

    # What it says.

    @cached_property
    def _value(self) -> float:
        usual = 1_900 + 900 * log10(1 + self.town.population / 5_000)
        per_m2 = usual * self._dice("value").triangular(0.75, 1.3, 1)
        truth = self._all
        if self.kind is Kind.LAND:
            return 25_000 + truth["land_area"] * per_m2 / 28
        if self.kind is Kind.BUILDING:
            return truth["living_area"] * per_m2 * 0.75
        works = truth["condition"] in (Condition.TO_REFRESH, Condition.MAJOR_WORKS)
        value = truth["living_area"] * per_m2 + truth.get("land_area", 0) * 25
        return value * (0.88 if works else 1)

    @cached_property
    def _all(self) -> dict[str, Any]:
        """The whole truth. The listing itself leaves some of it out."""
        dice = self._dice("facts")
        if self.kind is Kind.LAND:
            return {"land_area": dice.randrange(320, 2_400, 5)}
        year = dice.choice((1880, 1925, 1936, 1958, 1967, 1974, 1982, 1996, 2004, 2012, 2019))
        energy = min(max((2026 - year) // 18 + dice.randint(-1, 1), 0), 6)
        truth = {
            "year_built": year,
            "condition": dice.choice(tuple(Condition)),
            "energy_class": "ABCDEFG"[energy],
            "heating": {dice.choice((Heating.GAS, Heating.HEAT_PUMP, Heating.ELECTRIC))},
            "orientations": {dice.choice(tuple(Orientation))},
        }
        if self.kind is Kind.BUILDING:
            return truth | {"living_area": dice.randrange(160, 520, 5)}
        house = self.kind is Kind.HOUSE
        area = dice.randrange(68, 176) if house else dice.randrange(27, 104)
        rooms = max(round(area / 22), 1)
        truth |= {
            "living_area": area,
            "rooms": rooms,
            "bedrooms": max(rooms - (2 if house else 1), 0),
            "bathrooms": 1 + (area > 115),
            "parking_spaces": dice.choice((0, 1, 1, 2)),
            "storage_rooms": {StorageRoom.CELLAR} if dice.random() < 0.4 else set(),
        }
        if house:
            truth["pool"] = dice.random() < 0.12
            if dice.random() < 0.2:
                return truth | {"garden": False}
            return truth | {"garden": True, "land_area": dice.randrange(180, 1_200, 10)}
        floor = dice.randint(0, 6)
        outside = dice.choice((OutdoorSpace.BALCONY, OutdoorSpace.TERRACE, None))
        return truth | {
            "floor": floor,
            "lift": floor > 3 or dice.random() < 0.4,
            "outdoor_spaces": {outside} if outside else set(),
            "condo_fees": dice.randrange(600, 3_200, 50),
        }

    def fields(self, now: datetime) -> dict[str, Any]:
        """What the page states, by name of ``Facts``. Real listings are never complete either."""
        dice = self._dice("omissions")
        always = ("living_area", "land_area", "rooms")
        stated = {k: v for k, v in self._all.items() if k in always or dice.random() < 0.82}
        return stated | {
            "transaction": Transaction.SALE,
            "kind": self.kind,
            "city": self.town.name,
            "postcode": self.town.postcodes[0],
            "price": self.price(now),
        }

    @property
    def photos(self) -> tuple[str, ...]:
        truth = self._all
        year, garden, pool = (truth.get(name, 0) for name in ("year_built", "garden", "pool"))
        return addresses(self.kind, year, garden=garden, pool=pool, name=self.external_id)

    @property
    def title(self) -> str:
        truth = self._all
        if self.kind is Kind.LAND:
            return f"Terrain à bâtir de {number(truth['land_area'])} m²"
        if self.kind is Kind.BUILDING:
            return "Immeuble de rapport en centre-ville"
        rooms = truth["rooms"]
        if self.kind is Kind.APARTMENT:
            name = "Studio" if rooms == 1 else f"Appartement {rooms} pièces"
            spaces = {OutdoorSpace.BALCONY: " avec balcon", OutdoorSpace.TERRACE: " avec terrasse"}
            return name + "".join(spaces[space] for space in truth["outdoor_spaces"])
        styles = {1880: "Longère", 1925: "Maison de bourg", 1936: "Maison des années 30"}
        style = styles.get(truth["year_built"], "Maison")
        return f"{style} {rooms} pièces{' avec jardin' if truth['garden'] else ''}"

    @property
    def description(self) -> str:
        sentences = self._sentences(self._dice("words"))
        return "\n\n".join([*sentences, "Annonce inventée pour la démonstration de Scout."])

    def _sentences(self, dice: Random) -> Iterator[str]:
        truth, name = self._all, self.town.name
        if self.kind is Kind.LAND:
            yield f"À {name}, terrain plat de {number(truth['land_area'])} m², à l'écart du bruit."
            yield dice.choice(("Viabilisé, prêt à construire.", "Réseaux en bordure du terrain."))
            return
        size = f"{truth['living_area']} m²"
        if self.kind is Kind.BUILDING:
            yield f"À {name}, immeuble de {size} divisé en plusieurs logements."
            yield "Un local en rez-de-chaussée, des caves et une cour commune."
            return
        rooms = f"{truth['rooms']} pièce{'s' if truth['rooms'] > 1 else ''}"
        where = dice.choice(("dans une rue calme", "près du centre", "à deux pas des commerces"))
        what = "cette maison" if self.kind is Kind.HOUSE else "cet appartement"
        yield f"À {name}, {where}, {what} de {size} compte {rooms}."
        yield {
            Condition.RENOVATED: "L'intérieur a été refait récemment, avec soin.",
            Condition.GOOD: "L'ensemble est bien entretenu : vous pouvez poser vos meubles.",
            Condition.TO_REFRESH: "Prévoyez un rafraîchissement des peintures et des sols.",
            Condition.MAJOR_WORKS: "De gros travaux sont à prévoir, toiture et électricité.",
        }[truth["condition"]]
        if truth.get("garden"):
            land = f"{number(truth['land_area'])} m²"
            yield dice.choice(
                (
                    f"Le séjour s'ouvre sur un jardin clos, sur une parcelle de {land}.",
                    f"Le terrain de {land} laisse la place à un potager et à des jeux.",
                )
            )
        if self.kind is Kind.APARTMENT:
            floors = ("au rez-de-chaussée", "au 1er étage")
            floor = truth["floor"]
            level = floors[floor] if floor < 2 else f"au {floor}e étage"
            yield f"Il se trouve {level} d'une petite copropriété."
        if truth["parking_spaces"]:
            yield "Un garage complète le bien."
        yield dice.choice(
            (
                "Écoles et transports à dix minutes à pied.",
                "Un arrêt de bus dessert la rue.",
                "Marché le samedi matin sur la place.",
            )
        )
