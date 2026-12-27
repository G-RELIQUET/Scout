"""How far one comes from in so many minutes: the isochrones of the IGN, the State's mapmaker.

One request for each of ``MINUTES``, once for each address. The IGN sees the address alone,
neither its name nor the homes that are looked at. Free, without a key, for anyone.
"""

from collections.abc import Iterable, Mapping, Sequence
from datetime import timedelta
from itertools import pairwise
from urllib.parse import urlencode

from scout.core.criteria import TravelMode, Trip
from scout.core.errors import SiteChangedError
from scout.core.geo import Towns
from scout.core.listing import Facts
from scout.core.public import Said, Service
from scout.core.state import SourceInfo
from scout.core.travel import questions
from scout.search.enrich.base import CHANGED, Open, ask, one_by_one

NO_ROAD = "L'IGN ne connaît aucune route à cette adresse. Choisissez-en une autre, tout près."
_PROFILES = {TravelMode.CAR: "car", TravelMode.WALK: "pedestrian"}
_A_CELL = 0.002
"""In degrees. The outlines follow a grid whose cells are half that large: around a place without
any road, or abroad, there is one cell and nothing more."""

_LONGEST = 300
"""Degrees of latitude along one outline, up and down. The longest one seen, of 7 040 points, has
30 of them: far beyond, an answer is made to fill the memory (see ``Outline``)."""


class Trips:
    service = Service.TRIPS
    sites = (
        SourceInfo(
            key=Service.TRIPS,
            label="Trajets (IGN)",
            home="https://data.geopf.fr",
            kinds=frozenset(),
        ),
    )
    lasts = timedelta(days=365)

    def questions(
        self, homes: Iterable[Facts], trips: Iterable[Trip], towns: Towns
    ) -> Iterable[str]:
        return (one for trip in trips for one in questions(trip).values())

    def together(self, about: Sequence[str], towns: Towns) -> Iterable[Sequence[str]]:
        return one_by_one(about, towns)

    async def answer(self, about: Sequence[str], site: Open, towns: Towns) -> Mapping[str, Said]:
        (question,) = about
        found = _outline(await ask(site(self.sites[0]), _address(question)))
        width, height = (max(them) - min(them) for them in zip(*found, strict=True))
        if max(width, height) <= _A_CELL:
            return {question: Said(problem=NO_ROAD)}
        return {question: Said(answer=found)}


def _address(question: str) -> str:
    """From « car 47.23160 -1.54830 30 »."""
    by, latitude, longitude, minutes = question.split()
    asked = {
        "resource": "bdtopo-valhalla",
        "point": f"{longitude},{latitude}",
        "costType": "time",
        "costValue": minutes,
        "timeUnit": "minute",
        "profile": _PROFILES[TravelMode(by)],
        "direction": "arrival",  # from everywhere around to there
        "geometryFormat": "geojson",
        "crs": "EPSG:4326",
    }
    return f"https://data.geopf.fr/navigation/isochrone?{urlencode(asked, safe=',:')}"


def _outline(answer: object) -> list[list[float]]:
    """Longitudes and latitudes, to ten metres: the grid is far coarser."""
    match answer:
        case {"geometry": {"type": "Polygon", "coordinates": [[_, _, _, *_] as ring, *_]}}:
            pass
        case _:
            raise SiteChangedError(CHANGED)
    try:
        found = [[round(float(x), 4), round(float(y), 4)] for x, y in ring]
    except (TypeError, ValueError) as error:
        raise SiteChangedError(CHANGED) from error
    if not all(-180 <= x <= 180 and -90 <= y <= 90 for x, y in found):  # neither NaN
        raise SiteChangedError(CHANGED)
    if sum(abs(after - before) for (_, before), (_, after) in pairwise(found)) > _LONGEST:
        raise SiteChangedError(CHANGED)
    return found
