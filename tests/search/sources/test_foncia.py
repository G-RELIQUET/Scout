"""Foncia, on invented pages that have the bones of the real ones."""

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
    Origin,
    OutdoorSpace,
    SaleForm,
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Page, Target
from scout.search.sources.foncia import Foncia

PAGES = Path(__file__).parents[2] / "fixtures" / "foncia"
SITE = "https://fr.foncia.com/achat/"
FLAT = f"{SITE}angers-49000/appartement/00990001.htm"
HOUSE = f"{SITE}guerande-44350/maison/00990002.htm"
PLOT = f"{SITE}saint-nazaire-44600/terrain/00990003.htm"


def read(url: str, name: str, *changes: tuple[str, str]) -> ListingDraft:
    """The invented page, once changed the way a site could."""
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return Foncia().read_page(Page(url, text))


def data(written: str) -> str:
    """A piece of the data of the scripts, as the page writes it."""
    return written.replace('"', "&q;")


# --- The list -------------------------------------------------------------------


def test_a_survey_leaves_aside_what_is_not_a_home_or_land():
    class Door:
        async def file(self, url: str) -> bytes:
            assert url == "https://fr.foncia.com/achat-annonce.xml"
            return (PAGES / "sitemap.xml").read_bytes()

    houses_in_saint_nazaire = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44184"})),))
    target = Target(houses_in_saint_nazaire, load_towns())
    found = asyncio.run(Foncia().discover(target, Door()))
    assert [lead.external_id for lead in found.leads] == ["00990004"]
    assert (found.listed, found.unplaced) == (2, 0)


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "kind", "city", "postcode", "reference"),
    [
        ("le-mans-72000/maison/00012345", Kind.HOUSE, "le mans", "72000", "00012345"),
        ("cannes-06/appartement/00990001", Kind.APARTMENT, "cannes", None, "00990001"),
        ("ajaccio-2a/terrain/1", Kind.LAND, "ajaccio", None, "1"),
        ("cornimont-88310/immeuble/S_000001", Kind.BUILDING, "cornimont", "88310", "S_000001"),
    ],
)
def test_an_address_says_what_is_for_sale_and_where(path, kind, city, postcode, reference):
    url = f"{SITE}{path}.htm"
    draft = Foncia().read_address(url)
    known = draft.known
    assert (draft.source, draft.external_id, draft.url) == ("foncia", reference, url)
    assert (known.kind, known.city, known.postcode) == (kind, city, postcode)
    assert known.transaction is Transaction.SALE
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


@pytest.mark.parametrize(
    "path",
    [
        "/achat/angers-49000/parking/00990005.htm",
        "/achat/angers-49000/local-commercial/00990006.htm",
        "/location/angers-49000/appartement/00990001.htm",
        "/achat/angers-49000/maison",  # the homes of a town
        "/achat/angers-49000/maison_5-pieces-ou-plus",
        "/achat/loire-atlantique-44",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert Foncia().read_address(f"https://fr.foncia.com{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="Angers",
        postcode="49000",
        insee="49007",
        latitude=47.47,
        longitude=-0.55,
        price=187_300,
        condo_fees=1_380,
        living_area=63.4,
        rooms=3,
        bedrooms=2,
        bathrooms=2,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY, OutdoorSpace.TERRACE}),
        parking=True,
        storage_rooms=frozenset({StorageRoom.CELLAR}),
        floor=5,
        top_floor=True,
        lift=True,
        energy_class=EnergyClass.D,
        ghg_class=EnergyClass.E,
        heating=frozenset({Heating.GAS, Heating.COLLECTIVE}),
        year_built=1974,
        photo_count=2,
        seller=Seller.PROFESSIONAL,
    )
    assert draft.external_id == "00990001"
    assert draft.title == ""  # the site only has one made of the town, the rooms and the area
    assert draft.description.splitlines() == [
        "Appartement inventé pour les essais, avec l'ascenseur & la vue.",
        "Aucune annonce réelle ne lui ressemble.",
    ]
    assert f"{draft.published_at:%Y-%m-%d}" == "2026-09-02"
    assert draft.photos == (), "the site does not let them show elsewhere"
    assert "NEGOCIATEUR" not in repr(draft)


@pytest.mark.parametrize(
    ("garage", "box", "expected"),
    [
        ('"available":true,"number":2', '"available":true,"number":1', (3, None)),
        ('"available":true,"number":2', '"available":false,"number":1', (2, None)),
        ('"available":true', '"available":false', (None, True)),
        ('"available":true,"number":0', '"available":false', (None, True)),
        ('"available":true,"number":2', '"available":true', (None, True)),  # two, and how many?
        ('"available":false', '"available":false', (None, None)),
    ],
)
def test_garages_and_boxes_are_counted_together(garage, box, expected):
    known = read(
        FLAT,
        "flat.html",
        (data('"garage":{"available":true,"number":1}'), data(f'"garage":{{{garage}}}')),
        (data('"parking":{"available":true,"label":"Oui"}'), data(f'"box":{{{box}}}')),
    ).known
    assert (known.parking_spaces, known.parking) == expected


