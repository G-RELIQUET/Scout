"""What public data say around a home: its trips, its price beside past sales, its risks.

Everything comes from what the loop has kept (``store.public``): no page waits for a public
service. What lacks says why, for a home without any known risk is not one that nobody asked
about.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime

from scout.core.criteria import MINUTES, Search, TravelMode, Trip
from scout.core.french import bare, day_of, in_short, month_of, number
from scout.core.geo import Towns, blurred
from scout.core.listing import Facts, Kind
from scout.core.market import NoMarket, beside_the_sales, market_of, towns_to_ask
from scout.core.public import Known, Service
from scout.core.risks import Danger, Dangers, place_of
from scout.core.travel import BY, Reach, address_of, questions, ride_of
from scout.core.verdict import Finding
from scout.dashboard.api.tools import Tools
from scout.dashboard.schemas import Around, DangerSent, MarketSent, Pin, Spot, TripTime

_NOWHERE = "L'annonce ne dit pas sûrement dans quelle commune est ce bien."
_NOT_ASKED = (
    "Pas encore demandé. Scout le demande pour les biens qu'il retient, ceux qu'il vous laisse"
    " vérifier et ceux que vous suivez."
)
_NOT_MEASURED = (
    "L'IGN n'a pas encore calculé ce temps. Scout le lui demande quand il est en marche."
)
_TURNED_OFF = "Vous avez coupé ce service dans « Sources »."
_KINDS = {Kind.HOUSE: "maisons", Kind.APARTMENT: "appartements"}
_IN_THE_SQUARE = 1_000  # metres: how far from there a blurred position may be, or so
_IN_THE_TOWN = 3_000


def trips_of(searches: Iterable[Search]) -> list[Trip]:
    """The places that count, each of them once, whatever the searches that name it."""
    found: dict[tuple[str, str], Trip] = {}
    for search in searches:
        for trip in search.trips:
            found.setdefault((bare(trip.name), address_of(trip)), trip)
    return list(found.values())


def way_to(tools: Tools, trips: Sequence[Trip]) -> Callable[[Facts], list[TripTime]]:
    """How long these trips take from a home. The outlines are read once for them all."""
    reaches = tools.store.public.reaches(trips)
    problems = tools.store.public.problems(
        Service.TRIPS, {one for trip in trips for one in questions(trip).values()}
    )
    otherwise = _silence(tools, Service.TRIPS) if trips else ""
    silent = {
        address_of(trip): next(filter(None, map(problems.get, questions(trip).values())), otherwise)
        for trip in trips
    }

    def times(home: Facts) -> list[TripTime]:
        return [
            _time(home, trip, reaches.get(address_of(trip)), silent[address_of(trip)], tools.towns)
            for trip in trips
        ]

    return times


def _silence(tools: Tools, service: Service) -> str:
    """Why nothing is known of a question that has no answer of its own."""
    state = tools.store.sources.services().get(service)
    if state is not None and not state.enabled:
        return _TURNED_OFF
    if state is not None and state.problem:
        return state.problem
    return _NOT_MEASURED if service is Service.TRIPS else _NOT_ASKED


def _time(home: Facts, trip: Trip, reach: Reach | None, silent: str, towns: Towns) -> TripTime:
    ride = reach and ride_of(home, towns, trip, reach)
    if ride is None:
        missing = _NOWHERE if reach else silent
        return TripTime(name=trip.name, by=trip.by, time=None, rough=False, missing=missing)
    time = in_short(ride.minutes) if ride.minutes else f"plus de {in_short(MINUTES[-1])}"
    return TripTime(name=trip.name, by=trip.by, time=time, rough=bool(ride.margin), missing=None)


def around(tools: Tools, home: Facts, searches: Sequence[Search]) -> Around:
    """For the page of one home. ``searches``: those that the user has going."""
    trips, public = trips_of(searches), tools.store.public
    known: Known = public.about([home], trips, tools.towns)
    times = way_to(tools, trips)(home)
    market, no_market = _market(tools, home, known)
    place = place_of(home, tools.towns)
    dangers = known.dangers.get(place) if place else None
    asked = public.asked(Service.RISKS, [place]).get(place) if place else None
    return Around(
        spot=spot_of(home, tools.towns),
        pins=[
            Pin(
                name=trip.name,
                latitude=trip.to.latitude,
                longitude=trip.to.longitude,
                time=time.time,
            )
            for trip, time in zip(trips, times, strict=True)
        ],
        trips=times,
        trips_source=_about_the_trips(trips) if trips else None,
        market=market,
        no_market=no_market,
        dangers=_dangers(dangers) if dangers else [],
        no_dangers=None
        if dangers
        else (asked and asked.problem) or (_silence(tools, Service.RISKS) if place else _NOWHERE),
        dangers_source=_report(dangers, asked.dated, asked.answered_at)
        if dangers and asked
        else None,
        dangers_page=dangers.page if dangers else None,
    )


def spot_of(home: Facts, towns: Towns) -> Spot | None:
    if home.latitude is not None and home.longitude is not None:
        spot = home.latitude, home.longitude
        if blurred(*spot) != spot:
            says = "Position donnée par l'annonce. Elle peut être à une rue près."
            return Spot(latitude=spot[0], longitude=spot[1], around=0, says=says)
        says = "Position approximative donnée par l'annonce, à un kilomètre près."
        return Spot(latitude=spot[0], longitude=spot[1], around=_IN_THE_SQUARE, says=says)
    match towns.of(home):
        case (town,):
            return Spot(
                latitude=town.latitude,
                longitude=town.longitude,
                around=_IN_THE_TOWN,
                says="L'annonce ne donne que la commune : voici son centre.",
            )
    return None


def _about_the_trips(trips: Sequence[Trip]) -> str:
    by = sorted({trip.by for trip in trips}, key=list(TravelMode).index)
    ways = " et ".join(BY[one] for one in by)
    return f"Durées {ways}, sans les bouchons, de cinq en cinq minutes. Itinéraires de l'IGN."


def _market(tools: Tools, home: Facts, known: Known) -> tuple[MarketSent | None, str | None]:
    found = market_of(home, tools.towns, known.sales)
    if isinstance(found, NoMarket):
        return None, found.reason if found.lasting else _why_no_sales(tools, home)
    low, high = number(round(found.low)), number(round(found.high))
    sold = f"{found.count} {_KINDS[home.kind]} de {found.smallest} à {found.largest} m²"
    return (
        MarketSent(
            says=beside_the_sales(round(found.gap * 100)),
            asked=round(found.asked),
            low=round(found.low),
            usual=round(found.usual),
            high=round(found.high),
            sales=f"{sold} vendus dans cette commune, la moitié entre {low} et {high} €/m²."
            if home.kind is Kind.APARTMENT
            else f"{sold} vendues dans cette commune, la moitié entre {low} et {high} €/m².",
            source=f"Ventes publiées par l'État, de {month_of(found.since)} à"
            f" {month_of(found.until)}.",
        ),
        None,
    )


def _why_no_sales(tools: Tools, home: Facts) -> str:
    problems = tools.store.public.problems(Service.SALES, towns_to_ask(home, tools.towns))
    return next(iter(problems.values()), None) or _silence(tools, Service.SALES)


_FINDINGS: Mapping[bool | None, Finding] = {
    True: Finding.NOT_MET,
    False: Finding.MET,
    None: Finding.UNKNOWN,
}


def _dangers(them: Dangers) -> list[DangerSent]:
    """The three that a search may refuse, then the others."""

    def said(one: Danger) -> str:
        name = f"{one.name[:1].upper()}{one.name[1:]}"
        if one.here is False and not one.level:
            return f"{name} : rien de connu {'dans la commune' if them.whole_town else 'ici'}"
        return f"{name} : {one.level}" if one.level else name

    return [
        DangerSent(finding=_FINDINGS[one.here], text=said(one))
        for one in (*them.asked.values(), *them.others)
    ]


def _report(them: Dangers, dated: date | None, answered_at: datetime | None) -> str:
    day = dated or (answered_at and answered_at.astimezone().date())
    asked = f", consulté le {day_of(day)}" if day else ""
    about = (
        " Sur toute la commune : l'annonce ne dit pas où est le bien." if them.whole_town else ""
    )
    return f"Géorisques{asked}.{about}"
