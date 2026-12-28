"""Giboire, on invented pages that have the bones of the real ones."""

import asyncio
from pathlib import Path

import pytest

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.geo import load_towns
from scout.core.listing import (
    EnergyClass,
    Facts,
    Heating,
    Kind,
    ListingDraft,
    Newness,
    Origin,
    Seller,
    Transaction,
)
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Page, Survey, Target
from scout.search.sources.giboire import Giboire

PAGES = Path(__file__).parents[2] / "fixtures" / "giboire"
SITE = "https://www.giboire.com"
FLAT = f"{SITE}/achat/appartement/angers/appartement-t3-angers-zz90002e/"
PLOT = f"{SITE}/terrain/terrain/guerande/terrain-t3-guerande-zz-aa90004/"
TO_BE_BUILT = f"{SITE}/achat/maison/saint-herblain/maison-t5-900000001-a12/"
ANOTHER = f"{SITE}/achat/appartement/angers/appartement-t2-angers-zz90009/"


def read(url: str, name: str, *changes: tuple[str, str]) -> ListingDraft:
    """The invented page, once changed the way a site could."""
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return Giboire().read_page(Page(url, text))


# --- The list -------------------------------------------------------------------


def survey(first: str, second: str) -> tuple[Survey, list[str]]:
    """What is found for a house in Saint-Nazaire, and the files that were asked for."""
    held = {
        "sitemap_index.xml": "sitemap_index.xml",
        "estate-sitemap.xml": first,
        "estate-sitemap2.xml": second,
    }
    asked = []

    class Door:
        async def file(self, url: str) -> bytes:
            asked.append(url.removeprefix(f"{SITE}/"))
            return (PAGES / held[asked[-1]]).read_bytes()

    houses_in_saint_nazaire = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44184"})),))
    target = Target(houses_in_saint_nazaire, load_towns())
    return asyncio.run(Giboire().discover(target, Door())), asked


def test_a_survey_keeps_the_homes_among_all_that_the_group_offers():
    found, asked = survey("estate-sitemap.xml", "estate-sitemap2.xml")
    assert [lead.external_id for lead in found.leads] == ["zz90003"]
    assert (found.listed, found.unplaced) == (3, 0)
    assert asked == ["sitemap_index.xml", "estate-sitemap.xml", "estate-sitemap2.xml"]


def test_one_file_may_hold_no_home_for_sale_but_not_all_of_them():
    found, _ = survey("estate-sitemap2.xml", "estate-sitemap.xml")
    assert found.listed == 3
    with pytest.raises(SiteChangedError):
        survey("estate-sitemap2.xml", "estate-sitemap2.xml")


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "kind", "city", "rooms", "reference"),
    [
        ("achat/maison/le-mans/maison-t5-le-mans-zz1", Kind.HOUSE, "le mans", 5, "zz1"),
        (
            "achat/appartement/pace/appartement-t1-pace-zz-aa2e-99/",
            Kind.APARTMENT,
            "pace",
            1,
            "zz-aa2e-99",
        ),
        ("terrain/terrain/pace/terrain-pace-zz3/", Kind.LAND, "pace", None, "zz3"),
        # Rooms that nobody counted: those of a house to pull down.
        ("terrain/terrain/pace/terrain-t3-pace-zz4/", Kind.LAND, "pace", None, "zz4"),
        ("achat/maison/pace/maison-t1-pace-zz5/", Kind.HOUSE, "pace", None, "zz5"),
    ],
)
def test_an_address_says_what_is_for_sale_and_where(path, kind, city, rooms, reference):
    url = f"{SITE}/{path}"
    draft = Giboire().read_address(url)
    assert (draft.source, draft.external_id, draft.url) == ("giboire", reference, url)
    assert draft.known == Facts(transaction=Transaction.SALE, kind=kind, city=city, rooms=rooms)
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


def test_a_reference_with_the_number_of_a_programme_is_a_home_to_be_built():
    draft = Giboire().read_address(TO_BE_BUILT)
    assert draft.external_id == "900000001-a12"
    assert (draft.known.city, draft.known.rooms) == ("saint herblain", 5)
    assert draft.known.newness is Newness.NEW


