"""Safti, on invented pages that have the bones of the real ones."""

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
    Orientation,
    Origin,
    OutdoorSpace,
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Page, Target
from scout.search.sources.safti import Safti

PAGES = Path(__file__).parents[2] / "fixtures" / "safti"
FLAT = "https://www.safti.fr/annonces/achat/appartement/angers-49000/9900001"
PLOT = "https://www.safti.fr/annonces/achat/terrain/guerande-44350/9900003"


def read(url: str, name: str, *changes: tuple[str, str]) -> ListingDraft:
    """The invented page, once changed the way a site could."""
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return Safti().read_page(Page(url, text))


# --- The list -------------------------------------------------------------------


def test_a_survey_reads_every_list_and_counts_only_what_is_for_sale():
    asked = []

    class Door:
        async def file(self, url: str) -> bytes:
            asked.append(url)
            return (PAGES / "sitemap.xml").read_bytes()

    houses_in_saint_nazaire = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44184"})),))
    target = Target(houses_in_saint_nazaire, load_towns())
    found = asyncio.run(Safti().discover(target, Door()))
    assert [lead.external_id for lead in found.leads] == ["9900004"]
    assert (found.listed, found.unplaced) == (2, 0)
    assert len(asked) == len({*asked}) == len(Safti.info.kinds)


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "kind", "city", "postcode", "reference"),
    [
        ("maison/le-mans-72000/1234567", Kind.HOUSE, "le mans", "72000", "1234567"),
        ("appartement/angers-49000/9900001/", Kind.APARTMENT, "angers", "49000", "9900001"),
        ("terrain/l-isle-adam-95290/1", Kind.LAND, "l isle adam", "95290", "1"),
        ("immeuble/paris-9e-75009/2", Kind.BUILDING, "paris 9e", "75009", "2"),
    ],
)
def test_an_address_says_what_is_for_sale_and_where(path, kind, city, postcode, reference):
    url = f"https://www.safti.fr/annonces/achat/{path}"
    draft = Safti().read_address(url)
    known = draft.known
    assert (draft.source, draft.external_id, draft.url) == ("safti", reference, url)
    assert (known.kind, known.city, known.postcode) == (kind, city, postcode)
    assert known.transaction is Transaction.SALE
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


@pytest.mark.parametrize(
    "path",
    [
        "/annonces/location/maison/angers-49000/9900005",  # some rentals are in its lists
        "/annonces/achat/parking/angers-49000/9900006",
        "/annonces/achat/maison/angers-49000",  # the homes of a town
        "/annonces/achat/maison/angers-49000/9900001/photos",
        "/bien-indisponible?localities=angers-49000",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert Safti().read_address(f"https://www.safti.fr{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="Angers",
        postcode="49000",
        latitude=47.4736,
        longitude=-0.5542,
        price=215_000,
        condo_fees=1_380,
        living_area=68,
        rooms=3,
        bedrooms=2,
        bathrooms=2,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY}),
        orientations=frozenset({Orientation.SOUTH, Orientation.WEST}),
        parking_spaces=1,
        storage_rooms=frozenset({StorageRoom.CELLAR, StorageRoom.ATTIC}),
        floor=4,
        top_floor=True,
        lift=True,
        energy_class=EnergyClass.C,
        ghg_class=EnergyClass.B,
        heating=frozenset({Heating.GAS, Heating.COLLECTIVE}),
        year_built=1972,
        seller=Seller.PROFESSIONAL,
    )
    assert draft.external_id == "9900001"
    assert draft.title == "Dernier étage avec balcon & box"
    assert f"{draft.published_at:%Y-%m-%d}" == "2026-11-05"
    assert [photo.rsplit("/", 1)[1] for photo in draft.photos] == ["a.jpg", "b.jpg"]


def test_the_description_is_the_whole_one():
    description = read(FLAT, "flat.html").description
    assert description.startswith(
        "Au quatrième et dernier étage, cet appartement s’ouvre sur un parc."
    )
    assert "Copropriété de 24 lots." in description.splitlines()
    # The page has it twice, for the printer then for the screen, and buttons below.
    assert description.count("Copropriété") == 1
    assert description.endswith("camille@safti.example")


def test_the_area_of_a_plot_is_not_one_to_live_in():
    known = read(PLOT, "plot.html").known
    assert (known.land_area, known.living_area) == (640, None)


def test_what_the_agent_left_empty_is_not_stated():
    known = read(PLOT, "plot.html").known
    empty = ("condo_fees", "rooms", "bedrooms", "bathrooms", "parking_spaces", "floor", "top_floor")
    ticked = ("outdoor_spaces", "pool", "orientations", "storage_rooms", "lift", "heating")
    assert [getattr(known, name) for name in empty + ticked] == [None] * 13


@pytest.mark.parametrize(
    ("floor", "floors", "expected"),
    [(0, 3, (0, False)), (3, 3, (3, True)), (2, 0, (2, None)), ("null", 5, (None, None))],
)
def test_the_top_floor_needs_the_number_of_floors(floor, floors, expected):
    said = r"\"floor\":{},\"floorNumber\":{}"
    known = read(FLAT, "flat.html", (said.format(4, 4), said.format(floor, floors))).known
    assert (known.floor, known.top_floor) == expected


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize("mark", ["sold", "underCompromise"])
def test_a_home_that_can_no_longer_be_bought_is_gone(mark):
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", (rf"\"{mark}\":false", rf"\"{mark}\":true"))


def test_a_listing_taken_down_leads_elsewhere():
    with pytest.raises(PageGoneError):
        read("https://www.safti.fr/bien-indisponible?localities=angers-49000", "flat.html")


def test_a_page_without_its_data_is_a_change_of_the_site():
    with pytest.raises(SiteChangedError):
        read(FLAT, "flat.html", ("RealEstateListing", "Thing"))


@pytest.mark.parametrize(
    "change",
    [
        ("self.__next_f.push(", "self.__later.push("),
        ("self.__next_f.push([1, ", "self.__next_f.push([1, oops"),
        (r"{\"annonce\":", r"{\"bien\":"),
        (r"{\"annonce\":{", r"{\"annonce\":7,\"x\":{"),
        (r"\"propertyReference\":9900001", r"\"propertyReference\":9900002"),  # another home
    ],
)
def test_the_essential_is_read_without_the_record_of_the_page(change, caplog):
    known = read(FLAT, "flat.html", change).known
    assert (known.price, known.living_area, known.rooms, known.city) == (215_000, 68, 3, "Angers")
    assert (known.lift, known.floor, known.latitude) == (None, None, None)
    assert "says less than usual" in caplog.text


@pytest.mark.parametrize(
    "change",
    [
        ('"additionalProperty": [', '"additionalProperty": null, "x": ['),
        ('"mainEntity": {', '"mainEntity": [], "x": {'),
        (r"\"Commodités\":[", r"\"Commodités\":{\"a\":1},\"x\":["),
        (r"\"Commodités\":[", r"\"Commodités\":[{\"a\":1},null,"),
    ],
)
def test_data_of_another_shape_is_left_out(change):
    assert read(FLAT, "flat.html", change).known.price == 215_000
