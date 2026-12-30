"""The scene of ``scout demo``: its database, its searches, and what happened before."""

import asyncio
from datetime import datetime, timedelta
from typing import NamedTuple

from scout.brain.guard import Guard
from scout.core.agency import Agency
from scout.core.clock import Clock
from scout.core.criteria import (
    Between,
    Criterion,
    Level,
    OneOf,
    Place,
    Present,
    Search,
    Trip,
    Within,
    WorstClass,
)
from scout.core.decision import Choice, Decision, Refusal
from scout.core.geo import Towns, load_towns
from scout.core.listing import EnergyClass, Kind
from scout.core.settings import Settings
from scout.core.state import Gauge, Window
from scout.demo.claude import StandIn
from scout.demo.services import SERVICES
from scout.demo.sites import SITES, InventedWeb, Network, ShopReader, offices
from scout.search import service
from scout.search.group import compare
from scout.search.loop import Loop
from scout.search.rules import judge, scope_of
from scout.search.steps import AgencyTour, Kit, PublicPass, ReadingPass, Reception, collect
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
    trips=(
        Trip(
            "Travail",
            Place("Gare de Nantes", 47.2173, -1.5418, "44109"),
            minutes=30,
            level=Level.WISHED,
        ),
        Trip("Famille", Place("Clisson", 47.0871, -1.2826, "44043")),
    ),
)

EARLIER = (timedelta(days=5), timedelta(hours=26), timedelta(minutes=40))
"""Passes that « took place » before the user arrives: hence news, follow-up and drops."""

PAST_CHOICES = (
    (Choice.TO_CONTACT, None, "Appeler l'agence samedi matin.", False),
    (Choice.VISIT_PLANNED, None, "Visite mardi à 18 h. Demander l'âge de la toiture.", True),
    (Choice.DISCARDED, Refusal.PLACE, "", False),
    (Choice.TO_VISIT, None, "", False),
    (Choice.VISITED, None, "Belle lumière, cuisine à refaire.", True),
)


class _Parts(NamedTuple):
    kit: Kit
    sites: tuple[Network, ...]
    web: InventedWeb
    reception: Reception
    tour: AgencyTour
    public: PublicPass


class Stage:
    """The database of the demonstration, its invented sites, and its past."""

    def __init__(self, store: Store, opening: datetime, towns: Towns | None = None) -> None:
        self._store = store
        self._opening = opening
        self._towns = towns or load_towns()
        services = (site for service in SERVICES for site in service.sites)
        store.sources.register((info for info, _ in SITES), services)

    def loop(self, settings: Settings, clock: Clock) -> Loop:
        kit, sites, web, reception, tour, public = self._parts(clock, pause=0.3)
        reader = StandIn(self._store, clock, pause=2).reader
        return Loop(
            self._store,
            _InventedGauge(settings, clock, self._store),
            service.tasks(settings, kit, sites, web, reader, reception, tour=tour, public=public),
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
            kit, sites, web, reception, tour, public = self._parts(clock, pause=0)
            asyncio.run(collect(kit, sites, web))
            asyncio.run(tour.run())
            reader = StandIn(self._store, clock, pause=0).reader
            asyncio.run(ReadingPass(kit, reader, reception).run())
            asyncio.run(public.run())
        stock = self._store.board.inbox(search.id, Tab.STOCK).estates
        # The sites answer in any order: always the same homes, whichever came first.
        stock = sorted(stock, key=lambda one: min(each.external_id for each in one.listings))
        sorted_out = {estate.id for estate in stock[: len(PAST_CHOICES)]}
        for estate, (choice, reason, note, loved) in zip(stock, PAST_CHOICES, strict=False):
            decision = Decision(
                choice=choice, decided_at=moments[1], reason=reason, note=note, loved=loved
            )
            self._store.decisions.save(estate.id, decision)
        # And one that was too dear, until its price went down.
        found, _ = self._store.drops.lowered(limit=50)
        since = [one for one in found if one.drop.at > moments[1] and one.home not in sorted_out]
        if since:
            home = max(since, key=lambda one: (one.drop.before - one.drop.price, one.home)).home
            decision = Decision(
                choice=Choice.DISCARDED, decided_at=moments[1], reason=Refusal.PRICE
            )
            self._store.decisions.save(home, decision)

    def _parts(self, clock: Clock, pause: float) -> _Parts:
        kit = Kit(store=self._store, towns=self._towns, clock=clock, judge=judge, compare=compare)
        sites = tuple(Network(*site, clock, self._opening, self._towns) for site in SITES)
        web = InventedWeb(self._store, clock, pause)
        readers = (ShopReader(clock, self._opening, self._towns),)
        tour = AgencyTour(kit, web, readers, self._agencies)
        public = PublicPass(kit, web, SERVICES)
        return _Parts(kit, sites, web, Reception(kit, sites, readers), tour, public)

    def _agencies(self) -> tuple[Agency, ...]:
        """In the towns of the searches: the user may have just changed them."""
        searches = self._store.searches.all(active_only=True)
        reaches = self._store.public.reaches(trip for one in searches for trip in one.trips)
        scope = scope_of(searches, self._towns, reaches)
        codes = frozenset().union(*(zone.towns for zone in scope.zones))
        return offices(codes, self._towns)


class _Stopped:
    """A moment of the past, in which nothing has to be waited for."""

    def __init__(self, moment: datetime) -> None:
        self._moment = moment

    def now(self) -> datetime:
        return self._moment

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(0)


class _InventedGauge(Guard):
    """The guard itself, which follows the limits chosen on the page. Nobody asks Claude."""

    def __init__(self, settings: Settings, clock: Clock, store: Store) -> None:
        super().__init__(None, settings.claude, clock, limits=store.limits.applied)
        self._resets_at = clock.now() + timedelta(hours=3, minutes=10)

    async def _read_gauge(self) -> Gauge:
        now = self._clock.now()
        while self._resets_at <= now:
            self._resets_at += timedelta(hours=5)
        return Gauge(
            five_hour=Window(34, self._resets_at),
            weekly=Window(12, self._resets_at + timedelta(days=4)),
            read_at=now,
        )
