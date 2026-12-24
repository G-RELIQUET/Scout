"""IAD, on invented pages that have the bones of the real ones."""

import asyncio
import json
import re
from pathlib import Path
from typing import Any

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
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Page, Target
from scout.search.sources.iad import Iad, _class, _typed, _word, unflatten

PAGES = Path(__file__).parents[2] / "fixtures" / "iad"
FLAT = "https://www.iadfrance.fr/annonce/appartement-vente-3-pieces-angers-68m2/r9900001"
DATA = re.compile(r'(id="__NUXT_DATA__">)(.*?)(</script>)', re.S)


def read(url: str = FLAT, *changes: tuple[str, str], **record: Any) -> ListingDraft:
    """The invented flat, once changed the way a site could.

    ``changes`` rewrite the page, ``record`` the fields of the listing in its data.
    """
    text = (PAGES / "flat.html").read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    if record:
        found = DATA.search(text)
        values = json.loads(found[2])
        fields = next(v for v in values if isinstance(v, dict) and "isContractSigned" in v)
        for name, value in record.items():
            fields[name] = _add(value, values)
        text = text[: found.start(2)] + json.dumps(values) + text[found.end(2) :]
    return Iad().read_page(Page(url, text))


def _add(value: Any, values: list[Any]) -> int:
    """Write a value the way Nuxt does, and give its rank."""
    rank = len(values)
    values.append(value)
    if isinstance(value, dict):
        values[rank] = {key: _add(item, values) for key, item in value.items()}
    elif isinstance(value, list):
        values[rank] = [_add(item, values) for item in value]
    return rank


def features(*texts: str) -> list[dict[str, str]]:
    return [{"text": text} for text in texts]


# --- The list -------------------------------------------------------------------


def test_a_survey_reads_the_four_lists_and_leaves_rentals_aside():
    asked = []

    class Door:
        async def file(self, url: str) -> bytes:
            asked.append(url)
            return (PAGES / "sitemap.xml").read_bytes()

    houses_in_saint_nazaire = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44184"})),))
    found = asyncio.run(Iad().discover(Target(houses_in_saint_nazaire, load_towns()), Door()))
    assert [lead.external_id for lead in found.leads] == ["9900004"]
    assert (found.listed, found.unplaced) == (2, 0)
    assert len(asked) == len({*asked}) == 4


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "kind", "city", "rooms", "living", "land", "reference"),
    [
        ("maison-vente-5-pieces-le-mans-112m2/r9900002", Kind.HOUSE, "le mans", 5, 112, None, None),
        ("appartement-vente-1-piece-paris-19m2/r1-5", Kind.APARTMENT, "paris", 1, 19, None, "1-5"),
        ("appartement-vente-3-pieces-melun/r3/", Kind.APARTMENT, "melun", 3, None, None, "3"),
        ("terrain-vente-guerande-640m2/r4", Kind.LAND, "guerande", None, None, 640, "4"),
        ("immeuble-vente-angers-290m2/r5", Kind.BUILDING, "angers", None, 290, None, "5"),
        ("immeuble-vente-saint-lo/r6", Kind.BUILDING, "saint lo", None, None, None, "6"),
    ],
)
def test_an_address_says_what_is_for_sale_and_where(
    path, kind, city, rooms, living, land, reference
):
    url = f"https://www.iadfrance.fr/annonce/{path}"
    draft = Iad().read_address(url)
    known = draft.known
    assert (draft.source, draft.url) == ("iad", url)
    assert draft.external_id == (reference or "9900002")
    assert (known.kind, known.city, known.rooms) == (kind, city, rooms)
    assert (known.living_area, known.land_area, known.postcode) == (living, land, None)
    assert known.transaction is Transaction.SALE
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


def test_a_postcode_before_the_town_is_not_part_of_its_name():
    url = "https://www.iadfrance.fr/annonce/maison-vente-4-pieces-44860-saint-aignan-90m2/r7"
    known = Iad().read_address(url).known
    assert (known.city, known.postcode) == ("saint aignan", "44860")