@pytest.mark.parametrize(
    "path",
    [
        "/achat/parking/angers/parking-t1-angers-zz90005/",
        "/achat/maison/angers/",  # the homes of a town
        "/achat/maison/angers/maison-t5-angers-zz1/photos/",
        "/location/maison/angers/maison-t4-angers-zz90007/",
        "/neuf/programme/angers/residence-inventee/",
        "/terrain/lotissement/angers/le-clos-invente/",
        "/entreprises-commerces/bureau/angers/bureau-angers-zz90001/",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert Giboire().read_address(f"{SITE}{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    # Neither the bathrooms nor the floor: what the page says of them has two meanings.
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="ANGERS",
        postcode="49000",
        latitude=47.47,
        longitude=-0.55,
        price=214_500,
        condo_fees=1_380,
        living_area=68,
        rooms=3,
        bedrooms=2,
        parking_spaces=3,
        lift=True,
        energy_class=EnergyClass.C,
        ghg_class=EnergyClass.B,
        year_built=1972,
        seller=Seller.PROFESSIONAL,
    )
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}
    assert (draft.external_id, draft.url) == ("zz90002e", FLAT)
    assert draft.title == "Dernier étage & vue sur le parc"
    assert draft.description.splitlines() == [
        "Appartement inventé pour les essais, au dernier étage.",
        "Il donne sur un parc.",
        "Prix FAI : 214 500 euros dont 6.25 % honoraires TTC à la charge de l’acquéreur.",
        "Copropriété de 24 lots – dont 20 lots habitation. (Pas de procédure en cours).",
        "Charges annuelles : 1380.4 euros.",
        "Camille Exemple (EI) Agent Commercial – ANGERS.",
    ]
    assert draft.published_at is None  # its dates are those of the last night
    assert [photo.rsplit("/", 1)[1] for photo in draft.photos] == [
        "90000002a.jpg",
        "90000002b-1.jpg",
        "90000002c.jpg",
    ]


def test_a_home_without_a_price_is_read_on_the_page_alone():
    """Its data have no offer at all, and all that describes the home was in there."""
    known = read(FLAT, "flat.html", ('"offers": {', '"x": {')).known
    assert (known.price, known.latitude, known.year_built) == (None, None, None)
    assert (known.city, known.postcode) == ("ANGERS", "49000")
    assert (known.living_area, known.rooms, known.bedrooms) == (68, 3, 2)
    assert (known.parking_spaces, known.energy_class) == (3, EnergyClass.C)


def test_a_plot_is_not_described_by_the_house_to_pull_down():
    draft = read(PLOT, "plot.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="Guérande",
        postcode="44350",
        latitude=47.33,
        longitude=-2.43,
        price=98_000,
        land_area=640,
        seller=Seller.PROFESSIONAL,
    )
    assert draft.title == ""  # the site only has « Terrain T3 »


def test_the_rooms_of_a_house_to_pull_down_are_not_stated():
    house = f"{SITE}/achat/maison/angers/maison-t1-angers-zz5/"
    one_room = ('"value": 3, "unitCode": "ROOM"', '"value": 1, "unitCode": "ROOM"')
    flat = read(FLAT, "flat.html", one_room).facts
    assert [fact.value for fact in flat if fact.name == "rooms"] == [1]
    house = read(house, "flat.html", (FLAT, house), one_room).facts
    assert "rooms" not in {fact.name for fact in house}


def test_a_home_to_be_built_is_a_new_one():
    known = read(TO_BE_BUILT, "flat.html", (FLAT, TO_BE_BUILT)).known
    assert known.newness is Newness.NEW


def test_the_area_of_something_else_than_a_plot_is_not_the_one_of_its_land():
    other = ("Diagnostic de performance énergétique", "Superficie")
    assert read(FLAT, "flat.html", other).known.land_area is None


@pytest.mark.parametrize(
    ("place", "garage", "expected"),
    [("2 place(s) de parking", "", 2), ("", "1 garage(s)", 1), ("", "", None)],
)
def test_a_garage_counts_as_a_parking_space(place, garage, expected):
    changes = ("1 place(s) de parking", place), ("2 garage(s)", garage)
    assert read(FLAT, "flat.html", *changes).known.parking_spaces == expected


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Chauffage Sans", None),
        ("Chauffage Collectif", {Heating.COLLECTIVE}),
        ("Chauffage Individuel gaz", {Heating.GAS}),
    ],
)
def test_the_heating_is_stated_when_the_label_names_it(label, expected):
    known = read(FLAT, "flat.html", ("Chauffage Individuel", label)).known
    assert known.heating == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Charges annuelles : 1 380 euros.", 1_380),
        ("Charges annuelles : 0 euros.", None),
        ("Charges mensuelles : 115 euros.", None),
    ],
)
def test_the_fees_are_those_of_a_year(line, expected):
    written = "Charges annuelles : 1380.4&nbsp; euros."
    assert read(FLAT, "flat.html", (written, line)).known.condo_fees == expected


