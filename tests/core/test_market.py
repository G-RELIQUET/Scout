"""What homes alike were sold for: which sales count, and why there may be nothing to say."""

import json
from dataclasses import replace
from datetime import date

import pytest

from scout.core.geo import Towns, load_towns
from scout.core.listing import Facts, Kind, Newness, SaleForm
from scout.core.market import (
    ENOUGH,
    Market,
    NoMarket,
    Sales,
    beside_the_sales,
    market_of,
    towns_to_ask,
)

NANTES = "44109"
HOUSE = Facts(kind=Kind.HOUSE, price=300_000, living_area=100, city="Nantes", postcode="44000")
SINCE, UNTIL = date(2024, 7, 1), date(2026, 6, 30)


@pytest.fixture(scope="module")
def towns() -> Towns:
    return load_towns()


def sales(*homes: tuple[int, int], kind: Kind = Kind.HOUSE, since=SINCE, until=UNTIL) -> Sales:
    """Each home: its price per m², and its area."""
    return Sales(since, until, {kind: tuple((euros * area, area) for euros, area in homes)})


def alike(*euros: int, area: int = 100) -> list[tuple[int, int]]:
    return [(one, area) for one in euros]


def market(towns: Towns, *homes: tuple[int, int], home: Facts = HOUSE) -> Market:
    found = market_of(home, towns, {NANTES: sales(*homes)})
    assert isinstance(found, Market)
    return found


def reason(towns: Towns, home: Facts, known=None) -> str:
    found = market_of(home, towns, {NANTES: sales()} if known is None else known)
    assert isinstance(found, NoMarket)
    return found.reason


# --- A price beside the others ------------------------------------------------------------------


def test_the_middle_price_and_half_of_the_sales(towns):
    found = market(towns, *alike(*range(2_000, 4_200, 200)))  # eleven of them
    assert (found.low, found.usual, found.high) == (2_500, 3_000, 3_500)
    assert (found.asked, found.gap, found.count) == (3_000, 0, 11)
    assert (found.since, found.until) == (SINCE, UNTIL)


@pytest.mark.parametrize(("price", "gap"), [(330_000, 0.1), (240_000, -0.2), (300_000, 0)])
def test_the_gap_is_a_share_of_the_usual_price(towns, price, gap):
    found = market(towns, *alike(*[3_000] * ENOUGH), home=replace(HOUSE, price=price))
    assert found.gap == pytest.approx(gap)


def test_homes_of_about_the_same_size_come_first(towns):
    """A small house costs more per m²: mixed with the others, it would lie."""
    small, close = alike(*[6_000] * 20, area=55), alike(*[3_000] * ENOUGH, area=75)
    found = market(towns, *small, *close)
    assert (found.usual, found.count, found.smallest, found.largest) == (3_000, ENOUGH, 75, 75)


def test_the_others_count_when_too_few_are_close(towns):
    small, close = alike(*[6_000] * 9, area=55), alike(*[3_000] * (ENOUGH - 1), area=125)
    far = alike(*[9_000] * 50, area=151)
    found = market(towns, *small, *close, *far)
    assert (found.count, found.smallest, found.largest) == (18, 55, 125)


def test_too_few_sales_say_nothing(towns):
    known = {NANTES: sales(*alike(*[3_000] * (ENOUGH - 1)), *alike(*[3_000] * 50, area=300))}
    assert reason(towns, HOUSE, known) == (
        "Trop peu de biens semblables vendus dans la commune en deux ans."
    )


def test_a_flat_is_not_held_against_houses(towns):
    flat = replace(HOUSE, kind=Kind.APARTMENT)
    known = {NANTES: sales(*alike(*[3_000] * 50))}
    assert "Trop peu" in reason(towns, flat, known)
    known = {NANTES: sales(*alike(*[3_000] * 50), kind=Kind.APARTMENT)}
    assert isinstance(market_of(flat, towns, known), Market)


# --- Whose sales --------------------------------------------------------------------------------


def test_the_sales_of_its_town(towns):
    assert towns_to_ask(HOUSE, towns) == {NANTES}


def test_a_former_town_has_the_sales_of_the_town_that_holds_it(towns):
    """Champtoceaux is part of Orée-d'Anjou since 2015."""
    home = replace(HOUSE, city="Champtoceaux", postcode=None, insee="49069")
    assert towns.get("49069").part_of == "49126"
    assert towns_to_ask(home, towns) == {"49126"}


