from enum import StrEnum

import pytest

from scout.core import listing
from scout.core.listing import (
    FACT_NAMES,
    LABELS,
    Channel,
    Fact,
    Facts,
    Heating,
    Kind,
    ListingDraft,
    Origin,
    SaleForm,
    merge,
    strongest,
)


def test_every_choice_has_a_french_name():
    choices = {
        member
        for kind in vars(listing).values()
        if isinstance(kind, type) and issubclass(kind, StrEnum) and kind not in (Origin, Channel)
        for member in kind
    }
    assert choices, "no choice found: this test would prove nothing"
    assert choices == set(LABELS)


def test_a_fact_takes_the_type_of_its_field():
    assert Fact("heating", ["gas", "wood"], Origin.FIELD).value == {Heating.GAS, Heating.WOOD}
    assert Fact("kind", "house", Origin.FIELD).value is Kind.HOUSE
    assert Fact("sale_forms", [], Origin.FIELD).value == frozenset()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("price", "350 000 €"),
        ("price", True),
        ("price", 0),
        ("rooms", 4.5),
        ("garden", "oui"),
        ("kind", "castle"),
        ("colour", "red"),
        ("garden", None),
    ],
)
def test_a_fact_of_the_wrong_kind_is_refused(name, value):
    with pytest.raises(ValueError):
        Fact(name, value, Origin.FIELD)


@pytest.mark.parametrize("origin", [Origin.TEXT, Origin.WORDS])
@pytest.mark.parametrize("quote", [None, "", "  "])
def test_a_fact_read_in_a_text_needs_its_quote(origin, quote):
    with pytest.raises(ValueError):
        Fact("garden", True, origin, quote)


def test_the_most_trusted_origin_wins_whatever_the_order():
    facts = [
        Fact("bedrooms", 2, Origin.ADDRESS),
        Fact("bedrooms", 4, Origin.FIELD),
        Fact("bedrooms", 3, Origin.TEXT, "trois chambres"),
        Fact("garden", True, Origin.TEXT, "beau jardin"),
        Fact("garden", False, Origin.WORDS, "sans jardin"),
    ]
    assert merge(facts) == merge(reversed(facts)) == Facts(bedrooms=4, garden=True)


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ({"rooms": 4, "bedrooms": 3}, {"rooms": 4, "bedrooms": 3}),
        ({"rooms": 3, "bedrooms": 3}, {"bedrooms": 3}),  # nothing but the bedrooms was counted
        ({"rooms": 6, "bedrooms": 7}, {"bedrooms": 7}),
        ({"rooms": 0, "bedrooms": 1}, {"bedrooms": 1}),
        ({"rooms": 1, "bedrooms": 0}, {"rooms": 1, "bedrooms": 0}),
        ({"bedrooms": 3}, {"bedrooms": 3}),
    ],
)
def test_a_home_has_more_rooms_than_bedrooms(given, kept):
    assert merge(Fact(name, value, Origin.FIELD) for name, value in given.items()) == Facts(**kept)


@pytest.mark.parametrize(
    ("area", "kept"),
    [
        (18, {"rooms": 1}),  # a studio, where one room is both
        (30, {"rooms": 1}),
        (30.5, {}),  # either of them
        (40, {}),
        (40.5, {"bedrooms": 1}),  # a room and its bedroom
        (80, {"bedrooms": 1}),
        (80.5, {}),  # neither of them, or a wrong area
        (None, {}),
    ],
)
def test_one_room_and_one_bedroom_are_a_studio_or_two_rooms(area, kept):
    given = {"rooms": 1, "bedrooms": 1} | ({} if area is None else {"living_area": area})
    known = merge(Fact(name, value, Origin.FIELD) for name, value in given.items())
    assert known == Facts(living_area=area, **kept)


@pytest.mark.parametrize("written", [("rooms", 1), ("bedrooms", 0)])
@pytest.mark.parametrize(
    ("area", "quote", "kept"),
    [
        (None, "studio", {"rooms": 1}),
        (35, "T1 bis", {"rooms": 1}),
        (55, "Studio lumineux", {"rooms": 1}),
        (55, "1 pièce", {"bedrooms": 1}),  # its title repeats what its agency has counted
    ],
)
def test_a_text_may_call_it_a_studio(written, area, quote, kept):
    given = {"rooms": 1, "bedrooms": 1} | ({} if area is None else {"living_area": area})
    fields = [Fact(name, value, Origin.FIELD) for name, value in given.items()]
    text = Fact(*written, Origin.TEXT, quote)
    assert merge([*fields, text]) == merge([text, *fields]) == Facts(living_area=area, **kept)


def test_only_a_text_calls_it_a_studio():
    """The list of a site repeats what its page says."""
    names = ("rooms", "bedrooms")
    page = [Fact(name, 1, Origin.FIELD) for name in names]
    one_shower = Fact("bathrooms", 1, Origin.TEXT, "une salle d'eau")
    assert merge([*page, Fact("rooms", 1, Origin.ADDRESS), one_shower]) == Facts(bathrooms=1)
    assert merge([*page, Fact("bedrooms", 1, Origin.TEXT, "une chambre")]) == Facts()


