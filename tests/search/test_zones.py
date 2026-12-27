"""Where a search looks: what the address of a listing is enough to settle."""

import pytest

from scout.core.criteria import (
    Between,
    Commune,
    Communes,
    Criterion,
    Level,
    OneOf,
    Place,
    TravelMode,
    TravelTime,
    Within,
)
from scout.core.geo import Towns, load_towns
from scout.core.listing import Channel, Fact, Kind, ListingDraft, Origin
from scout.core.scope import zone_of
from scout.search.rules import highest_price, nowhere, scope_of
from scout.search.sources.base import Target
from tests.fakes import NANTES, a_search

CENTRE = Place("Nantes", 47.2316, -1.5483)
SAINT_HERBLAIN = Commune("44162", "Saint-Herblain", "44800")
SAINT_NAZAIRE = Commune("44184", "Saint-Nazaire", "44600")
IN_ARLES = Place("12 rue inventée 13200 Arles", 43.6776, 4.6309, "13004")
"""Far from the centre of its town, one of the widest of France: 15 km."""
REQUIRED = Level.REQUIRED


@pytest.fixture(scope="module")
def towns() -> Towns:
    return load_towns()


def zone(towns: Towns, *criteria: Criterion) -> frozenset[str]:
    """Without the places of these towns, that always come with them."""
    found = zone_of(a_search(*criteria), towns).towns
    return frozenset(code for code in found if not towns.get(code).is_place)


def cities(*communes: Commune, key: str = "cities", level: Level = REQUIRED) -> Criterion:
    return Criterion(key, level, Communes(communes))


def circle(kilometers: float, level: Level = REQUIRED, center: Place = CENTRE) -> Criterion:
    return Criterion("radius", level, Within(center, kilometers))


NO_TOWN = cities(level=Level.IGNORED)


def test_the_kinds_are_those_asked_for(towns):
    kind = Criterion("kind", REQUIRED, OneOf(frozenset({"house", "land"})))
    assert zone_of(a_search(kind), towns).kinds == {Kind.HOUSE, Kind.LAND}


def test_towns_and_circle_add_up(towns):
    assert zone(towns, cities(NANTES)) == {"44109"}
    both = zone(towns, cities(SAINT_NAZAIRE), circle(10))
    assert {"44109", "44162", "44184"} <= both
    assert zone(towns, cities(SAINT_NAZAIRE), circle(10, Level.WISHED)) == {"44184"}


def test_a_town_comes_with_its_places(towns):
    """A site may write « Saint-Marc-sur-Mer » for a home of Saint-Nazaire."""
    found = zone_of(a_search(cities(SAINT_NAZAIRE)), towns).towns
    assert found == {"44184", "44184-saint-marc-sur-mer"}


@pytest.mark.parametrize(
    ("center", "kilometers", "expected"),
    [
        (IN_ARLES, 2, {"13004"}),
        (Place("Rue inventée 44000 Nantes", 47.2325, -1.5490, "44109"), 0.5, {"44109"}),
        # Saved before Scout knew the code of the town: the closest centre has to do.
        (Place("Rue inventée 44000 Nantes", 47.2325, -1.5490), 0.5, {"44109"}),
        # A listing in this district may only say « Paris ».
        (Place("Rue inventée 75020 Paris", 48.8646, 2.3984, "75120"), 0.1, {"75120", "75056"}),
        (Place("Au large", 45.0, -8.0), 5, set()),
        (Place("Au large", 45.0, -8.0, "99999"), 5, set()),
    ],
)
def test_the_town_of_an_address_counts_however_small_the_circle(
    towns, center, kilometers, expected
):
    assert zone(towns, NO_TOWN, circle(kilometers, center=center)) == expected


def test_the_town_of_an_address_adds_to_those_of_the_circle(towns):
    around = zone(towns, NO_TOWN, circle(8, center=IN_ARLES))
    assert "13004" in around
    assert {towns.get(code).name for code in around - {"13004"}} >= {"Fourques"}


def test_a_search_without_any_town_is_told_by_its_name(towns):
    excluded = cities(NANTES, key="excluded_cities")
    searches = [a_search(), a_search(excluded, name="Perdue"), a_search(name="Une autre")]
    (sentence,) = nowhere(searches, scope_of(searches, towns))
    assert sentence.startswith("La recherche « Perdue » ne couvre aucune commune.")
    assert nowhere([], scope_of([], towns)) == []


@pytest.mark.parametrize(
    ("criteria", "limit"),
    [
        ([], 350_000),
        ([Criterion("price_margin", Level.WISHED, Between(maximum=5))], 367_500),
        ([Criterion("price_margin", Level.IGNORED, Between(maximum=5))], 350_000),
        ([Criterion("price", REQUIRED, Between(minimum=100_000))], None),
        ([Criterion("price", Level.IGNORED, Between(maximum=350_000))], None),
    ],
)
def test_what_a_search_accepts_to_pay(criteria, limit):
    assert highest_price(a_search(*criteria)) == limit


def test_an_excluded_town_leaves_the_zone_only_when_it_is_required(towns):
    excluded = cities(SAINT_HERBLAIN, key="excluded_cities")
    assert "44162" not in zone(towns, circle(10), excluded)
    wished = cities(SAINT_HERBLAIN, key="excluded_cities", level=Level.WISHED)
    assert "44162" in zone(towns, circle(10), wished)


def test_a_travel_time_only_removes_what_is_out_of_reach(towns):
    walk = Criterion("travel_time", REQUIRED, TravelTime(CENTRE, 30, TravelMode.WALK))
    assert zone(towns, cities(NANTES, SAINT_NAZAIRE), walk) == {"44109"}
    drive = Criterion("travel_time", REQUIRED, TravelTime(CENTRE, 20))
    alone = a_search(cities(NANTES, level=Level.IGNORED), drive)
    assert {"44109", "44162"} <= zone_of(alone, towns).towns
    assert "44184" not in zone_of(alone, towns).towns


def test_a_district_is_also_looked_for_under_the_name_of_its_city(towns):
    district = Commune("75120", "Paris 20e Arrondissement", "75020")
    assert zone(towns, cities(district)) == {"75120", "75056"}
    assert len(zone(towns, cities(Commune("75056", "Paris", "75001")))) == 21


def test_the_address_of_a_listing_tells_whether_to_open_it(towns):
    target = Target(scope_of([a_search()], towns), towns)

    def wanted(**facts: str) -> bool:
        lead = ListingDraft(
            source="exemple",
            external_id="A1",
            channel=Channel.SITE,
            facts=tuple(Fact(name, value, Origin.ADDRESS) for name, value in facts.items()),
        )
        return target.wants(lead)

    assert wanted(kind="house", city="nantes", postcode="44300")
    assert wanted(city="nantes")  # the kind is not in the address
    assert not wanted(kind="apartment", city="nantes")
    assert not wanted(kind="house", city="rennes")
    assert not wanted(kind="house")
    assert not Target(scope_of([], towns), towns).wants(
        ListingDraft(source="x", external_id="1", channel=Channel.SITE)
    )