def test_what_is_not_filled_in_is_not_stated():
    changes = ("Ascenseur", ""), ("note-dpe-active", ""), ("note-ges-active", "")
    known = read(FLAT, "flat.html", *changes).known
    assert (known.lift, known.energy_class, known.ghg_class) == (None, None, None)


def test_a_text_and_photos_that_are_not_found_come_from_the_data():
    changes = ("descriptif-bien_description-text", "text"), ("popin-slider_slide", "slide")
    draft = read(FLAT, "flat.html", *changes)
    assert draft.description.startswith("Appartement inventé")
    assert [photo.rsplit("/", 1)[1] for photo in draft.photos] == [
        "90000002a.jpg",
        "90000002b-1.jpg",
    ]


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        ("schema.org/InStock", "schema.org/SoldOut"),
        ("schema.org/InStock", "schema.org/Sold"),
        ("schema.org/InStock", "schema.org/OutOfStock"),
        ("schema.org/InStock", "schema.org/Discontinued"),
        ("Exclusivité", "Vendu"),
        ("Exclusivité", "SOUS COMPROMIS"),
        ("Exclusivité", " Sous offre "),
    ],
)
def test_a_home_that_can_no_longer_be_bought_is_gone(change):
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", change)


def test_a_sold_home_is_gone_even_when_its_data_are_too():
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", ("Exclusivité", "Vendu"), ('"itemListElement"', '"elements"'))


@pytest.mark.parametrize("tag", ["Vendu loué", "Nouveauté", "Baisse de prix"])
def test_any_other_tag_does_not_make_it_sold(tag):
    assert read(FLAT, "flat.html", ("Exclusivité", tag)).known.price == 214_500


def test_a_listing_taken_down_leads_elsewhere():
    with pytest.raises(PageGoneError):
        read(f"{SITE}/achat/appartement/angers/", "flat.html")


@pytest.mark.parametrize(
    "change",
    [
        ("application/ld+json", "application/json"),
        ('"itemListElement"', '"elements"'),
        ('"itemOffered": {', '"itemOffered": "Appartement T3", "x": {'),
        (f'"url": "{FLAT}",\n      "name"', f'"url": "{ANOTHER}",\n      "name"'),
    ],
)
def test_a_page_without_the_data_of_its_listing_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        read(FLAT, "flat.html", change)


def test_another_home_on_the_page_is_not_this_one():
    start = '"numberOfItems": 1,\n   "itemListElement": ['
    first = f'{{"item": {{"url": "{ANOTHER}", "offers": {{"price": 1000, "itemOffered": {{}}}}}}}},'
    assert read(FLAT, "flat.html", (start, start + first)).known.price == 214_500


@pytest.mark.parametrize(
    "change",
    [
        ('"additionalProperty": [', '"additionalProperty": null, "x": ['),
        ('"additionalProperty": [', '"additionalProperty": [null, 7,'),
        ('"address": {', '"address": [], "x": {'),
        ('"geo": {', '"geo": "47.47", "x": {'),
        ('"floorSize": {', '"floorSize": 68, "x": {'),
        ('"image": [', '"image": null, "x": ['),
        ('"itemListElement": [\n    {"@type"', '"itemListElement": [\n    null, {"@type"'),
    ],
)
def test_data_of_another_shape_is_left_out(change):
    assert read(FLAT, "flat.html", change).known.price == 214_500