def test_a_count_of_rooms_that_makes_sense_replaces_the_other_one():
    fields = [Fact("rooms", 3, Origin.FIELD), Fact("bedrooms", 3, Origin.FIELD)]
    texts = [Fact("rooms", 5, Origin.TEXT, "5 pièces"), Fact("rooms", 2, Origin.WORDS, "2 pièces")]
    address = Fact("rooms", 4, Origin.ADDRESS)
    assert merge([*fields, *texts, address]) == Facts(rooms=5, bedrooms=3)
    assert merge([*fields, texts[1], address]) == Facts(rooms=4, bedrooms=3)


@pytest.mark.parametrize("area", [28, 48])
def test_two_rooms_are_not_a_studio_when_the_text_counts_them(area):
    given = {"rooms": 1, "bedrooms": 1, "living_area": area}
    fields = [Fact(name, value, Origin.FIELD) for name, value in given.items()]
    text = Fact("rooms", 2, Origin.TEXT, "appartement de 2 pièces")
    assert merge([*fields, text]) == Facts(rooms=2, bedrooms=1, living_area=area)


def test_the_kinds_of_sale_add_up():
    """None of the origins says that there is no other."""
    let = Fact("sale_forms", {SaleForm.TENANTED}, Origin.FIELD)
    bids = Fact("sale_forms", {SaleForm.AUCTION}, Origin.WORDS, "mise à prix")
    read = Fact("sale_forms", {SaleForm.TENANTED}, Origin.TEXT, "vendu loué")
    both = {SaleForm.TENANTED, SaleForm.AUCTION}
    for facts, origin, quote in (
        ([let, bids], Origin.FIELD, "mise à prix"),
        ([bids, read], Origin.TEXT, "vendu loué … mise à prix"),
        ([read, bids, let], Origin.FIELD, "mise à prix"),  # « vendu loué » proves nothing more
    ):
        assert strongest(facts)["sale_forms"] == Fact("sale_forms", both, origin, quote)
    assert strongest([let])["sale_forms"] == let
    price = Fact("price", 90_000, Origin.FIELD)
    assert merge([price, read, bids]).price is None, "whatever Claude made of its text"


@pytest.mark.parametrize("origin", [Origin.FIELD, Origin.TEXT, Origin.WORDS])
@pytest.mark.parametrize(
    ("form", "price"),
    [(SaleForm.AUCTION, None), (SaleForm.LIFE_ANNUITY, None), (SaleForm.TENANTED, 90_000)],
)
def test_a_first_bid_or_a_first_payment_is_not_a_price(form, price, origin):
    said = Fact("sale_forms", {SaleForm.TENANTED, form}, origin, "les mots de l'annonce")
    prices = [Fact("price", 90_000, Origin.FIELD), Fact("price", 85_000, Origin.ADDRESS)]
    assert merge([*prices, said]).price == price


@pytest.mark.parametrize(
    ("kind", "garden", "kept"),
    [
        (Kind.HOUSE, 433, {"garden": True}),
        (Kind.HOUSE, 330, {"garden_area": 330}),
        (Kind.LAND, 433, {"garden_area": 433}),
    ],
)
def test_a_house_stands_on_its_plot_which_is_therefore_no_garden(kind, garden, kept):
    given = {"kind": kind, "land_area": 433}
    found = {**given, "garden_area": garden}.items()
    assert merge(Fact(name, value, Origin.FIELD) for name, value in found) == Facts(**given, **kept)


def test_a_garden_told_apart_from_the_plot_is_kept():
    given = {"kind": Kind.HOUSE, "land_area": 433, "garden_area": 433}
    fields = [Fact(name, value, Origin.FIELD) for name, value in given.items()]
    read = [
        Fact("garden_area", 330, Origin.TEXT, "un jardin de 330 m²"),
        Fact("garden_area", 433, Origin.WORDS, "433 m² de jardin"),
        Fact("garden_area", 900, Origin.ADDRESS),  # nor one that is larger than the plot
    ]
    known = merge([*fields, *read])
    assert (known.garden, known.garden_area) == (True, 330)
    assert merge([*fields, *read[1:]]).garden_area is None


def test_a_listing_that_says_nothing_is_all_unknown():
    draft = ListingDraft(source="exemple", external_id="1", channel=Channel.SITE)
    assert all(getattr(draft.known, name) is None for name in FACT_NAMES)


@pytest.mark.parametrize(
    "fields",
    [
        {"url": "javascript:alert(1)"},
        {"url": "//agence.example/a"},
        {"url": "file:///etc/passwd"},
        {"photos": ("https://agence.example/1.jpg", "javascript:alert(1)")},
        {"photos": ("http://agence.example/1.jpg",)},
        {"photos": ("data:image/svg+xml,<svg/>",)},
    ],
)
def test_a_listing_only_brings_web_addresses(fields):
    """They become links and images in the dashboard."""
    with pytest.raises(ValueError, match="address"):
        ListingDraft(source="exemple", external_id="1", channel=Channel.SITE, **fields)
