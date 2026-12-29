"""Homes invented around Nantes and Angers, each listed twice.

A home taken for another one disappears behind it: most of these pairs are traps, and what
matters is that none of them comes out as ``SAME``.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import combinations
from random import Random
from time import process_time
from typing import Any

import pytest

from scout.core.listing import Channel, Fact, Listing, ListingDraft, Origin, PricePoint
from scout.core.pairs import Comparison, Likeness
from scout.core.portals import PASTED
from scout.search.group import compare, says_the_same
from tests.patience import in_time

SAME, UNSURE, UNLIKELY, DIFFERENT = Likeness
NOW = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)

# Long enough for Claude to read, and nothing in them that both would share.
ONE_TEXT = (
    "Au calme, à deux pas des commerces et de l'école, une belle pièce de vie tournée vers le "
    "sud, une cuisine équipée, un coin bureau et des chambres confortables. La toiture et la "
    "décoration sont au goût du jour. Venez la découvrir avec nous."
)
OTHER_TEXT = (
    "Votre agence vous présente en exclusivité une adresse lumineuse, proche des transports. "
    "Elle se compose d'une entrée, d'un séjour traversant, d'une cuisine aménagée et, plus haut, "
    "des chambres avec leur salle de bains. À visiter sans tarder."
)
COSTS = "Dépenses annuelles d'énergie estimées entre 1 230 € et 1 730 €."
COPIED = "mêmes phrases dans les deux annonces"

VILLAGE = {"city": "Savennières", "postcode": "49170"}  # 1 300 people
SMALL_TOWN = {"insee": "44120", "city": "Le Pellerin", "postcode": "44640"}  # 5 300
SUBURB = {"city": "Rezé", "postcode": "44400"}  # 44 000
CITY = {"city": "Angers", "postcode": "49000"}  # 159 000


def a_listing(
    source: str,
    *,
    title: str = "",
    text: str = "",
    description: str = ONE_TEXT,
    before: tuple[int, ...] = (),
    **facts: Any,
) -> ListingDraft:
    """A house in the village, or in the town that it names. None removes a fact.

    ``text`` goes before the description. ``before``: the prices that Scout saw earlier.
    """
    town = {} if facts.keys() & {"city", "insee"} else VILLAGE
    facts = {"kind": "house", **town} | facts
    draft = ListingDraft(
        source=source,
        external_id="A1",
        channel=Channel.SITE,
        title=title,
        description=f"{text} {description}".strip(),
        facts=tuple(Fact(k, v, Origin.FIELD) for k, v in facts.items() if v is not None),
    )
    if not before:
        return draft
    return Listing(
        **{name: getattr(draft, name) for name in ListingDraft.__slots__},
        id=1,
        property_id=1,
        first_seen_at=NOW,
        last_seen_at=NOW,
        prices=tuple(PricePoint(price, NOW) for price in (*before, facts["price"])),
    )


def compared(
    one: dict[str, Any] | None = None,
    other: dict[str, Any] | None = None,
    *,
    one_site: bool = False,
    **both: Any,
) -> Comparison:
    """What comes of two listings: ``both`` say this, and each of them that.

    The order never matters: checked each time. Narrow spaces are made plain, to be read here.
    """
    a = a_listing("agence-a", **both | (one or {}))
    b = a_listing(
        "agence-a" if one_site else "agence-b",
        **{"description": OTHER_TEXT} | both | (other or {}),
    )
    found = compare(a, b)
    assert compare(b, a) == found
    assert len(found.reasons) <= 3
    return Comparison(found.likeness, tuple(why.replace("\u202f", " ") for why in found.reasons))


# --- The whole of it --------------------------------------------------------------------------


def test_a_home_sold_by_two_agencies_is_recognised():
    found = compared(
        {"living_area": 112.37, "price": 289_000},
        {"living_area": 112, "price": 295_000, "text": "Maison de 112,37 m² habitables."},
        **SUBURB,
        land_area=812,
        year_built=1987,
        bedrooms=4,
    )
    assert found.likeness is SAME
    assert found.reasons == (  # the strongest first, three at most
        "même surface de 112,37 m²",
        "même terrain de 812 m²",
        "même année de construction (1987)",
    )


def test_two_homes_of_a_town_are_told_apart():
    found = compared(
        {"price": 289_000, "living_area": 104, "land_area": 812, "bedrooms": 3},
        {"price": 465_000, "living_area": 170, "land_area": 2_350, "bedrooms": 5},
        **SUBURB,
        energy_class="D",
        ghg_class="B",
    )
    assert found.likeness is DIFFERENT
    assert found.reasons == (  # and nothing of what they share
        "prix différents (289 000 € et 465 000 €)",
        "surfaces différentes (104 et 170 m²)",
        "terrains différents (812 et 2 350 m²)",
    )


@pytest.mark.parametrize(
    ("other", "likeness"),
    [
        ({}, UNLIKELY),
        ({"rooms": 8}, UNLIKELY),  # each agency has its own way to count them
        ({"bedrooms": 5}, DIFFERENT),
        ({"bedrooms": 4, "energy_class": "D"}, UNLIKELY),
        ({"energy_class": "E"}, DIFFERENT),
    ],
)
def test_one_difference_may_be_a_mistake_and_several_are_not(other, likeness):
    """An agency that gives the number of a listing to another home changes nearly all of it."""
    one = {"price": 289_000, "rooms": 5, "bedrooms": 3, "energy_class": "D"}
    assert compared(one, {"price": 465_000, **other}).likeness is likeness


def test_claude_is_told_which_doubts_are_the_most_promising():
    price, both = {"price": 289_000}, {"price": 289_000, "bedrooms": 4}
    doubts = [
        compare(
            a_listing("agence-a", **same), a_listing("agence-b", description=OTHER_TEXT, **same)
        )
        for same in (price, both)
    ]
    assert [found.likeness for found in doubts] == [UNSURE, UNSURE]
    assert 0 <= doubts[0].odds < doubts[1].odds


def test_the_reasons_are_written_as_everywhere_in_scout():
    one = a_listing("agence-a", price=289_000, land_area=1_812)
    other = a_listing("agence-b", price=289_000, land_area=1_812, description=OTHER_TEXT)
    plot, price = "même terrain de 1\u202f812\u202fm²", "même prix (289\u202f000\u202f€)"
    assert compare(one, other).reasons == (plot, price)


EVERYTHING = {
    "transaction": "sale",
    "newness": "existing",
    "sale_forms": frozenset(),
    "living_area": 104.5,
    "land_area": 812,
    "rooms": 6,
    "bedrooms": 4,
    "floor": 1,
    "energy_class": "D",
    "ghg_class": "B",
    "year_built": 1987,
    "text": f"Séjour de 34,20 m² et atelier. {COSTS}",
}


def test_silence_proves_nothing_either_way():
    assert compared({}, EVERYTHING) == Comparison(UNLIKELY)
    same_price = Comparison(UNSURE, ("même prix (289 000 €)",))
    assert compared({}, EVERYTHING, price=289_000) == same_price


# --- It takes proof ---------------------------------------------------------------------------

BUILT_TOGETHER = {  # the houses of a street may well share these
    "plot": {"land_area": 412},
    "area": {"living_area": 112.37},
    "rooms": {"text": "Séjour de 34,20 m² et chambre de 12,85 m²."},
}
ITS_OWN = {  # but hardly ever these
    "price": {"price": 289_000},
    "costs": {"text": COSTS},
    "large plot": {"land_area": 812},
    "sentences": {"description": ONE_TEXT},
}
PROOFS = BUILT_TOGETHER | ITS_OWN
PAIRS = [pair for pair in combinations(PROOFS, 2) if pair != ("plot", "large plot")]
OLD = {"year_built": 1987}  # for one of the two: as a clue, it would weigh too


def together(names: tuple[str, ...]) -> dict[str, Any]:
    """What two listings share that bring all these proofs."""
    parts = [PROOFS[name] for name in names]
    facts = {name: value for part in parts for name, value in part.items()}
    return facts | {"text": " ".join(part.get("text", "") for part in parts)}


@pytest.mark.parametrize("name", PROOFS)
def test_a_single_proof_is_a_doubt_but_for_a_text_that_was_copied(name):
    """Even in a village. Two people never describe a home in the same sentences."""
    likeness = compared(OLD, **PROOFS[name]).likeness
    assert likeness is (SAME if name == "sentences" else UNSURE)


@pytest.mark.parametrize("names", PAIRS, ids="+".join)
def test_two_proofs_tell_an_old_house(names):
    assert compared(OLD, **together(names)).likeness is SAME


@pytest.mark.parametrize("names", PAIRS, ids="+".join)
def test_a_new_street_has_ten_houses_on_the_same_plot(names):
    likeness = compared({"year_built": 2019}, **together(names)).likeness
    assert likeness is (UNSURE if set(names) <= set(BUILT_TOGETHER) else SAME)


@pytest.mark.parametrize(
    ("one", "other", "likeness"),
    [
        ({"year_built": 2009}, {}, SAME),
        ({"year_built": 2010}, {}, UNSURE),
        ({"year_built": 1987}, {"year_built": 2019}, UNSURE),  # one of them guessed
        ({"energy_class": "D"}, {}, SAME),
        ({"energy_class": "B"}, {}, UNSURE),  # hardly any old house has it
        ({"energy_class": "A"}, {"energy_class": "D"}, UNSURE),
        ({"energy_class": "B", "year_built": 1902}, {}, SAME),
        ({}, {}, UNSURE),  # of any age
    ],
)
def test_the_age_of_a_house_comes_from_its_year_or_from_its_letter(one, other, likeness):
    assert compared(one, other, land_area=412, living_area=112.37).likeness is likeness


LETTER, LETTERS = {"energy_class": "D"}, {"energy_class": "D", "ghg_class": "D"}
RARE_LETTERS = {"energy_class": "F", "ghg_class": "F"}
BEDROOMS, YEAR, PRICE = {"bedrooms": 4}, {"year_built": 1987}, {"price": 289_000}


def test_a_street_of_new_houses_is_not_one_home():
    """Ten of them share all of this, and their agency lists them one by one."""
    ten = {
        "land_area": 312,
        "living_area": 92.4,
        "bedrooms": 4,
        "energy_class": "A",
        "ghg_class": "A",
        "year_built": 2021,
    }
    assert compared(PRICE, {"price": 291_000}, **ten).likeness is UNSURE
    assert compared(**ten, **PRICE, one_site=True).likeness is UNLIKELY
    assert compared(**ten, **PRICE, newness="new").likeness is UNLIKELY
    assert compared(**ten, **PRICE).likeness is SAME  # two agencies, and to the euro


def test_old_terraced_houses_are_told_by_their_price():
    """Side by side since 1987. Only their owners differ, and what they ask."""
    row = {**SUBURB, "land_area": 96, "living_area": 84, "bedrooms": 3, **YEAR, **LETTERS}
    assert compared(PRICE, {"price": 262_000}, **row).likeness is UNSURE
    assert compared(PRICE, {"price": 287_000}, **row).likeness is SAME


def test_a_house_of_some_age_needs_no_proof_when_all_agrees():
    """Not a figure of these is rare, but who has them all?"""
    house = {"living_area": 104, "bedrooms": 4, **RARE_LETTERS}
    assert compared(**house, year_built=1987).likeness is SAME
    assert compared(**house, year_built=2019).likeness is UNSURE
    assert compared(**house, year_built=1987, kind="apartment", floor=3).likeness is UNSURE
    assert compared(**house, year_built=1987, **SUBURB).likeness is UNSURE  # more houses there


@pytest.mark.parametrize(("proof", "likeness"), [(PRICE, UNSURE), ({"text": COSTS}, SAME)])
def test_a_price_proves_less_than_the_costs_of_a_diagnosis(proof, likeness):
    """Two flats of a building are sometimes sold for as much."""
    areas = {"living_area": 104}, {"living_area": 101}
    assert compared(*areas, **proof, **LETTERS, **BEDROOMS).likeness is likeness


@pytest.mark.parametrize(
    ("more", "likeness"),
    [(YEAR | BEDROOMS, UNSURE), ({"text": "Un atelier, un patio et un sauna."}, SAME)],
)
def test_beside_a_price_the_rest_has_to_agree(more, likeness):
    assert compared(**PRICE, **more).likeness is likeness


@pytest.mark.parametrize(
    ("one", "other", "by_price", "by_costs"),
    [
        ({"land_area": 412}, {"land_area": 330}, SAME, SAME),  # a terrace, not counted in one
        ({"postcode": "44640"}, {"postcode": "44710"}, UNSURE, SAME),  # that of the next town
        ({"land_area": 412}, {"land_area": 212}, UNSURE, UNSURE),
    ],
)
def test_a_proof_is_worth_nothing_when_something_says_the_contrary(one, other, by_price, by_costs):
    """And a price is worth less than another one."""
    alike = {**SMALL_TOWN, "living_area": 104, **RARE_LETTERS, **BEDROOMS}
    del alike["postcode"]
    assert compared(one, other, **alike, **PRICE).likeness is by_price
    assert compared(one, other, **alike, text=COSTS).likeness is by_costs


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ({"land_area": 393}, {"land_area": 935}),
        ({"price": 289_000}, {"price": 390_000}),
        ({"energy_class": "B", "ghg_class": "A"}, {"energy_class": "F", "ghg_class": "D"}),
        ({"text": COSTS}, {"text": COSTS.replace("1 230", "1 240")}),
    ],
)
def test_two_homes_may_be_described_in_the_same_sentences(one, other):
    """An agent starts from the last text. It takes one figure to tell, and Claude to settle it."""
    both = {"description": ONE_TEXT, **YEAR, **BEDROOMS}
    assert compared(**both).likeness is SAME
    assert compared(one, other, **both).likeness is UNSURE


@pytest.mark.parametrize(
    ("one", "other", "likeness"),
    [
        ({"living_area": 87}, {"living_area": 90}, UNLIKELY),
        ({"living_area": 87}, {"living_area": 88}, SAME),  # one of them rounds it
        ({"living_area": 52.57}, {"living_area": 52}, SAME),
        ({"living_area": 40}, {"living_area": 41}, SAME),
        ({"living_area": 187}, {"living_area": 189}, SAME),
        ({"living_area": 87}, {}, SAME),  # silence proves nothing
        ({"land_area": 257, "price": 288_000}, {"land_area": 281, "price": 318_000}, UNLIKELY),
        ({"land_area": 257, "price": 288_000}, {"land_area": 281, "price": 288_000}, SAME),
        ({"land_area": 257, "price": 288_000}, {"land_area": 257, "price": 318_000}, SAME),
        ({"land_area": 257, "price": 288_000}, {"land_area": 258, "price": 289_000}, SAME),
        ({"land_area": 257, "price": 288_000}, {"price": 318_000}, SAME),
    ],
)
def test_the_same_sentences_with_other_figures_are_about_two_homes(one, other, likeness):
    """Two houses of a street, sold by one office on its site and on that of its network. Each
    one keeps its figures from site to site, but for a price that drops, or a plot counted
    another way.
    """
    both = {"description": ONE_TEXT, **YEAR, **BEDROOMS}
    found = compared(one, other, **both)
    assert found.likeness is likeness
    if likeness is UNLIKELY:  # Claude would read the same sentences twice
        assert found.reasons == ("les mêmes phrases, mais pas les mêmes chiffres",)


def test_round_figures_and_common_letters_are_no_proof():
    """500 m², 100 m², 1970, D: they are everywhere."""
    found = compared(living_area=100, land_area=500, year_built=1970, **LETTERS)
    assert found.likeness is UNSURE


@pytest.mark.parametrize(
    ("plot", "old", "new"),
    [
        (132, UNSURE, UNSURE),  # all those of a street are as small
        (212, SAME, UNSURE),
        (412, SAME, UNSURE),
        (500, UNSURE, UNSURE),  # a round one is everywhere
        (612, SAME, SAME),  # who would sell ten of them at once?
    ],
)
def test_the_larger_a_plot_the_more_it_proves(plot, old, new):
    one, other = {"living_area": 104}, {"living_area": 103}
    both = {"land_area": plot, **LETTERS}
    assert compared(one | {"year_built": 1987}, other, **both).likeness is old
    assert compared(one | {"year_built": 2019}, other, **both).likeness is new


@pytest.mark.parametrize(
    ("plot", "likeness"),
    [(612, SAME), (620, UNSURE), (1_253, SAME), (1_250, UNSURE), (312, SAME), (253, UNSURE)],
)
def test_the_rounder_or_the_smaller_a_plot_the_less_it_proves(plot, likeness):
    """For one of 621 m², ten are said to be of 620. And small ones are cut out in rows."""
    assert compared(OLD, land_area=plot, **LETTERS).likeness is likeness


@pytest.mark.parametrize(
    ("town", "area_alone", "area_and_letters"),
    [
        (VILLAGE, UNSURE, SAME),
        (SUBURB, UNSURE, UNSURE),
        (CITY, UNLIKELY, UNSURE),
        ({"city": None}, UNLIKELY, UNSURE),  # it could be anywhere
    ],
)
def test_the_larger_a_town_the_more_homes_are_alike(town, area_alone, area_and_letters):
    both = {"living_area": 112.37, **town}
    assert compared(OLD, **both).likeness is area_alone
    assert compared(OLD, **both, **LETTERS).likeness is area_and_letters


def test_a_former_town_is_as_large_as_the_one_it_joined():
    joined = {"living_area": 100, "city": "Saint-Géréon"}
    assert compared(**joined).likeness is UNLIKELY
    assert compared(**joined, **LETTERS).likeness is UNSURE


def test_a_hamlet_counts_as_a_village():
    """115 people live in Béhuard. Its agents sell the villages around it too."""
    assert compared(land_area=500, **LETTER, city="Béhuard").likeness is UNLIKELY


FEW = {"description": "Maison à voir."}


SEEN_TWICE = (
    "Maison de ville rénovée avec soin. Prix : 300 000 €. Elle offre un séjour traversant de"
    " 32 m², une cuisine ouverte, quatre chambres et une cour pavée sans vis-à-vis."
)


@pytest.mark.parametrize(
    ("other", "same"),
    [
        (SEEN_TWICE.replace("300 000", "280 000").upper(), True),
        (f"Baisse de prix ! {SEEN_TWICE} Voir le numéro. Signaler cette annonce.", True),
        (SEEN_TWICE.partition("€. ")[2], True),
        (SEEN_TWICE.replace("quatre", "deux"), False),  # copied from one home to the next
        ("Maison de ville rénovée avec soin. Prix : 300 000 €.", False),  # too few
        ("", False),
    ],
)
def test_a_listing_seen_twice_on_its_site_is_told_by_its_words(other, same):
    assert says_the_same(SEEN_TWICE, other) is same
    assert says_the_same(other, SEEN_TWICE) is same


def test_a_few_words_are_not_worth_a_question():
    old = {"year_built": 1987}
    assert compared(FEW, old, land_area=812) == Comparison(UNLIKELY)
    assert compared(FEW, old, land_area=812, price=289_000).likeness is SAME
    assert compared(old, **FEW, land_area=812) == Comparison(UNLIKELY)  # the same few words


# --- A single site ----------------------------------------------------------------------------


def test_an_agent_may_list_a_home_twice():
    twice = {"price": 289_000, "land_area": 812, "living_area": 112.37}
    assert compared({"year_built": 1987}, **twice, one_site=True).likeness is SAME


def test_two_offices_of_a_network_may_list_one_recent_house():
    """Each at its own price. Its plot tells it from its lookalikes, on a single site too."""
    house = {"living_area": 138, "energy_class": "B", "ghg_class": "A", "one_site": True}
    prices = {"price": 499_200}, {"price": 466_500}
    assert compared(*prices, **house, land_area=1_102).likeness is SAME
    assert compared(*prices, **house, land_area=412).likeness is UNLIKELY


@pytest.mark.parametrize("source", ["leboncoin", "bienici", PASTED])
def test_several_agencies_sell_the_same_home_on_a_big_site(source):
    """Nor does the user paste the listings of a single one."""
    one = a_listing("agence-a", **OLD, land_area=812, **LETTERS)
    other = a_listing("agence-b", land_area=812, **LETTERS, description=OTHER_TEXT)
    there = compare(replace(one, source=source), replace(other, source=source))
    assert there == compare(one, other)
    assert there.likeness is SAME


@pytest.mark.parametrize("both", [{"land_area": 812, **LETTERS}, {"living_area": 104, **PRICE}])
def test_two_listings_of_one_site_need_more_than_two_agencies_do(both):
    assert compared(OLD, **both).likeness is SAME
    assert compared(OLD, **both, one_site=True).likeness is UNSURE


@pytest.mark.parametrize(
    "copied",
    [
        {"description": ONE_TEXT},
        {"text": "Atelier, verrière, patio et sauna : demandez-nous les plans."},
        {"text": COSTS},
    ],
)
def test_an_office_copies_its_sentences_from_one_home_to_the_next(copied):
    both = {"price": 289_000, "land_area": 812, "one_site": True}
    without = compared({"year_built": 1987}, **both)
    assert compared({"year_built": 1987}, **both, **copied) == without


@pytest.mark.parametrize(
    "lookalikes",
    [
        {"year_built": 2019, "land_area": 412, "living_area": 64},
        {"kind": "apartment", "floor": 3, "living_area": 64.18, "energy_class": "D"},
        {"kind": "land", "land_area": 512, "price": 95_000},
    ],
)
def test_lookalikes_of_one_site_are_not_worth_a_question(lookalikes):
    assert compared(**lookalikes).likeness is UNSURE
    reasons = ("un même site, des biens qui peuvent être semblables",)
    assert compared(**lookalikes, one_site=True) == Comparison(UNLIKELY, reasons)


# --- What nobody writes wrong -----------------------------------------------------------------

ALIKE = {"price": 289_000, "land_area": 812, "living_area": 112.37, "text": COSTS}
"""When both say it: the same home, whatever its age."""

FOR_LIFE = "l'un en viager ou en nue-propriété, l'autre non"


@pytest.mark.parametrize(
    ("one", "other", "reason"),
    [
        ({"transaction": "sale"}, {"transaction": "rent"}, "l'un à vendre, l'autre à louer"),
        ({"kind": "house"}, {"kind": "land"}, "deux types de bien"),
        ({"kind": "apartment"}, {"kind": "other"}, "deux types de bien"),
        (VILLAGE, SUBURB, "deux communes différentes"),
        ({"city": "Clisson", "postcode": "44190"}, {"insee": "44063"}, "deux communes différentes"),
        ({"insee": "75111"}, {"insee": "75112"}, "deux communes différentes"),
        ({"sale_forms": {"life_annuity"}}, {"sale_forms": set()}, FOR_LIFE),
        ({"sale_forms": {"bare_ownership"}}, {}, FOR_LIFE),
        ({"sale_forms": {"life_annuity"}}, {"sale_unsure": {"auction"}}, FOR_LIFE),
        ({"text": f"Vente en viager occupé. {COSTS}"}, {}, FOR_LIFE),
        ({"text": f"Vente en nue-propriété. {COSTS}"}, {}, FOR_LIFE),
        # A field that says « loué » leaves the others out.
        ({"sale_forms": {"tenanted"}, "text": f"Vente en viager. {COSTS}"}, {}, FOR_LIFE),
    ],
)
def test_one_thing_is_enough_to_set_them_apart(one, other, reason):
    assert compared(**ALIKE).likeness is SAME
    assert compared(one, other, **ALIKE) == Comparison(DIFFERENT, (reason,))


@pytest.mark.parametrize(
    "one",
    [
        {"newness": "new"},
        {"text": f"Maison neuve à livrer. {COSTS}"},
        {"sale_forms": {"managed_residence"}},
        {"sale_forms": {"tenanted"}, "text": f"Dans une résidence étudiante. {COSTS}"},
    ],
)
def test_nothing_tells_a_home_of_a_programme_from_the_next_one(one):
    """Not a word against whoever knows that these two are one home."""
    reasons = ("un programme ou une résidence aux logements semblables",)
    assert compared(one, **ALIKE) == Comparison(UNLIKELY, reasons)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ({"kind": None}, {}),
        ({"transaction": "sale"}, {}),
        ({"floor": 0}, {"floor": 1}),  # a house has several
        ({"city": "Ancenis-Saint-Géréon"}, {"city": "Saint-Géréon"}),  # a part of it, since 2019
        ({"city": "Paris"}, {"city": "Paris", "insee": "75111"}),
        ({"city": None}, {}),
        ({"city": "Inconnue-sur-Loire"}, {}),
        # To be found, an agent lists it in the next town. The text says where it is.
        (SUBURB, {**CITY, "text": f"Votre maison à Rezé. {COSTS}"}),
        ({"sale_forms": {"tenanted"}}, {}),
        ({"sale_forms": {"life_annuity"}}, {"sale_forms": {"bare_ownership"}}),
        ({"sale_forms": {"life_annuity"}}, {"sale_unsure": {"life_annuity"}}),
        ({"sale_forms": set(), "text": f"Pas un viager. {COSTS}"}, {}),
        ({"sale_forms": {"life_annuity"}}, FEW),
        ({"newness": "existing", "text": f"Comme une maison neuve. {COSTS}"}, {}),
        ({"text": f"Près d'une résidence étudiante. {COSTS}"}, {}),
        ({"text": f"Dans une impasse, près d'une résidence étudiante. {COSTS}"}, {}),
        ({"text": f"Boutique louée, avec un bail commercial. {COSTS}"}, {}),
    ],
)
def test_this_does_not_set_them_apart(one, other):
    assert compared(one, other, **ALIKE).likeness is SAME


@pytest.mark.parametrize(
    ("one", "other"),
    [("house", "apartment"), (None, None), ("other", "other")],  # a loft is a house for some
)
def test_it_takes_more_when_they_do_not_say_what_it_is(one, other):
    kinds = {"kind": one}, {"kind": other}
    alike = {"land_area": 412, "living_area": 112.37, **YEAR}
    assert compared(**alike).likeness is SAME
    assert compared(*kinds, **alike).likeness is UNSURE
    assert compared(*kinds, **alike, **PRICE).likeness is SAME


# --- Flats and plots --------------------------------------------------------------------------

FLAT = {"kind": "apartment", "price": 189_000, "living_area": 64.18, "text": COSTS}


@pytest.mark.parametrize(
    ("one", "other", "likeness"),
    [
        ({"floor": 3}, {"floor": 3}, SAME),
        ({"floor": 0}, {"floor": 0}, SAME),  # the ground floor
        ({"floor": 3}, {}, SAME),
        ({"floor": 3}, {"floor": 4}, DIFFERENT),
        ({"floor": 0}, {"floor": 1}, DIFFERENT),
    ],
)
def test_two_floors_are_two_flats(one, other, likeness):
    assert compared(one, other, **FLAT).likeness is likeness


def test_the_flats_of_a_floor_share_their_area_and_their_letters():
    floor = {"kind": "apartment", "living_area": 64.18, "floor": 3, **RARE_LETTERS}
    assert compared({"price": 189_000}, {"price": 185_000}, **floor).likeness is UNSURE
    assert compared(**floor, price=189_000).likeness is SAME


@pytest.mark.parametrize(
    "plot",
    [
        {"land_area": 1_612},
        {"text": "Résidence dans un parc de 1 612 m²."},
        {"land_area": 1_612, "text": "Résidence dans un parc de 1 612 m²."},
    ],
)
def test_all_the_flats_of_a_building_have_its_plot(plot):
    """Some sites give it for each of them. A terrace is another matter."""
    flat = {"living_area": 64.18, "floor": 3, "energy_class": "D"}
    for kinds in (({}, {}), ({}, {"kind": None})):
        without = compared(*kinds, **{"kind": "apartment", **flat})
        assert compared(*kinds, **{"kind": "apartment", **flat, **plot}) == without
    terrace = compared(kind="apartment", **flat, text="Terrasse de 37 m².")
    assert "mêmes mesures dans les deux annonces (37 m²)" in terrace.reasons


def test_a_flat_has_more_lookalikes_than_a_house():
    assert compared(kind="house", price=189_000).likeness is UNSURE
    assert compared(kind="apartment", price=189_000).likeness is UNLIKELY
    assert compared({"kind": "house"}, {"kind": "apartment"}, price=189_000).likeness is UNLIKELY


def test_a_building_is_weighed_as_a_house():
    both = {"land_area": 412, "living_area": 104, **LETTERS}
    assert compared(OLD, kind="building", **both).likeness is SAME
    assert compared(OLD, kind="apartment", **both).likeness is UNSURE


@pytest.mark.parametrize(
    ("facts", "likeness"),
    [
        ({"text": "Résidence de tourisme avec piscine."}, UNLIKELY),
        ({"text": "Résidence de tourisme avec piscine.", "sale_forms": set()}, SAME),
    ],
)
def test_the_flats_of_a_managed_residence_are_all_alike(facts, likeness):
    text = f"{facts['text']} {COSTS}"
    assert compared(**FLAT | facts | {"text": text}, floor=3).likeness is likeness


@pytest.mark.parametrize(
    "words",
    [
        "Au sein de cette résidence services 3 étoiles, une maison en duplex.",
        "Maison mitoyenne dans une résidence de tourisme.",
        "Maison au cœur d'une belle résidence avec services.",
        "Près d'une résidence étudiante, et dans une petite résidence seniors.",
    ],
)
def test_so_are_its_houses(words):
    """One office may sell nine of them, at one price and in the same words, but for the rent."""
    assert compared(**ALIKE | {"text": f"{words} {COSTS}"}).likeness is UNLIKELY


PLOT = {"kind": "land", "price": 95_000}


@pytest.mark.parametrize(
    ("areas", "likeness"),
    [
        ((512, 512), UNSURE),  # a field is cut into ten of them
        ((1_812, 1_812), UNSURE),
        ((512, 495), UNSURE),
        ((512, 455), DIFFERENT),
    ],
)
def test_plots_of_one_field_are_never_said_to_be_the_same(areas, likeness):
    one, other = ({"land_area": area} for area in areas)
    assert compared(one, other, **PLOT).likeness is likeness
    # Nor when one office wrote of them all, for every site.
    assert compared(one, other, **PLOT, description=ONE_TEXT).likeness is likeness


def test_a_plot_is_one_even_when_a_single_listing_says_so():
    both = PLOT | {"land_area": 1_812, "price": 95_000}
    assert compared(**both | {"kind": None}).likeness is SAME  # what else but a house?
    assert compared({"kind": "land"}, **both | {"kind": None}).likeness is UNSURE


# --- What brings two listings together --------------------------------------------------------


@pytest.mark.parametrize(
    ("both", "reason"),
    [
        ({"living_area": 104}, "même surface de 104 m²"),
        ({"living_area": 112.37}, "même surface de 112,37 m²"),
        ({"land_area": 1_812}, "même terrain de 1 812 m²"),
        ({"energy_class": "D"}, "même étiquette énergie (D)"),
        (
            {"energy_class": "D", "ghg_class": "B"},
            "mêmes étiquettes énergie et climat (D et B)",
        ),
        ({"year_built": 1987}, "même année de construction (1987)"),
        ({"year_built": 1970}, "même année de construction (1970)"),
        ({"kind": "apartment", "floor": 3}, "même étage"),
        ({"text": COSTS}, "mêmes dépenses d'énergie estimées (1 230 à 1 730 € par an)"),
        (
            {"text": "Un séjour de 34,20 m² et un bureau de 9,60 m²."},
            "mêmes mesures dans les deux annonces (34,2 m² et 9,6 m²)",
        ),
        (
            {"text": "Un séjour de 34,20 m², un garage de 18,40 m² et un bureau de 9,60 m²."},
            "mêmes mesures dans les deux annonces (34,2 m² et 18,4 m²)",
        ),
        ({"text": "Un spa et un atelier."}, "mêmes détails (un atelier, un spa)"),
        (
            {"text": "Une verrière, un spa, un patio et un atelier."},
            "mêmes détails (un atelier, un patio, un spa)",
        ),
        ({"description": ONE_TEXT}, COPIED),
    ],
)
def test_what_both_say_is_a_clue(both, reason):
    assert set(compared(price=289_000, **both).reasons) == {"même prix (289 000 €)", reason}


NOTICE = (
    "Les informations sur les risques auxquels ce bien est exposé sont disponibles sur le site "
    "Géorisques. Honoraires à la charge du vendeur, montant des dépenses annuelles d'énergie "
    "indexé sur l'année de référence, abonnements compris."
)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        (ONE_TEXT, ONE_TEXT),
        (ONE_TEXT, f"{OTHER_TEXT} {ONE_TEXT}"),
        (ONE_TEXT, ONE_TEXT[:200]),  # a site may cut it
        (ONE_TEXT, ONE_TEXT.upper().replace(",", " -")),
        (ONE_TEXT, ONE_TEXT.replace("La toiture et la décoration sont au goût du jour.", "")),
    ],
)
def test_the_sentences_of_one_home_are_copied_from_site_to_site(one, other):
    assert compared({"description": one}, {"description": other}).reasons == (COPIED,)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        (f"{ONE_TEXT} {NOTICE}", f"{OTHER_TEXT} {NOTICE}"),  # what the law asks for
        (ONE_TEXT[:120], ONE_TEXT[:120]),  # too short to tell
        ("", ""),
        (" ".join(ONE_TEXT.split()), " ".join(reversed(ONE_TEXT.split()))),
    ],
)
def test_sentences_that_everybody_writes_are_no_clue(one, other):
    found = compared({"description": one}, {"description": other}, price=289_000)
    assert found.likeness is not SAME
    assert COPIED not in found.reasons


@pytest.mark.parametrize(("shared", "copied"), [(57, False), (64, True)])
def test_sentences_are_copied_when_most_of_them_are(shared, copied):
    """Out of a hundred words. What a network adds to all its listings may make up half of them."""
    texts = [
        " ".join([f"mot{n}" for n in range(shared)] + [f"{own}{n}" for n in range(100 - shared)])
        for own in ("un", "autre")
    ]
    found = compared({"description": texts[0]}, {"description": texts[1]}, price=289_000)
    assert (COPIED in found.reasons) is copied


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ({"year_built": 1978}, {"year_built": 1987}),  # agencies guess
        ({"bedrooms": 4}, {"bedrooms": 4}),  # homes of one size have as many
        ({"rooms": 5}, {"rooms": 7}),  # each has its own way to count them
        ({"energy_class": "D"}, {"ghg_class": "D"}),
        ({"text": "Un séjour de 30 m²."}, {"text": "Une terrasse de 30 m²."}),
        ({"text": "Une salle de sport."}, {"text": "Une salle à manger."}),
        ({"bedrooms": 0}, {"bedrooms": 0}),
    ],
)
def test_this_is_no_clue(one, other):
    assert compared(one, other, price=289_000).reasons == ("même prix (289 000 €)",)


@pytest.mark.parametrize(
    ("both", "likeness"),
    [
        ({"land_area": 812}, UNSURE),
        ({"land_area": 500}, UNLIKELY),
        ({"living_area": 104}, UNSURE),
        ({"living_area": 120}, UNLIKELY),
        ({"price": 289_000}, UNSURE),
        ({"price": 300_000}, UNLIKELY),
        ({"land_area": 500, "year_built": 1987}, UNSURE),
        ({"land_area": 500, "year_built": 1980}, UNLIKELY),
        ({"land_area": 500, "year_built": 1948}, UNLIKELY),
        ({"land_area": 500, "energy_class": "F", "ghg_class": "C"}, UNSURE),
        ({"land_area": 500, "energy_class": "D", "ghg_class": "C"}, UNLIKELY),
        ({"land_area": 500, "energy_class": "D", "ghg_class": "F"}, UNSURE),
    ],
)
def test_what_is_rare_proves_more(both, likeness):
    assert compared(**both, **SMALL_TOWN).likeness is likeness


def test_an_area_to_the_tenth_is_a_proof_and_half_a_metre_is_not():
    assert compared(OLD, living_area=112.4, **LETTERS).likeness is SAME
    assert compared(OLD, living_area=112.5, **LETTERS).likeness is UNSURE


@pytest.mark.parametrize(
    "words",
    [
        {"title": "Maison 112,37 m²"},
        {"text": "Surface de 112,37 m² habitables."},
        {"text": "Surface : 112.37m2."},
        {"text": "Une maison de 112,37 mètres carrés."},
    ],
)
def test_the_text_may_be_more_precise_than_the_field(words):
    found = compared({"living_area": 112.37}, {"living_area": 112, **words})
    assert found.reasons == ("même surface de 112,37 m²",)


def test_a_figure_near_one_of_the_two_areas_is_not_the_area_of_both():
    """90 m², with a terrace of 104. It was « même surface » once, for two homes."""
    found = compared(
        {"living_area": 104},
        {"living_area": 90, "text": "Une terrasse de 104 m²."},
        land_area=500,
        **SMALL_TOWN,
    )
    assert found == Comparison(UNLIKELY, ("surfaces différentes (90 et 104 m²)",))


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ({"land_area": 1_812}, {"land_area": 1_450, "text": "Un jardin de 1 812 m²."}),
        ({"land_area": 1_812}, {"text": "Terrain : 1812 m2."}),
        ({"text": "Parcelle de 1.812 m²."}, {"text": "Sur 1 812 m² de terrain."}),
    ],
)
def test_the_plot_of_one_may_be_the_garden_of_the_other(one, other):
    found = compared(one, other, price=289_000)
    reasons = ("mêmes mesures dans les deux annonces (1 812 m²)", "même prix (289 000 €)")
    assert set(found.reasons) == set(reasons)
    assert found.likeness is SAME


@pytest.mark.parametrize(
    "both",
    [
        {"land_area": 812, "text": "Un terrain de 812 m²."},
        {"living_area": 112.37, "text": "Une maison de 112,37 m², soit 112 m² environ."},
    ],
)
def test_a_figure_counts_once(both):
    found = compared(OLD, **both)
    assert len(found.reasons) == 1
    assert found.likeness is UNSURE


@pytest.mark.parametrize(
    "costs",
    [
        "Dépenses d'énergie : de 1230 à 1730 € par an.",
        "Montant estimé des dépenses annuelles : 1 230€ - 1 730€",
        "Coût annuel d'énergie entre 1.230 et 1.730 euros",
        "ÉNERGIE ENTRE 1\u202f230,00\u00a0€ ET 1\u202f730,00\u00a0€",
    ],
)
def test_the_costs_of_a_diagnosis_are_read_however_they_are_written(costs):
    found = compared({"text": costs}, {"text": COSTS}, price=289_000)
    assert found.reasons == (
        "même prix (289 000 €)",
        "mêmes dépenses d'énergie estimées (1 230 à 1 730 € par an)",
    )
    assert found.likeness is SAME


@pytest.mark.parametrize(
    "text",
    [
        "Loyer possible : entre 1 230 € et 1 730 € par mois.",
        "Énergie : de 80 € à 120 € par mois.",
        "Charges annuelles : de 230 € à 1 730 €.",
        "Dépenses annuelles : de 1 730 € à 1 730 €.",
    ],
)
def test_a_range_of_euros_may_be_about_something_else(text):
    assert compared(text=text, price=289_000).reasons == ("même prix (289 000 €)",)


@pytest.mark.parametrize(
    ("text", "town", "larger"),
    [
        ("Atelier, cellier, grenier, parquet, moulures et verrière.", SMALL_TOWN, SUBURB),
        ("Séjour de 34,20 m², chambres de 12,85, 11,15 m² et 9,45 m².", SUBURB, CITY),
    ],
)
def test_things_of_a_kind_go_together(text, town, larger):
    """Old houses have a loft and mouldings, and the same plan gives the same rooms."""
    assert compared(text=text, **town).likeness is UNSURE
    assert compared(text=text, **larger).likeness is UNLIKELY


def test_one_detail_in_common_is_next_to_nothing():
    """One home in nine has a workshop. Few have a patio as well."""
    assert compared(land_area=500, text="Un atelier.").likeness is UNLIKELY
    assert compared(land_area=500, text="Un atelier et un patio.").likeness is UNSURE


def test_a_common_measure_is_a_clue_and_no_proof():
    both = {"land_area": 120, **LETTERS}
    assert compared(OLD, **both, text="Séjour de 34,20 m², bureau de 9,45 m².").likeness is SAME
    assert compared(OLD, **both, text="Séjour de 35 m².").likeness is UNSURE


@pytest.mark.parametrize(
    ("sizes", "likeness"), [("14 m², 12 m²", UNSURE), ("14,2 m², 12,4 m²", SAME)]
)
def test_two_bedrooms_of_a_common_size_prove_nothing(sizes, likeness):
    """Every other house has one of 12 m². Measured to the tenth, they tell the home."""
    one = {"text": f"Séjour de 31 m², chambres de {sizes} et 9 m²."}
    other = {"text": f"Séjour de 27 m², chambres de {sizes} et 13 m²."}
    assert compared(OLD | one, other, living_area=97, **LETTERS).likeness is likeness


def test_a_text_that_lists_every_figure_looks_like_no_home():
    one = {"text": "Séjour de 37 m², garage de 31 m², cuisine de 23 m²."}
    every_figure = [f"{area} m²" for area in range(3, 60)]
    assert compared(one, {"text": ", ".join(every_figure[20:])}).likeness is UNSURE
    assert compared(one, {"text": ", ".join(every_figure)}) == Comparison(UNLIKELY)


# --- What keeps them apart --------------------------------------------------------------------

AGES = "années de construction différentes (1962 et 1987)"


@pytest.mark.parametrize(
    ("one", "other", "reason"),
    [
        ({"price": 289_000}, {"price": 230_000}, "prix différents (230 000 € et 289 000 €)"),
        ({"living_area": 104}, {"living_area": 88}, "surfaces différentes (88 et 104 m²)"),
        ({"energy_class": "D"}, {"energy_class": "F"}, "étiquettes énergie différentes"),
        (
            {"energy_class": "D", "ghg_class": "B"},
            {"energy_class": "D", "ghg_class": "C"},
            "étiquettes énergie différentes",
        ),
        ({"bedrooms": 3}, {"bedrooms": 5}, "nombres de chambres différents"),
        ({"year_built": 1962}, {"year_built": 1987}, AGES),
        ({"land_area": 612}, {}, "terrains différents (612 et 812 m²)"),
        ({"postcode": "44400"}, {"postcode": "44402"}, "codes postaux différents"),
        (
            {"text": COSTS},
            {"text": COSTS.replace("1 230", "1 240")},
            "dépenses d'énergie estimées différentes",
        ),
    ],
)
def test_a_difference_weighs(one, other, reason):
    """The same plot of 812 m² is a doubt in a large town. Not with one of these."""
    both = {"insee": "44143", "land_area": 812}
    assert compared(**both).likeness is UNSURE
    assert compared(one, other, **both) == Comparison(UNLIKELY, (reason,))


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ({"energy_class": "D", "ghg_class": "B"}, {"energy_class": "F", "ghg_class": "E"}),
        ({"land_area": 320}, {"land_area": 1_850}),  # the garden, or every plot of the deed
        ({"living_area": 104}, {"living_area": 170}),
        ({"bedrooms": 3}, {"bedrooms": 6}),
        ({"year_built": 1900}, {"year_built": 1987}),
    ],
)
def test_no_difference_of_this_kind_settles_it_alone(one, other):
    """A new diagnosis, an attic made into rooms: at worst, Claude reads the two texts."""
    assert compared(one, other, price=289_000, text=COSTS).likeness in (SAME, UNSURE)
    assert compared(one, other, price=289_000, living_area=104).likeness is not DIFFERENT


def test_two_letters_that_differ_weigh_more_than_one():
    one, both = {"energy_class": "D", "ghg_class": "B"}, {"land_area": 120, **YEAR}
    assert compared(one, one | {"energy_class": "E"}, **both).likeness is UNSURE
    assert compared(one, {"energy_class": "E", "ghg_class": "C"}, **both).likeness is UNLIKELY


def test_small_differences_add_up():
    bedrooms, years = ({"bedrooms": 3}, {"bedrooms": 4}), ({"year_built": 1962}, YEAR)
    assert compared(*bedrooms, **PRICE, **LETTER).likeness is UNSURE
    assert compared(*years, **PRICE, **LETTER).likeness is UNSURE
    one, other = (bedroom | year for bedroom, year in zip(bedrooms, years, strict=True))
    assert compared(one, other, **PRICE, **LETTER).likeness is UNLIKELY


def test_a_bedroom_more_may_be_an_office_and_two_may_not():
    assert compared({"bedrooms": 3}, {"bedrooms": 4}, **PRICE).likeness is UNSURE
    assert compared({"bedrooms": 3}, {"bedrooms": 5}, **PRICE).likeness is UNLIKELY


def test_costs_that_differ_count_on_a_single_site_too():
    both = {"land_area": 812, **LETTERS, "one_site": True}
    one, other = {**OLD, "text": COSTS}, {"text": COSTS}
    assert compared(one, other, **both).likeness is UNSURE
    other |= {"text": COSTS.replace("1 230", "1 240")}
    assert compared(one, other, **both).likeness is UNLIKELY


@pytest.mark.parametrize(
    ("name", "other", "beside", "likeness"),
    [
        ("price", 287_000, LETTERS, UNSURE),  # against 289 000 €
        ("price", 284_000, LETTERS, UNLIKELY),
        ("price", 284_000, YEAR, UNSURE),
        ("price", 276_000, YEAR, UNLIKELY),
        ("price", 276_000, YEAR | BEDROOMS, UNSURE),
        ("price", 270_000, YEAR | BEDROOMS, UNLIKELY),
        ("price", 270_000, YEAR | LETTERS, UNSURE),
        ("price", 250_000, YEAR | LETTERS, UNLIKELY),
        ("price", 250_000, {"land_area": 812}, UNSURE),
        ("price", 240_000, {"land_area": 812}, UNLIKELY),
        ("living_area", 103, BEDROOMS, UNSURE),  # against 104 m²
        ("living_area", 101, BEDROOMS, UNLIKELY),
        ("living_area", 101, BEDROOMS | LETTERS | {"land_area": 120}, UNSURE),
        ("living_area", 97, BEDROOMS | LETTERS, UNLIKELY),
        ("living_area", 97, YEAR, UNSURE),
        ("living_area", 93, YEAR, UNLIKELY),
        ("living_area", 93, PRICE, UNSURE),
        ("living_area", 88, PRICE, UNLIKELY),
        ("living_area", 88, PRICE | LETTERS, UNSURE),
        ("living_area", 80, PRICE | LETTERS, UNLIKELY),
        ("land_area", 795, YEAR, UNSURE),  # against 812 m²
        ("land_area", 740, YEAR, UNLIKELY),
        ("land_area", 740, YEAR | BEDROOMS, UNSURE),
        ("land_area", 600, YEAR | BEDROOMS, UNLIKELY),
        ("land_area", 600, PRICE | LETTER, UNSURE),
        ("land_area", 500, PRICE | LETTER, UNLIKELY),
    ],
)
def test_the_closer_the_figures_the_better_the_odds(name, other, beside, likeness):
    figure = {"price": 289_000, "living_area": 104, "land_area": 812}[name]
    assert compared({name: figure}, {name: other}, **beside).likeness is likeness


def test_fees_and_a_drop_do_not_set_them_apart():
    """Nearly 15 % between two agencies, and one home."""
    found = compared({"price": 247_000}, {"price": 289_000}, **YEAR, land_area=812, text=COSTS)
    assert found.likeness is SAME


@pytest.mark.parametrize(
    ("one", "other", "reason"),
    [
        (
            {"price": 239_000, "before": (299_000, 289_000)},
            {"price": 289_000},
            "même prix auparavant (289 000 €)",
        ),
        (
            {"price": 239_000, "before": (289_000,)},
            {"price": 189_000, "before": (292_000,)},
            "prix proches auparavant (289 000 € et 292 000 €)",
        ),
        (
            {"price": 239_000, "before": (289_000,)},
            {"price": 239_000, "before": (289_000,)},
            "même prix (239 000 €)",
        ),
    ],
)
def test_one_agency_may_lower_its_price_before_the_other(one, other, reason):
    """Two agencies that asked for the same one day are about to ask for the same again."""
    found = compared(one, other, land_area=1_812)
    assert found == Comparison(SAME, ("même terrain de 1 812 m²", reason))


# --- Whatever a site may write ----------------------------------------------------------------


@pytest.mark.parametrize("name", ["living_area", "land_area"])
@pytest.mark.parametrize("area", [0, -104.5, 0.25, 1e12])
def test_an_area_beyond_all_sense_is_not_known(name, area):
    assert compared(**{name: area}, price=289_000).reasons == ("même prix (289 000 €)",)


@pytest.mark.parametrize("year", [0, 87, 2_987])
def test_a_year_beyond_all_sense_is_not_known(year):
    assert compared(year_built=year, price=289_000).reasons == ("même prix (289 000 €)",)
    assert compared({"year_built": 1987}, {"year_built": year}, **ALIKE).likeness is SAME


ODD_FACTS: dict[str, tuple[Any, ...]] = {
    "transaction": ("sale", "sale", "rent"),
    "kind": ("house", "house", "apartment", "apartment", "land", "building", "other"),
    "newness": ("existing", "new"),
    "sale_forms": (set(), set(), {"life_annuity"}, {"managed_residence"}),
    "sale_unsure": (set(), {"bare_ownership"}),
    "city": ("Rezé", "REZE", "", " ", "\x00", "Nulle-Part", "é" * 99, "\ud800"),
    "postcode": ("44400", "44 400", "", "ABCDE"),
    "insee": ("44143", "44109", "", "99999"),
    "price": (1, 289_000, 289_000, 295_000, 10**30),
    "living_area": (-5, 0, 0.004, 1, 104, 104, 112.37, 1e300),
    "land_area": (-5, 0, 0.004, 1, 500, 812, 812, 1e300),
    "rooms": (-3, 0, 6, 10**20),
    "bedrooms": (-3, 0, 3, 4, 10**20),
    "floor": (-9, 0, 3, 10**9),
    "energy_class": ("A", "D", "D", "G"),
    "ghg_class": ("A", "D", "D", "G"),
    "year_built": (-1, 0, 1948, 1987, 2019, 10**9),
}
ODD_TEXTS = (
    "",
    "\x00\ud800\ufdfa",
    "€ m² € m2 mètres carrés euros",
    "0 m² 0,00 m² 0 € 0,00 € 999999 m² 999 999 999 m² 999.999.999 € 1,1,1 m²",
    "énergie entre 0 € et 0 €, entre 100 € et 100 €",
    "\uff11\uff11\uff12,\uff13\uff17 m² et \u0661\u0662\u0663 €",  # the digits of other scripts
    "Viager, maison neuve, résidence de tourisme",
    "Appelez Camille au 06 12 34 56 78 ou camille@agence.example",
    f"Séjour de 34,20 m², atelier, spa. {COSTS}",
    ONE_TEXT,
    OTHER_TEXT,
)


def test_no_listing_makes_it_fail_nor_shows_in_the_reasons():
    chance = Random(6)

    def anything() -> dict[str, Any]:
        kept = [name for name in ODD_FACTS if chance.random() < 0.6]
        facts = {name: chance.choice(ODD_FACTS[name]) for name in kept}
        if "price" in facts and chance.random() < 0.3:
            facts["before"] = (chance.choice(ODD_FACTS["price"]),)
        texts = [chance.choice(ODD_TEXTS) for _ in range(3)]
        return facts | dict(zip(("title", "text", "description"), texts, strict=True))

    seen = set()
    for _ in range(3_000):
        found = compared(anything(), anything(), one_site=chance.random() < 0.3)
        seen.add(found.likeness)
        shown = " ".join(found.reasons)
        assert not any(word in shown for word in ("Camille", "06", "@", "Rezé", "calme"))
    assert seen == set(Likeness)


@pytest.mark.parametrize(
    "pattern",
    [
        "9",
        "9 ",
        "999 ",
        "1 234 567 ",
        "1.234.",
        "1" + " " * 50,
        "1 m",
        "1 m² ",
        "1 metres carr",
        "1 € ",
        "1 à ",
        "1 € et 2 € ",
        "énergie 1 230 € et 1 730 € ",
        "annuel 1 230 € et 9 730 € ",
        "nue ",
        "ventes notariales ",
        "usufrui" + "x" * 50,
        "résidence ",
        "maison neuve ",
        "\u0301",
        "\ufdfa",
        " ",
        "\n",
    ],
)
def test_no_text_can_hold_scout_up(pattern):
    """Two million characters each. A hundredth of a second here."""
    endless = pattern * (2_000_000 // len(pattern))
    one, other = {"title": endless, "text": endless}, {"title": endless, "text": f"Fin. {endless}"}
    start = process_time()
    compared(one, other, price=289_000, living_area=104, land_area=812)
    in_time(process_time() - start, 1)


def test_a_thousand_pairs_take_less_than_a_second():
    """An invented town: 46 homes for sale, each with a page of text."""
    chance = Random(6)
    words = f"{ONE_TEXT} {OTHER_TEXT} {COSTS} 34,20 m² atelier grenier".split()
    town = [
        a_listing(
            f"agence-{number % 7}",
            description=" ".join(chance.choices(words, k=250)),
            price=chance.randrange(150, 450) * 1_000,
            living_area=chance.randrange(60, 200),
            land_area=chance.randrange(100, 2_000),
            energy_class=chance.choice("ABCDEFG"),
            bedrooms=chance.randrange(2, 6),
            **SUBURB,
        )
        for number in range(46)
    ]
    pairs = list(combinations(town, 2))
    assert len(pairs) > 1_000
    start = process_time()
    for one, other in pairs:
        compare(one, other)
    in_time(process_time() - start, 1)


# One that is gone, and the one that its agency published next


def in_turn(*, came=NOW + timedelta(days=23), **changes):
    """Two listings of one agency: the first is gone when the second one comes, for less.

    Too little to be sure in a town of that size: neither the text nor the energy is the same.
    """
    known = SUBURB | {"living_area": 126, "rooms": 5, "bedrooms": 4, "land_area": 412}
    first = a_listing("safti", before=(330_000,), price=320_000, **known)
    first = replace(first, withdrawn_at=NOW + timedelta(days=20))
    now = known | {"price": 299_000} | changes
    second = a_listing("safti", description=OTHER_TEXT, before=(now["price"],), **now)
    moments = {"first_seen_at": came, "last_seen_at": came}
    return first, replace(second, id=2, property_id=2, external_id="A2", **moments)


def test_what_an_agency_puts_back_for_less_is_for_the_user_to_tell():
    first, second = in_turn()
    for pair in ((first, second), (second, first)):
        assert compare(*pair).likeness is UNSURE


@pytest.mark.parametrize(
    "changes",
    [
        {"came": NOW + timedelta(days=2)},  # side by side for weeks
        {"living_area": 98},
        {"land_area": 900},
        CITY,
    ],
    ids=["side by side", "area", "plot", "town"],
)
def test_two_homes_of_an_agency_are_no_doubt(changes):
    assert compare(*in_turn(**changes)).likeness in (UNLIKELY, DIFFERENT)
