"""Expertimo, on invented pages that have the bones of the real ones."""

import asyncio
import json
import re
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
    Orientation,
    Origin,
    OutdoorSpace,
    SaleForm,
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Page, Target
from scout.search.sources.expertimo import Expertimo

PAGES = Path(__file__).parents[2] / "fixtures" / "expertimo"
START = "https://www.expertimo.com/achat-immobilier/annonce/"
FLAT = f"{START}990001-appartement-3-pieces-angers"
PLOT = f"{START}990003-terrain-640-m2-guerande"
ROW = re.compile(r'\[\\"expertimo\\",[^\]]*\]')


def read(
    url: str, name: str, *changes: tuple[str, str], cells: dict[int, str] | None = None
) -> ListingDraft:
    """The invented page, once changed the way a site could.

    ``cells``: those of the row that the agents' software fills in, by their place from 1.
    """
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    if cells:
        found = ROW.search(text)
        row = json.loads(found[0].replace(r"\"", '"'))
        for place, value in cells.items():
            row[place - 1] = value
        written = json.dumps(row, ensure_ascii=False).replace('"', r"\"")
        text = text[: found.start()] + written + text[found.end() :]
    return Expertimo().read_page(Page(url, text))


# --- The list -------------------------------------------------------------------


def test_a_survey_counts_what_is_for_sale_and_opens_the_latest_first():
    asked = []

    class Door:
        async def file(self, url: str) -> bytes:
            asked.append(url)
            return (PAGES / "sitemap.xml").read_bytes()

    houses_in_saint_nazaire = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44184"})),))
    target = Target(houses_in_saint_nazaire, load_towns())
    found = asyncio.run(Expertimo().discover(target, Door()))
    # The one that doesn't say what it is may be a house: only its page can tell.
    assert [lead.external_id for lead in found.leads] == ["99005", "990011", "990012"]
    assert (found.listed, found.unplaced) == (5, 1)
    assert asked == ["https://www.expertimo.com/sitemap.xml?part=annonces-achat"]


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("7-maison-5-pieces-le-mans", Facts(kind=Kind.HOUSE, city="le mans", rooms=5)),
        ("7-chateau-20-pieces-angers/", Facts(kind=Kind.HOUSE, city="angers", rooms=20)),
        ("7-appartement-1-piece-angers", Facts(kind=Kind.APARTMENT, city="angers", rooms=1)),
        ("7-loft-2-pieces-nantes", Facts(kind=Kind.APARTMENT, city="nantes", rooms=2)),
        ("7-terrain-640-m2-guerande", Facts(kind=Kind.LAND, city="guerande", land_area=640)),
        ("7-immeuble-95-m2-rue", Facts(kind=Kind.BUILDING, city="rue", living_area=95)),
        ("7-maison-l-ile-d-yeu", Facts(kind=Kind.HOUSE, city="l ile d yeu")),
        ("7-maison-7-pieces", Facts(kind=Kind.HOUSE, rooms=7)),
        ("7-bien-33-m2-saint-nazaire", Facts(city="saint nazaire")),  # an area of what?
    ],
)
def test_an_address_says_what_is_for_sale_and_where(path, expected):
    draft = Expertimo().read_address(START + path)
    assert (draft.source, draft.external_id, draft.url) == ("expertimo", "7", START + path)
    said = {fact.name: fact.value for fact in draft.facts}
    assert said.pop("transaction") is Transaction.SALE
    assert Facts(**said) == expected
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


