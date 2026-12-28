"""Orpi, on invented pages that have the bones of the real ones."""

import asyncio
import html
import json
import re
from pathlib import Path
from typing import Any

import pytest

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.geo import load_towns
from scout.core.listing import (
    Condition,
    EnergyClass,
    Facts,
    Heating,
    Kind,
    ListingDraft,
    Newness,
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
from scout.search.sources.orpi import Orpi

PAGES = Path(__file__).parents[2] / "fixtures" / "orpi"
START = "https://www.orpi.com/annonce-vente-"
ID = "aaaaaaaa-0000-4000-8000-000000000001"
FLAT = f"{START}appartement-t3-angers-49000-{ID}/"
PLOT = f"{START}terrain-guerande-44350-aaaaaaaa-0000-4000-8000-000000000002/"
DATA = re.compile(r'data-estate="([^"]*)"')


def read(url: str, name: str, **changes: Any) -> ListingDraft:
    """The invented page, once some fields of its data are changed."""

    def changed(found: re.Match) -> str:
        estate = json.loads(html.unescape(found[1])) | changes
        return f'data-estate="{html.escape(json.dumps(estate))}"'

    text = (PAGES / name).read_text(encoding="utf-8")
    return Orpi().read_page(Page(url, DATA.sub(changed, text)))


# --- The list -------------------------------------------------------------------


def test_a_survey_counts_only_the_properties_for_sale_in_france():
    class Door:
        async def file(self, url: str) -> bytes:
            assert url == "https://www.orpi.com/sitemap-biens-a-vendre.xml"
            return (PAGES / "sitemap.xml").read_bytes()

    flats_in_angers = Scope((Zone(frozenset({Kind.APARTMENT}), frozenset({"49007"})),))
    found = asyncio.run(Orpi().discover(Target(flats_in_angers, load_towns()), Door()))
    assert [lead.external_id for lead in found.leads] == [ID]
    assert (found.listed, found.unplaced) == (2, 0)


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "kind", "city", "postcode", "rooms"),
    [
        ("maison-t5-le-mans-72000", Kind.HOUSE, "le mans", "72000", 5),
        ("appartement-t2-paris-14-75014", Kind.APARTMENT, "paris 14", "75014", 2),
        ("appartement-studio-nice-06000", Kind.APARTMENT, "studio nice", "06000", None),
        ("terrain-l-isle-adam-95290", Kind.LAND, "l isle adam", "95290", None),
        ("immeuble-t3-guerande-44350", Kind.BUILDING, "guerande", "44350", None),
        ("maison-t2-dourgne-81-110", Kind.HOUSE, "dourgne", "81110", 2),
        ("appartement-t4-montpellier-34", Kind.APARTMENT, "montpellier", None, 4),
        ("terrain-saint-malo-de-beignon-5380", Kind.LAND, "saint malo de beignon", None, None),
        ("maison-t14-mertola-mertola", Kind.HOUSE, "mertola mertola", None, 14),
        ("appartement-t3-69006", Kind.APARTMENT, None, "69006", 3),
    ],
)
def test_an_address_says_what_is_for_sale_and_where(path, kind, city, postcode, rooms):
    url = f"{START}{path}-{ID}/"
    draft = Orpi().read_address(url)
    known = draft.known
    assert (draft.source, draft.external_id, draft.url) == ("orpi", ID, url)
    assert (known.kind, known.city, known.postcode, known.rooms) == (kind, city, postcode, rooms)
    assert known.transaction is Transaction.SALE
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}
    assert Orpi().read_address(url.rstrip("/")).external_id == ID


@pytest.mark.parametrize(
    "path",
    [
        f"annonce-vente-stationnement-angers-49000-{ID}/",
        f"annonce-vente-programme-neuf-angers-49000-{ID}/",
        f"annonce-location-maison-angers-49000-{ID}/",
        "annonce-vente-maison-t4-ile-maurice-1234567/",
        f"annonce-vente-maison-angers-49000-{ID}/photos",
        "acheter/angers/",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert Orpi().read_address(f"https://www.orpi.com/{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        condition=Condition.GOOD,
        city="Angers",
        postcode="49000",
        latitude=47.4736,
        longitude=-0.5542,
        price=215_000,
        living_area=68.5,
        rooms=3,
        bedrooms=2,
        bathrooms=1,
        garden=True,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY, OutdoorSpace.TERRACE}),
        pool=True,
        orientations=frozenset({Orientation.SOUTH, Orientation.WEST}),
        parking_spaces=2,
        storage_rooms=frozenset({StorageRoom.CELLAR, StorageRoom.ATTIC}),
        floor=4,
        top_floor=True,
        lift=True,
        energy_class=EnergyClass.C,
        ghg_class=EnergyClass.B,
        heating=frozenset({Heating.GAS, Heating.COLLECTIVE}),
        seller=Seller.PROFESSIONAL,
    )
    assert draft.external_id == ID
    assert draft.title == ""  # the site only has one made of the town, the rooms and the area
    assert draft.description == "Appartement inventé au dernier étage.\n\nSéjour sur parc."
    assert f"{draft.published_at:%Y-%m-%d}" == "2026-11-04"  # midnight in Paris
    assert [photo.rsplit("/", 1)[1] for photo in draft.photos] == ["a.jpg", "b.jpg"]


