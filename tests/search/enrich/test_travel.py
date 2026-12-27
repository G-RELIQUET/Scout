"""What the IGN is asked for a place that counts, and how its outlines are read."""

import asyncio
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from scout.core.criteria import MINUTES, Place, TravelMode, Trip
from scout.core.errors import PageGoneError, SiteBrokenError, SiteChangedError
from scout.core.geo import Towns
from scout.core.listing import Facts
from scout.core.public import Said, Service
from scout.core.travel import Outline, questions
from scout.search.enrich.travel import NO_ROAD, Trips
from scout.search.sources.base import Page

WORK = Trip("Travail", Place("12 rue inventée, Nantes", 47.23161, -1.54832), minutes=30)
QUESTION = questions(WORK)[30]
TOWNS = Towns(())
RING = [[-1.8, 47.1], [-1.2, 47.1], [-1.2, 47.4123456], [-1.8, 47.4], [-1.8, 47.1]]


class Site:
    """The door of the IGN: always the same answer."""

    def __init__(self, answer) -> None:
        self.answer = answer
        self.asked: list[str] = []

    async def page(self, url: str) -> Page:
        self.asked.append(url)
        if isinstance(self.answer, Exception):
            raise self.answer
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
        return Page(url, text)


def said(answer, question: str = QUESTION) -> Said:
    found = asyncio.run(Trips().answer([question], lambda info: Site(answer), TOWNS))
    assert found.keys() == {question}
    return found[question]


def drawing(ring) -> dict:
    """An answer of the IGN, without what Scout leaves aside."""
    return {"costValue": 30, "geometry": {"type": "Polygon", "coordinates": [ring]}}


def test_one_question_for_each_time_and_nothing_of_the_homes():
    walk = Trip("Famille", Place("Angers", 47.4784, -0.5632), TravelMode.WALK)
    asked = list(Trips().questions([Facts(city="Nantes")], [WORK, walk], TOWNS))
    assert asked == [*questions(WORK).values(), *questions(walk).values()]
    assert len(asked) == 2 * len(MINUTES)
    assert [list(some) for some in Trips().together(asked, TOWNS)] == [[one] for one in asked]


@pytest.mark.parametrize(("by", "profile"), [("car", "car"), ("walk", "pedestrian")])
def test_the_ign_is_asked_where_and_how_long_never_who(by, profile):
    site = Site(drawing(RING))
    asyncio.run(Trips().answer([f"{by} 47.23161 -1.54832 30"], lambda info: site, TOWNS))
    (url,) = site.asked
    address = urlsplit(url)
    assert f"{address.scheme}://{address.netloc}" == Trips.sites[0].home
    assert address.path == "/navigation/isochrone"
    assert {name: value for name, (value,) in parse_qs(address.query).items()} == {
        "resource": "bdtopo-valhalla",
        "point": "-1.54832,47.23161",
        "costType": "time",
        "costValue": "30",
        "timeUnit": "minute",
        "profile": profile,
        "direction": "arrival",
        "geometryFormat": "geojson",
        "crs": "EPSG:4326",
    }


def test_an_outline_is_kept_to_ten_metres():
    found = said(drawing(RING))
    assert found.answer == [[-1.8, 47.1], [-1.2, 47.1], [-1.2, 47.4123], [-1.8, 47.4], [-1.8, 47.1]]
    assert Outline.of(found.answer).holds(47.2, -1.5)


def test_a_hole_is_left_aside():
    answer = drawing(RING)
    answer["geometry"]["coordinates"].append([[-1.5, 47.2], [-1.4, 47.2], [-1.4, 47.3]])
    assert said(answer) == said(drawing(RING))


def test_an_outline_made_to_fill_the_memory_is_refused():
    """Each side is written down for every kilometre that it crosses: a small answer would hold
    millions of them."""
    comb = [[0.0001 * n, 45.0 + n % 2] for n in range(20_000)]
    with pytest.raises(SiteChangedError):
        said(drawing(comb))
    assert said(drawing([*comb[:300], comb[0]])).answer, "ten times the longest one seen"


def test_no_road_around():
    """Abroad, or in the middle of a lake: the IGN draws one cell of its grid."""
    x, y, half = 4.3517, 50.8466, 0.000875
    cell = [[x, y + half], [x - half, y + half], [x - half, y - half], [x + half, y - half]]
    assert said(drawing(cell)) == Said(problem=NO_ROAD)


@pytest.mark.parametrize(
    "answer",
    [
        {},
        [],
        None,
        {"geometry": None},
        {"geometry": {"type": "MultiPolygon", "coordinates": [[RING]]}},
        {"geometry": {"type": "Polygon", "coordinates": []}},
        drawing([]),
        drawing(RING[:2]),
        drawing([["x", 47.1]] * 4),
        drawing([[1, 2, 3]] * 4),
        drawing([1, 2, 3, 4]),
        drawing([[-1.8, 47.1], [-1.2, 47.1], [-1.2, 1e9], [-1.8, 47.4]]),
        '{"geometry": {"type": "Polygon", "coordinates": [[[NaN, 1], [2, 3], [4, 5], [6, 7]]]}}',
    ],
)
def test_an_answer_of_another_shape_is_a_changed_service(answer):
    with pytest.raises(SiteChangedError, match="mettez Scout à jour"):
        said(answer)


@pytest.mark.parametrize(
    "answer", ["<!doctype html><title>Maintenance</title>", "", PageGoneError("Ailleurs.")]
)
def test_a_page_for_people_in_its_place_is_a_closed_service(answer):
    with pytest.raises(SiteBrokenError, match="fermé pour le moment"):
        said(answer)


def test_its_first_site_bears_the_name_of_the_service():
    """That is where the user turns it off."""
    assert Trips.service is Service.TRIPS
    assert Trips.sites[0].key == Service.TRIPS
    assert not Trips.sites[0].kinds