@pytest.mark.parametrize(
    "path",
    [
        "annonce/990014-parking-saint-nazaire",
        "annonce/990015-fonds-de-commerce-60-m2-angers",
        "annonce/990016-local-80-m2-angers",
        "annonce/990017-bureaux-80-m2-angers",
        "annonce/990018-cave-angers",
        "annonce/990001-appartement-3-pieces-angers/photos",
        "annonce/990001",
        "maine-et-loire",  # the homes of a department
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert Expertimo().read_address(f"https://www.expertimo.com/achat-immobilier/{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="Angers",
        postcode="49000",
        price=214_000,
        condo_fees=1_380,
        living_area=68.4,
        rooms=3,
        bedrooms=2,
        bathrooms=2,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY}),
        orientations=frozenset({Orientation.SOUTH, Orientation.WEST}),
        parking_spaces=2,
        storage_rooms=frozenset({StorageRoom.CELLAR}),
        floor=4,
        top_floor=True,
        lift=True,
        energy_class=EnergyClass.C,
        ghg_class=EnergyClass.B,
        heating=frozenset({Heating.GAS, Heating.COLLECTIVE}),
        year_built=1972,
        seller=Seller.PROFESSIONAL,
    )
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}
    assert (draft.external_id, draft.url) == ("990001", FLAT)
    assert draft.title == "Dernier étage avec balcon & box"
    assert f"{draft.published_at:%Y-%m-%d}" == "2026-11-05"


def test_the_description_is_the_whole_one():
    lines = read(FLAT, "flat.html").description.splitlines()
    assert lines[0] == "Au quatrième et dernier étage, cet appartement s'ouvre sur un parc."
    assert lines[2] == "Copropriété de 24 lots."  # hidden behind « Lire plus »
    assert lines[-1].endswith("camille@expertimo.example")


def test_every_photo_is_taken_in_the_size_of_the_page():
    where = "https://photos.immobooster.com/v1/expertimo/biens/9001/990001"
    names = ("photo_a1", "photo_b2", "photo_c3_Inc_0")
    assert read(FLAT, "flat.html").photos == tuple(f"{where}/{name}/1200.webp" for name in names)


def test_a_plot_has_an_area_of_land_and_nothing_that_nobody_filled_in():
    draft = read(PLOT, "plot.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="Guérande",
        postcode="44350",
        price=152_000,
        land_area=640,
        seller=Seller.PROFESSIONAL,
    )


def test_a_house_has_both_areas():
    url = f"{START}990001-maison-3-pieces-angers"
    known = read(url, "flat.html", (r"\"surfaceTerrain\":0", r"\"surfaceTerrain\":420")).known
    assert (known.kind, known.living_area, known.land_area) == (Kind.HOUSE, 68.4, 420)


def test_the_rooms_of_a_building_are_only_in_the_data_of_the_page():
    url = f"{START}990001-immeuble-68-m2-angers"
    known = read(url, "flat.html", ('"numberOfRooms": 3,', "")).known
    assert (known.kind, known.living_area, known.rooms) == (Kind.BUILDING, 68.4, 3)


@pytest.mark.parametrize(
    ("word", "kind", "living_area", "land_area"),
    [
        ("maison/villa", Kind.HOUSE, 68.4, None),
        ("château", Kind.HOUSE, 68.4, None),
        ("loft/atelier/surface", Kind.APARTMENT, 68.4, None),
        ("immeuble", Kind.BUILDING, 68.4, None),
        ("terrain", Kind.LAND, None, 68.4),
        ("divers", None, None, None),
    ],
)
def test_the_page_tells_what_its_address_does_not(word, kind, living_area, land_area):
    said = r"\"typeBien\":\"{}\"".format
    url = f"{START}990001-bien-68-m2-angers"
    known = read(url, "flat.html", (said("appartement"), said(word))).known
    assert (known.kind, known.living_area, known.land_area) == (kind, living_area, land_area)


@pytest.mark.parametrize("day", ["2025-12-03", "2026-10-14"])
def test_the_day_when_the_site_took_in_its_old_listings_is_not_their_date(day):
    assert read(FLAT, "flat.html", ('"2026-11-05"', f'"{day}"')).published_at is None


@pytest.mark.parametrize(
    ("floor", "floors", "expected"),
    [
        ("3", "9", (3, False)),
        ("4", "4", (4, True)),
        ("5", "6", (5, None)),  # the ground floor may be one of the six
        ("0", "3", (0, False)),
        ("7", "3", (7, None)),
        ("0", "0", (0, None)),  # nobody has counted them
        ("", "3", (None, None)),
    ],
)
def test_the_top_floor_needs_a_number_of_floors_that_agrees(floor, floors, expected):
    known = read(FLAT, "flat.html", cells={24: floor, 25: floors}).known
    assert (known.floor, known.top_floor) == expected


