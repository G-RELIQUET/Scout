"""The homes of a search on a map, with the places that count and how far each one reaches."""

from collections.abc import Iterator, Sequence

from fastapi import APIRouter, Depends

from scout.core.criteria import Level, Search, Within
from scout.core.decision import Choice
from scout.core.french import in_short, number
from scout.core.travel import BY, address_of
from scout.dashboard.api import wording
from scout.dashboard.api.around import spot_of
from scout.dashboard.api.tools import Asked, Tools, Unable, Using, after_the_decisions
from scout.dashboard.schemas import Area, Circle, HomeOnMap, MapSent, Pin
from scout.store.board import Estate, Tab

router = APIRouter(dependencies=[Depends(after_the_decisions)])
MOST = 500
"""Homes on one map: beyond, nobody would tell them apart."""

_FOLLOWED = (Choice.TO_CONTACT, Choice.VISIT_PLANNED, Choice.VISITED)


@router.get("/map")
def on_the_map(tools: Using, search_id: Asked) -> MapSent:
    """What the user follows, whatever the search, then what this search leaves to sort, the best
    first. Neither what Scout discards nor what the user gave up.

    404 when there is no such search.
    """
    search = tools.store.searches.get(search_id)
    if search is None:
        raise Unable(404, "Cette recherche n'existe plus. Choisissez-en une autre.")
    board = tools.store.board
    drawers = [board.inbox(search_id, tab, limit=MOST) for tab in (Tab.NEW, Tab.STOCK)]
    chosen, counts = board.decided(_FOLLOWED, limit=MOST), board.choices()
    found = [estate for each in (chosen, *(one.estates for one in drawers)) for estate in each]
    total = sum(one.total for one in drawers) + sum(counts[one] for one in _FOLLOWED)
    homes = [home for estate in found[:MOST] if (home := _home(tools, estate, search_id))]
    return MapSent(
        homes=homes,
        nowhere=len(found[:MOST]) - len(homes),
        hidden=total - len(found[:MOST]),
        pins=[
            Pin(name=trip.name, latitude=trip.to.latitude, longitude=trip.to.longitude, time=None)
            for trip in search.trips
        ],
        areas=list(_areas(tools, search)),
    )


def _home(tools: Tools, estate: Estate, search_id: int) -> HomeOnMap | None:
    known = estate.whole.known
    spot = spot_of(known, tools.towns)
    if spot is None:
        return None
    verdict = estate.verdicts.get(search_id)
    return HomeOnMap(
        id=estate.id,
        title=wording.title(estate.listings[0]),
        price=known.price,
        living_area=known.living_area,
        spot=spot,
        tab=None if estate.decision else estate.tab(search_id),
        outcome=verdict and verdict.outcome,
        choice=estate.decision and estate.decision.choice,
        online=any(listing.withdrawn_at is None for listing in estate.listings),
    )


def _areas(tools: Tools, search: Search) -> Iterator[Area]:
    """Those that the user has drawn. A list of towns has no shape that Scout knows."""
    circle = search.get("radius")
    if circle and circle.level is not Level.IGNORED and isinstance(circle.setting, Within):
        center, kilometers = circle.setting.center, circle.setting.kilometers
        yield Area(
            name=f"{number(kilometers)}\u00a0km autour de {center.label}",
            circle=Circle(
                latitude=center.latitude,
                longitude=center.longitude,
                meters=round(kilometers * 1_000),
            ),
        )
    reaches = tools.store.public.reaches(search.trips)
    for trip in search.trips:
        reach = reaches.get(address_of(trip))
        if reach and trip.minutes and trip.level is not Level.IGNORED:
            yield Area(
                name=f"{trip.name} : {in_short(trip.minutes)} {BY[trip.by]} au plus",
                outline=_turned(reach.outlines[trip.minutes].points),
            )


def _turned(points: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """Latitude first, as everywhere else in this API."""
    return [(latitude, longitude) for longitude, latitude in points]
