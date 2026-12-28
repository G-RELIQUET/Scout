"""Which towns to ask a site about, when it is read town by town."""

import pytest

from scout.core.geo import distance, load_towns
from scout.core.listing import Kind
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Target
from scout.search.sources.city_page import fewest, towns_to_ask

TOWNS = load_towns()
HOUSES = frozenset({Kind.HOUSE})


def target(*codes: str, kinds: frozenset[Kind] = HOUSES) -> Target:
    return Target(Scope((Zone(kinds, TOWNS.reachable(codes)),)), TOWNS)


def names(towns) -> list[str]:
    return [town.name for town in towns]


def test_the_largest_towns_come_first():
    asked = towns_to_ask(target("44143", "44109", "44162"), Kind.HOUSE)
    # And not « Pont-Rousseau », a part of Rezé that addresses may name.
    assert names(asked) == ["Nantes", "Saint-Herblain", "Rezé"]


def test_only_the_towns_where_this_kind_is_wanted_are_asked_about():
    flats = frozenset({Kind.APARTMENT})
    both = Scope((Zone(HOUSES, frozenset({"44143"})), Zone(flats, frozenset({"44109"}))))
    assert names(towns_to_ask(Target(both, TOWNS), Kind.HOUSE)) == ["Rezé"]
    assert names(towns_to_ask(Target(both, TOWNS), Kind.APARTMENT)) == ["Nantes"]
    assert towns_to_ask(Target(both, TOWNS), Kind.LAND) == []


@pytest.mark.parametrize(
    ("chosen", "asked"),
    [
        pytest.param("75120", ["Paris 20e Arrondissement"], id="one district"),
        pytest.param("49018", ["Baugé-en-Anjou", "Le Vieil-Baugé"], id="merged"),
    ],
)
def test_a_city_goes_by_district_and_a_former_town_keeps_its_own_page(chosen, asked):
    found = names(towns_to_ask(target(chosen), Kind.HOUSE))
    assert set(asked) <= set(found)
    assert found[0] == asked[0]
    assert "Paris" not in found


def test_a_whole_city_is_asked_for_by_district():
    asked = towns_to_ask(target("69123"), Kind.HOUSE)
    assert len(asked) == 9
    assert all(town.name.startswith("Lyon ") for town in asked)


def test_a_town_that_scout_does_not_know_is_left_out():
    nowhere = Target(Scope((Zone(HOUSES, frozenset({"99999"})),)), TOWNS)
    assert towns_to_ask(nowhere, Kind.HOUSE) == []


def test_results_that_go_far_need_fewer_searches():
    nantes = TOWNS.get("44109")
    around = TOWNS.within(nantes.latitude, nantes.longitude, 20)
    towns = towns_to_ask(target(*(town.insee for town in around)), Kind.HOUSE)
    kept = fewest(towns, 15)
    assert kept[0].name == "Nantes"
    assert 1 < len(kept) < len(towns) / 4
    for town in towns:
        far = (distance(town.latitude, town.longitude, k.latitude, k.longitude) for k in kept)
        assert min(far) <= 15
    # What is put at the same spot as its town is never asked for on its own.
    assert fewest(towns, 0) == [town for town in towns if "-" not in town.insee]
    assert fewest([], 15) == []