def test_nothing_about_the_agents_is_kept():
    kept = repr(read(FLAT, "flat.html"))
    assert not any(word in kept for word in ("Camille", "02 00", "@"))


def test_what_was_left_empty_is_not_stated():
    known = read(PLOT, "plot.html").known
    assert known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="Guérande",
        postcode="44350",
        price=98_000,
        land_area=640,
        seller=Seller.PROFESSIONAL,
    )


def test_a_new_home_and_a_life_annuity_are_told():
    known = read(FLAT, "flat.html", new=True, isLifeAnnuity=True, generalCondition=None).known
    assert known.newness is Newness.NEW
    assert known.condition is None
    assert known.sale_forms == frozenset({SaleForm.LIFE_ANNUITY})


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("detached", True),
        ("semi_detached", False),
        ("terraced", False),
        ("end_of_terrace", False),
        ("townhouse", None),
        ("castle", None),
        (None, None),
    ],
)
def test_a_house_that_stands_alone_is_told(code, expected):
    house = f"{START}maison-t3-angers-49000-{ID}/"
    assert read(house, "flat.html", subType=code).known.detached is expected


def test_a_price_on_request_is_left_out():
    assert read(FLAT, "flat.html", price=0).known.price is None


@pytest.mark.parametrize(
    ("spaces", "garage", "expected"),
    [(2, True, (2, None)), (None, True, (None, True)), (0, False, (None, None))],
)
def test_a_garage_that_nobody_counted_may_be_a_double_one(spaces, garage, expected):
    known = read(FLAT, "flat.html", nbParkingSpaces=spaces, garage=garage).known
    assert (known.parking_spaces, known.parking) == expected


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("new", Condition.GOOD),  # also said of an old house that has been done up
        ("mint", Condition.GOOD),
        ("fair", Condition.TO_REFRESH),
        ("poor", Condition.MAJOR_WORKS),
        ("haunted", None),
    ],
)
def test_the_state_of_a_home_is_a_code(code, expected):
    known = read(FLAT, "flat.html", generalCondition=code).known
    assert (known.condition, known.newness) == (expected, None)


@pytest.mark.parametrize(("charge", "fees"), [(1_260, 1_260), (0, None), (None, None)])
def test_the_fees_are_those_of_a_year(charge, fees):
    assert read(FLAT, "flat.html", condoCharge=charge).known.condo_fees == fees


def test_a_zero_is_a_box_that_nobody_filled_in():
    assert read(FLAT, "flat.html", nbWashrooms=0).known.bathrooms is None


@pytest.mark.parametrize(
    ("floor", "floors", "expected"),
    [(2, 4, (2, False)), (0, 4, (None, None)), (3, None, (3, None)), (5, 4, (5, None))],
)
def test_the_floor_zero_says_nothing(floor, floors, expected):
    known = read(FLAT, "flat.html", storyLocation=floor, story=floors).known
    assert (known.floor, known.top_floor) == expected


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize("change", [{"sold": True}, {"enabled": False}])
def test_a_home_that_can_no_longer_be_bought_is_gone(change):
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", **change)


def test_a_listing_taken_down_leads_elsewhere():
    with pytest.raises(PageGoneError):
        read("https://www.orpi.com/acheter/angers/", "flat.html")


@pytest.mark.parametrize(
    "change",
    [{"reference": "another"}, {"reference": None}, {"transaction": "sale"}],
)
def test_data_that_is_not_that_of_the_listing_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        read(FLAT, "flat.html", **change)


@pytest.mark.parametrize(
    "text",
    [
        "<html></html>",
        '<div data-estate="oops"></div>',
        '<div data-estate="[1]"></div>',
        f'<div data-estate="{{&quot;reference&quot;:&quot;{ID}&quot;,'
        '&quot;transaction&quot;:&quot;buy&quot;}"></div>',  # no price at all
    ],
)
def test_a_page_without_its_data_is_a_change_of_the_site(text):
    with pytest.raises(SiteChangedError):
        Orpi().read_page(Page(FLAT, text))


@pytest.mark.parametrize(
    "change",
    [
        {"city": "Angers", "imagesFull": 7, "longAd": None},
        {"energyFeatures": {"a": 1}, "heatingCoolingFeatures": [None, 3]},
        {"generalCondition": ["good"], "consumptionIndex": "3", "emissionIndex": 9},
        {"storyLocation": "4", "story": "4", "nbParkingSpaces": [], "exposure": 5},
    ],
)
def test_data_of_another_shape_is_left_out(change):
    assert read(FLAT, "flat.html", **change).known.price == 215_000