@pytest.mark.parametrize(
    "path",
    [
        "/annonce/maison-location-3-pieces-angers-60m2/r9900005",
        "/annonce/local-commercial-vente-angers-46m2/r9900006",
        "/annonce/parking-vente-angers/r9900007",
        "/annonce/maison-vente-3-pieces-angers-60m2",
        "/en/ad/housevilla-sale-6-rooms-nantes-119m2/r9900008",
        "/annonces/pg-nantes_44/vente/maison",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert Iad().read_address(f"https://www.iadfrance.fr{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read()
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
        bathrooms=3,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY, OutdoorSpace.TERRACE}),
        parking_spaces=1,
        storage_rooms=frozenset({StorageRoom.CELLAR}),
        floor=4,
        lift=True,
        energy_class=EnergyClass.F,
        ghg_class=EnergyClass.B,
        heating=frozenset({Heating.GAS, Heating.COLLECTIVE}),
        year_built=1972,
        seller=Seller.PROFESSIONAL,
    )
    assert draft.external_id == "9900001"
    assert draft.title == "Appartement"  # without the town, which has its own place
    assert f"{draft.published_at:%Y-%m-%d}" == "2026-11-05"
    assert draft.photos == (
        "https://images.iadfrance.fr/property/invented/a.jpg?format=auto&width=1170",
        "https://images.iadfrance.fr/property/invented/b.jpg?format=auto&width=1170",
    )
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}


def test_the_description_is_the_whole_one():
    description = read().description
    assert description.startswith("Au quatrième étage d'une petite résidence, cet appartement")
    assert description.endswith("Copropriété de 24 lots.")


def test_the_other_listings_of_the_page_are_not_this_one():
    assert read().known.price == 215_000  # one of the « similar items » is signed, and cheaper


def test_a_suffixed_reference_finds_its_listing():
    draft = read(f"{FLAT}-5")
    assert (draft.external_id, draft.known.lift) == ("9900001-5", True)


def test_the_area_of_a_plot_is_not_one_to_live_in():
    url = "https://www.iadfrance.fr/annonce/terrain-vente-angers-640m2/r9900001"
    known = read(url, surfaceList=[{"type": "plot-area", "value": 640}], roomsCount=0).known
    assert (known.land_area, known.living_area) == (640, None)


def test_a_building_only_has_its_gross_area():
    url = "https://www.iadfrance.fr/annonce/immeuble-vente-angers-146m2/r9900001"
    known = read(url, surfaceList=[{"type": "gross-area", "value": 146}]).known
    assert (known.living_area, known.land_area) == (146, None)


def test_a_house_has_both_areas_and_a_garden():
    url = "https://www.iadfrance.fr/annonce/maison-vente-3-pieces-angers-68m2/r9900001"
    areas = [{"type": "living-area", "value": 90}, {"type": "plot-area", "value": 300}]
    known = read(
        url,
        surfaceList=areas,
        mainFeatures=features("Jardin", "Piscine", "Garage", "2 parkings", "Sous-sol", "Grenier"),
        secondaryFeatures=[{"type": "joint-ownership-side", "text": "Maison mitoyenne"}],
    ).known
    assert known.detached is False
    assert (known.living_area, known.land_area) == (90, 300)
    assert (known.garden, known.pool, known.parking_spaces) == (True, True, 3)
    assert known.storage_rooms == {StorageRoom.BASEMENT, StorageRoom.ATTIC}


def test_what_the_page_does_not_say_is_not_stated():
    known = read(
        mainFeatures=features("Jardin d'hiver", "Cheminée"),
        secondaryFeatures=[{"type": "heating-individual", "text": "Chauffage individuel"}],
        bedroomsCount=0,
        coOwnership={},
        constructionYear=None,
        epcGes={"epc": {"status": "unavailable", "class": "A"}, "ges": {}},
        location={"place": "Angers", "postcode": "49000"},
    ).known
    assert known.bedrooms == 2  # given to search engines too
    empty = ("bathrooms", "garden", "outdoor_spaces", "pool", "parking_spaces", "storage_rooms")
    others = ("floor", "lift", "heating", "condo_fees", "energy_class", "ghg_class", "latitude")
    assert [getattr(known, name) for name in ("detached", *empty, *others)] == [None] * 14


def test_no_bedroom_at_all_is_not_a_number():
    known = read(FLAT, ('"numberOfBedrooms":2', '"numberOfBedrooms":0'), bedroomsCount=0).known
    assert known.bedrooms is None


@pytest.mark.parametrize(
    ("label", "floor"), [("Rez-de-chaussée", 0), ("Étage : 1", 1), ("Étages", None)]
)
def test_the_floor_is_read_in_its_label(label, floor):
    said = [{"type": "floors-apartment-only", "text": label}]
    assert read(secondaryFeatures=said).known.floor == floor


@pytest.mark.parametrize(
    "location",
    [
        {"latitude": 46.12, "longitude": 5.46},  # another region, seen on the real site
        {"latitude": "47.47", "longitude": "-0.55"},
        {"latitude": 47.47},
    ],
)
def test_a_position_far_from_the_town_is_left_out(location):
    known = read(location={"place": "Angers", "postcode": "49000"} | location).known
    assert (known.city, known.latitude, known.longitude) == ("Angers", None, None)


