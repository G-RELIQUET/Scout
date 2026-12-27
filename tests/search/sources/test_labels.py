import pytest

from scout.core.listing import Heating, Orientation, StorageRoom
from scout.search.sources.labels import (
    detached,
    floor,
    heating,
    orientations,
    parking,
    ticked,
    total,
)

NORTH, EAST, SOUTH, WEST = Orientation


@pytest.mark.parametrize(
    ("labels", "expected"),
    [
        (["Gaz individuel"], {Heating.GAS}),
        (["individuel gaz radiateur"], {Heating.GAS}),
        (["Fuel individuel"], {Heating.OTHER}),
        (["Chauffage au sol", "Électrique"], {Heating.ELECTRIC}),
        (["individuel électrique radiateur"], {Heating.ELECTRIC}),
        (["Pompe à chaleur air/eau"], {Heating.HEAT_PUMP}),
        (["electricity", "heat_pump"], {Heating.HEAT_PUMP}),
        (["Climatisation réversible"], {Heating.HEAT_PUMP}),
        (["Collectif", "Gaz de ville"], {Heating.COLLECTIVE, Heating.GAS}),
        (["individual_heating", "wood_stove_standalone"], {Heating.WOOD}),
        (["Poêle à granulés", None, 3], {Heating.WOOD}),
        (["radiateur"], None),
        (["Individuel"], None),
        ([], None),
    ],
)
def test_the_energy_of_a_heating(labels, expected):
    assert heating(*labels) == expected


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Sud-Ouest", {SOUTH, WEST}),
        ("SO", {SOUTH, WEST}),
        ("Est / Ouest", {EAST, WEST}),
        ("Plein sud", {SOUTH}),
        ("Exposition nord-est", {NORTH, EAST}),
        ("Est", {EAST}),
        ("north_west", {NORTH, WEST}),
        ("Traversant", None),
        ("", None),
        (None, None),
    ],
)
def test_an_orientation(label, expected):
    assert orientations(label) == expected


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("RDC", 0),
        ("Rez-de-chaussée", 0),
        ("1er étage", 1),
        ("2ème", 2),
        ("3e", 3),
        ("Étage 4", 4),
        ("1 /3", 1),
        ("5", 5),
        (0, 0),
        ("Dernier étage", None),
        ("Tous", None),
        ("", None),
        (None, None),
        (True, None),
    ],
)
def test_a_floor(label, expected):
    assert floor(label) == expected


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Maison mitoyenne", False),
        ("Mitoyenne d'un côté", False),
        ("Maison semi-individuelle", False),
        ("Maisons jumelées", False),
        ("Maison non-mitoyenne", True),
        ("Maison individuelle", True),
        ("Indépendante", True),
        ("Maison de ville", None),
        (None, None),
    ],
)
def test_a_house_that_stands_alone(label, expected):
    assert detached(label) is expected


def test_a_box_left_empty_is_not_a_no():
    boxes = {StorageRoom.CELLAR: True, StorageRoom.ATTIC: False, StorageRoom.BASEMENT: None}
    assert ticked(boxes) == {StorageRoom.CELLAR}
    assert ticked({StorageRoom.CELLAR: False}) is None
    assert ticked({StorageRoom.CELLAR: "Non"}) is None


@pytest.mark.parametrize(
    ("counts", "expected"),
    [
        ((1, "2", "3 places"), 6),
        ((None, 2), 2),
        ((0, None, "0"), None),  # nobody may have filled them in
        ((), None),
    ],
)
def test_what_is_counted_in_several_places(counts, expected):
    assert total(*counts) == expected


@pytest.mark.parametrize(
    ("counts", "expected"),
    [
        ((1, "2 places"), {"parking_spaces": 3}),
        ((0, None), {"parking_spaces": None}),
        ((True, None), {"parking": True}),
        ((True, 2), {"parking": True}),  # the garage may be a double one: 3, or 4
        ((False, ""), {"parking_spaces": None}),
    ],
)
def test_a_garage_that_nobody_counted_is_not_said_to_be_one_place(counts, expected):
    assert parking(*counts) == expected