def test_a_no_is_not_believed():
    answered = read(FLAT, "flat.html", cells={41: "NON", 65: "OUI"}).known
    assert (answered.lift, answered.pool) == (None, True)
    left_empty = read(FLAT, "flat.html", cells={41: "", 65: ""}).known
    assert (left_empty.lift, left_empty.pool) == (None, None)


def test_the_terrace_and_every_orientation_have_their_own_box():
    boxes = {35: "", 36: "OUI", 37: "OUI", 38: "OUI", 39: "0", 42: "NON", 48: "OUI"}
    known = read(FLAT, "flat.html", cells=boxes).known
    assert known.orientations == {Orientation.EAST, Orientation.WEST, Orientation.NORTH}
    assert known.outdoor_spaces == {OutdoorSpace.TERRACE}
    assert known.storage_rooms is None  # there may still be a basement


@pytest.mark.parametrize(
    ("parkings", "boxes", "expected"), [("5", "3", 8), ("", "1", 1), ("7", "", 7), ("0", "", None)]
)
def test_parking_places_and_boxes_are_counted_together(parkings, boxes, expected):
    known = read(FLAT, "flat.html", cells={43: parkings, 44: boxes}).known
    assert known.parking_spaces == expected


@pytest.mark.parametrize("nothing", [r"\"NS\"", "null", r"\"\""])
def test_no_emissions_are_told_without_an_energy_class(nothing):
    """The site says « A » by itself then, and shows nothing."""
    said = r"\"bilanConsommationEnergie\":{},\"bilanEmissionsGES\":{}".format
    change = said(r"\"C\"", r"\"B\""), said(nothing, r"\"A\"")
    known = read(FLAT, "flat.html", change).known
    assert (known.energy_class, known.ghg_class) == (None, None)


def test_a_life_annuity_says_so():
    said = r"\"typeAnnonce\":\"{}\"".format
    known = read(FLAT, "flat.html", (said("Vente"), said("Viager"))).known
    assert known.sale_forms == {SaleForm.LIFE_ANNUITY}


def test_a_price_that_the_agent_hides_is_left_out():
    hidden = (r"\"prixMasque\":false", r"\"prixMasque\":true")
    assert read(FLAT, "flat.html", hidden).known.price is None


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize("status", ["SousCompromis", "SousOffre", "Vendu"])
def test_a_home_that_can_no_longer_be_bought_is_gone(status):
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", (r"\"statut\":\"Actif\"", rf"\"statut\":\"{status}\""))


def test_a_withdrawn_home_is_gone_even_without_the_rest_of_its_page():
    with pytest.raises(SoldError):
        read(
            FLAT,
            "flat.html",
            (r"\"disponible\":true", r"\"disponible\":false"),
            ("RealEstateListing", "Thing"),
        )


def test_a_home_under_contract_is_gone_even_without_the_record_of_the_page():
    silent = ("self.__next_f.push([1,", "self.__later.push([1,")
    shown = ("<h3>Description<", "<p>Ce bien est sous compromis de vente</p><h3>Description<")
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", silent, shown)


def test_a_suggested_home_under_contract_hides_nothing():
    suggested = ("</body>", "<div>Sous compromis</div></body>")
    assert read(FLAT, "flat.html", suggested).known.price == 214_000


@pytest.mark.parametrize("status", [r"\"Estimation\"", r"\"Nouveau\"", "null", "{}"])
def test_a_status_that_says_nothing_clear_hides_nothing(status):
    change = (r"\"statut\":\"Actif\"", rf"\"statut\":{status}")
    assert read(FLAT, "flat.html", change).known.price == 214_000


def test_a_listing_taken_down_leads_elsewhere():
    with pytest.raises(PageGoneError):
        read("https://www.expertimo.com/achat-immobilier/maine-et-loire", "flat.html")


@pytest.mark.parametrize(
    "change", [("RealEstateListing", "Thing"), ('"about": {', '"x": {'), ('"address": {', '"x": {')]
)
def test_a_page_without_its_data_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        read(FLAT, "flat.html", change)