# --- What may go wrong ----------------------------------------------------------


def test_a_home_under_contract_is_gone():
    with pytest.raises(SoldError):
        read(isContractSigned=True)


def test_the_label_of_another_home_hides_nothing():
    draft = read(FLAT, ("__NUXT_DATA__", "__LATER__"), ("Exclusivité", "Sous compromis"))
    assert draft.known.price == 215_000


def test_a_listing_taken_down_leads_elsewhere():
    with pytest.raises(PageGoneError):
        read("https://www.iadfrance.fr/annonces/pg-angers_49/vente/appartement")


def test_a_page_without_any_data_is_a_change_of_the_site():
    with pytest.raises(SiteChangedError):
        read(FLAT, ("__NUXT_DATA__", "__LATER__"), ("application/ld+json", "text/plain"))


@pytest.mark.parametrize(
    "change",
    [
        ("__NUXT_DATA__", "__LATER__"),
        ('id="__NUXT_DATA__">', 'id="__NUXT_DATA__">oops'),
        ('id="__NUXT_DATA__">', 'id="__NUXT_DATA__">7</script><script>'),
        ('"vue-query-state"', '"other-state"'),
        ('"9900001"', '"9900002"'),  # the data of another home
    ],
)
def test_the_essential_is_read_without_the_data_of_the_page(change, caplog):
    draft = read(FLAT, change)
    known = draft.known
    assert (known.price, known.living_area, known.rooms, known.bedrooms) == (215_000, 68, 3, 2)
    assert (known.city, known.postcode, known.year_built) == ("Angers", "49000", 1972)
    assert (known.lift, known.floor, known.latitude) == (None, None, None)
    assert draft.title == ""  # nor « Vente appartement à Angers »
    assert draft.description == ""  # never the one that is cut short
    assert "says less than usual" in caplog.text


def test_the_data_alone_is_enough():
    known = read(FLAT, ("application/ld+json", "text/plain")).known
    assert (known.price, known.living_area, known.rooms, known.city) == (215_000, 68, 3, "Angers")


def test_fields_of_another_shape_are_left_out():
    draft = read(
        prices=[],
        surfaceList={"a": 1},
        mainFeatures="Balcon",
        secondaryFeatures=[None, 7, {"type": 3, "text": 4}],
        media=None,
        location="Angers",
        coOwnership=[1],
        epcGes="F",
        title=12,
        description={"fr": "x"},
        firstPublishDate=5,
        roomsCount="?",
    )
    assert (draft.known.price, draft.known.city) == (215_000, "Angers")
    assert (draft.photos, draft.description, draft.published_at) == ((), "", None)


# --- The data of Nuxt -----------------------------------------------------------


def test_items_are_found_by_their_rank():
    values = [["ShallowReactive", 1], {"a": 2, "b": 4}, [3, 3], "x", ["Ref", 3]]
    assert unflatten(values) == {"a": ["x", "x"], "b": "x"}


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([], None),
        ({"a": 1}, None),
        ([{"a": 9, "b": -1, "c": "0", "d": True}], {"a": None, "b": None, "c": None, "d": None}),
        ([{"a": 0}], {"a": None}),  # a loop
        ([[1], [0]], [[None]]),
        ([["Date", "2026-01-01"]], None),
        ([["Reactive"]], None),
    ],
)
def test_what_leads_nowhere_is_nothing(values, expected):
    assert unflatten(values) == expected


def test_a_few_values_that_hold_each_other_do_not_fill_the_memory():
    """Two times the one before, sixty times: nothing to keep, but no text could hold it all."""
    laughs = json.dumps([[rank + 1, rank + 1] for rank in range(60)] + ["ha"])
    whole = unflatten(json.loads(laughs))
    known = read(
        propertyListingRef="9900001",
        secondaryFeatures=[{"type": "heating", "text": "Gaz"}],
    ).known
    assert known.heating == frozenset({Heating.GAS})
    assert _word(whole) == _word({"a": whole}) == _word(None) == ""
    assert _typed([{"type": whole, "text": "Gaz"}], "heating") == [None]
    assert _class({"epcGes": {"epc": {"status": whole, "class": "A"}}}, "epc") is None


def test_data_nested_without_end_is_read_as_no_data():
    deep = json.dumps([[rank + 1] for rank in range(100_000)] + [1])
    known = read(FLAT, ('id="__NUXT_DATA__">', f'id="__NUXT_DATA__">{deep}</script><x a="')).known
    assert (known.price, known.lift) == (215_000, None)