def test_a_city_with_districts_is_asked_about_each(towns):
    fifteenth = replace(HOUSE, city="Paris", postcode="75015")
    assert towns_to_ask(fifteenth, towns) == {"75115"}
    paris = replace(HOUSE, city="Paris", postcode=None)
    codes = towns_to_ask(paris, towns)
    assert codes == {f"751{district:02}" for district in range(1, 21)}
    early, late = date(2024, 1, 1), date(2026, 9, 30)
    known = {code: sales((10_000, 100)) for code in codes}
    assert isinstance(market_of(paris, towns, known), Market)
    known |= {"75101": sales(since=early), "75120": sales((10_000, 100), until=late)}
    found = market_of(paris, towns, known)
    assert (found.count, found.since, found.until) == (19, early, late)
    # One district lacks: the middle price would be that of the others.
    del known["75116"]
    assert not market_of(paris, towns, known).lasting


def test_the_places_that_a_district_holds_have_no_sales_of_their_own(towns):
    """L'Estaque is in the sixteenth district of Marseille."""
    marseille = replace(HOUSE, city="Marseille", postcode=None)
    assert towns_to_ask(marseille, towns) == {f"132{district:02}" for district in range(1, 17)}


# --- Why there may be nothing to say --------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"kind": Kind.LAND}, "Scout ne compare que les maisons et les appartements."),
        ({"kind": None}, "Scout ne compare que les maisons et les appartements."),
        ({"price": None}, "Prix non précisé."),
        ({"living_area": None}, "Surface habitable non précisée."),
        ({"newness": Newness.NEW}, "Un logement neuf se vend plus cher que les anciens"),
        (
            {"sale_forms": frozenset({SaleForm.LIFE_ANNUITY})},
            "Le prix d'une vente particulière ne se compare pas aux autres.",
        ),
        ({"city": None, "postcode": None}, "Commune non précisée."),
        (
            {"city": None, "postcode": "44150"},
            "L'annonce ne dit pas sûrement dans quelle commune est ce bien.",
        ),
        ({"city": "Strasbourg", "postcode": "67000"}, "L'État ne publie pas les ventes en Alsace"),
    ],
)
def test_what_can_never_be_compared_is_not_asked_about(towns, change, why):
    home = replace(HOUSE, **change)
    found = market_of(home, towns, {})
    assert isinstance(found, NoMarket)
    assert found.reason.startswith(why)
    assert found.reason.endswith(".")
    assert found.lasting
    assert towns_to_ask(home, towns) == frozenset()


@pytest.mark.parametrize("forms", [frozenset(), frozenset({SaleForm.TENANTED})])
def test_a_tenant_does_not_change_what_a_price_means(towns, forms):
    assert towns_to_ask(replace(HOUSE, sale_forms=forms), towns) == {NANTES}


def test_a_town_that_nobody_asked_about_may_come(towns):
    found = market_of(HOUSE, towns, {"44143": sales()})
    assert found == NoMarket(
        "Scout n'a pas encore demandé les ventes de cette commune.", lasting=False
    )


# --- Words ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("share", "says"),
    [
        (8, "8\u202f% de plus que les ventes récentes"),
        (-12, "12\u202f% de moins que les ventes récentes"),
        (0, "au prix des ventes récentes"),
    ],
)
def test_how_far_from_the_sales(share, says):
    assert beside_the_sales(share).replace("\u00a0", "\u202f") == says


# --- How they are kept ----------------------------------------------------------------------------


def test_sales_survive_the_base():
    kept = Sales(SINCE, UNTIL, {Kind.HOUSE: ((300_000, 100),), Kind.APARTMENT: ()})
    assert Sales.from_plain(json.loads(json.dumps(kept.to_plain()))) == kept


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {},
        {"since": "2024-07-01", "until": "2026-06-30"},
        {"since": "hier", "until": "2026-06-30", "homes": {}},
        {"since": "2024-07-01", "until": "2026-06-30", "homes": {"castle": []}},
        {"since": "2024-07-01", "until": "2026-06-30", "homes": {"house": [[1]]}},
        {"since": "2024-07-01", "until": "2026-06-30", "homes": {"house": [["x", 1]]}},
        {"since": "2024-07-01", "until": "2026-06-30", "homes": []},
    ],
)
def test_what_is_no_sales_is_refused(data):
    with pytest.raises(ValueError, match=r".+"):
        Sales.from_plain(data)