@pytest.mark.parametrize(
    "change",
    [
        ("self.__next_f.push([1,", "self.__later.push([1,"),
        (r"\"annonceId\":990001", r"\"annonceId\":990002"),  # another home
        (r"{\"annonceId\":", r"{\"id\":"),
        (r"\"similaires\":[", r"\"similaires\":[oops"),
        (r"\"similaires\":[", r"\"similaires\":[" + "[" * 100_000),
    ],
)
def test_the_essential_is_read_without_the_record_of_the_page(change, caplog):
    draft = read(FLAT, "flat.html", change)
    known = draft.known
    assert (known.price, known.living_area, known.rooms, known.city) == (214_000, 68.4, 3, "Angers")
    assert (known.floor, known.lift, known.condo_fees, known.energy_class) == (None,) * 4
    assert draft.title == "Dernier étage avec balcon & box"
    assert "Copropriété de 24 lots." in draft.description
    assert len(draft.photos) == 2  # those given to search engines
    assert "says less than usual" in caplog.text


@pytest.mark.parametrize(
    "change",
    [
        (r"[\"expertimo\",", r"[\"autre\","),
        (r"[\"expertimo\",", r"[\"expertimo\",\"\","),  # everything has moved by one place
        (r"\"8800001\",\"\"", r"\"8800002\",\"\""),  # another home
        (r"\"4.12\",\"\"", r"\"4.12\",oops"),
    ],
)
def test_a_row_that_is_not_in_its_place_is_left_out(change, caplog):
    known = read(FLAT, "flat.html", change).known
    named = ("floor", "top_floor", "lift", "pool", "year_built", "orientations", "parking_spaces")
    assert [getattr(known, name) for name in named] == [None] * 7
    assert (known.bedrooms, known.energy_class) == (2, EnergyClass.C)
    assert "says less than usual" in caplog.text


def test_a_page_as_usual_is_not_reported(caplog):
    read(FLAT, "flat.html")
    read(PLOT, "plot.html")
    assert not caplog.records


def test_a_description_that_is_not_found_is_reported(caplog):
    assert read(FLAT, "flat.html", (">Description<", ">Le bien<")).description == ""
    assert "says less than usual" in caplog.text


def test_the_title_is_also_in_the_data_of_the_page():
    renamed = ("L’annonce en quelques mots", "En bref")
    assert read(FLAT, "flat.html", renamed).title == "DERNIER ÉTAGE AVEC BALCON & BOX"


def test_a_home_without_photos_has_none():
    """The picture given to search engines is then one of the site."""
    draft = read(PLOT, "plot.html", (r"\"photoUrls\":[", r"\"photoUrls\":[],\"x\":["))
    assert draft.photos == ()


@pytest.mark.parametrize(
    "change",
    [
        (r"\"infos\":{", r"\"infos\":[],\"x\":{"),
        (r"\"details\":{", r"\"details\":7,\"x\":{"),
        (r"\"photoUrls\":[", r"\"photoUrls\":[null,{\"a\":1},"),
        (r"\"typeAnnonce\":\"Vente\"", r"\"typeAnnonce\":[1]"),
        (r"\"bilanConsommationEnergie\":\"C\"", r"\"bilanConsommationEnergie\":[\"C\"]"),
        (r"Bain\":1,\"nombreDeSallesDEau\":1", r"Bain\":\"une\",\"nombreDeSallesDEau\":[1]"),
        (r"\"4\",\"4\",\"\",\"1972\"", r"{\"a\":1},[4],null,\"ancien\""),
        (r"\"OUI\",\"OUI\",\"1\",\"1\"", "[1],{},true,3"),
        ('"datePosted": "2026-11-05"', '"datePosted": ["hier"]'),
    ],
)
def test_data_of_another_shape_is_left_out(change):
    usual, found = read(FLAT, "flat.html"), read(FLAT, "flat.html", change)
    assert set(found.facts) <= set(usual.facts)  # nothing is made up
    assert set(found.photos) <= set(usual.photos)
    assert found.known.price == 214_000