def test_an_attic_is_a_storage_room():
    change = (data('"cave"'), data('"grenier"'))
    assert read(FLAT, "flat.html", change).known.storage_rooms == {StorageRoom.ATTIC}


def test_a_home_sold_with_its_tenant_says_so():
    known = read(HOUSE, "house.html").known
    assert known.sale_forms == {SaleForm.TENANTED}
    assert (known.living_area, known.land_area, known.pool) == (104, 520, True)


def test_a_no_written_by_the_site_is_not_believed():
    known = read(HOUSE, "house.html").known
    unsaid = ("garden", "lift", "outdoor_spaces", "parking_spaces", "storage_rooms", "heating")
    assert [getattr(known, name) for name in unsaid] == [None] * len(unsaid)


@pytest.mark.parametrize(("box", "expected"), [("true", False), ("false", None)])
def test_a_house_that_shares_a_wall_is_told(box, expected):
    change = (data('"piscine"'), data(f'"mitoyennete":{box},"piscine"'))
    assert read(HOUSE, "house.html", change).known.detached is expected


def test_the_area_of_a_plot_is_not_one_to_live_in():
    known = read(PLOT, "plot.html").known
    assert (known.land_area, known.living_area) == (845, None)
    assert (known.energy_class, known.ghg_class) == (None, None)


def test_the_price_is_the_one_on_the_screen():
    assert read(FLAT, "flat.html", ("187\u202f300", "190\u202f000")).known.price == 190_000


@pytest.mark.parametrize("shown", ["Nous consulter", "0\u00a0€"])
def test_a_price_on_request_is_left_out(shown):
    assert read(FLAT, "flat.html", ("187\u202f300\u00a0€", shown)).known.price is None


@pytest.mark.parametrize(
    ("floor", "floors", "expected"),
    [(0, 4, (0, False)), (4, 4, (4, True)), (2, 0, (2, None)), (6, 5, (6, None))],
)
def test_the_top_floor_needs_the_number_of_floors(floor, floors, expected):
    known = read(
        FLAT,
        "flat.html",
        (data('"etage":{"number":5}'), data(f'"etage":{{"number":{floor}}}')),
        (data('"nbEtage":5'), data(f'"nbEtage":{floors}')),
    ).known
    assert (known.floor, known.top_floor) == expected


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        (data('"status":"active"'), data('"status":"sold"')),
        ("<title>Bien à vendre - Angers", "<title>Foncia - Bien indisponible"),
    ],
)
def test_a_home_that_can_no_longer_be_bought_is_gone(change):
    """But not « sold »: during an outage, or with a new word for « active », all would be."""
    with pytest.raises(PageGoneError) as caught:
        read(FLAT, "flat.html", change)
    assert not isinstance(caught.value, SoldError)


def test_a_listing_taken_down_leads_elsewhere():
    with pytest.raises(PageGoneError):
        read(f"{SITE}angers-49000", "flat.html")


@pytest.mark.parametrize(
    "change",
    [
        ('id="seo-annonce-structured-data"', 'id="later"'),
        ('"@context"', 'oops "@context"'),
        ('"address": {', '"address": 7, "x": {'),
    ],
)
def test_a_page_without_its_data_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        read(FLAT, "flat.html", change)


@pytest.mark.parametrize(
    "change",
    [
        ('id="serverApp-state"', 'id="later"'),
        ('type="application/json">{', 'type="application/json">oops{'),
        ("transaction/00990001.&q;", "transaction/later.&q;"),
        (data('"reference":"00990001"'), data('"reference":"00990009"')),  # another home
    ],
)
def test_the_essential_is_read_without_the_record_of_the_page(change, caplog):
    known = read(FLAT, "flat.html", change).known
    assert (known.price, known.living_area, known.rooms, known.city) == (187_300, 63.4, 3, "Angers")
    assert (known.floor, known.year_built) == (5, 1974)
    assert (known.lift, known.bedrooms, known.sale_forms) == (None, None, None)
    assert "says less than usual" in caplog.text


@pytest.mark.parametrize(
    "change",
    [
        (data('"caracteristiques":{'), data('"caracteristiques":7,"x":{')),
        (data('"surface":{'), data('"surface":[],"x":{')),
        (data('"mediasCDN":['), data('"mediasCDN":7,"x":[')),
        (data('"copro":{'), data('"copro":null,"x":{')),
        (data('"locality":{'), data('"locality":[],"x":{')),
        (data('"chargesMensuelles":115'), data('"chargesMensuelles":"?"')),
        ('<p class="price-value', '<p class="later'),
    ],
)
def test_data_of_another_shape_is_left_out(change):
    assert read(FLAT, "flat.html", change).known.price == 187_300
