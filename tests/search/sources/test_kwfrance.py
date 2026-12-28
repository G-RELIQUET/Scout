"""KW France, on invented pages that have the bones of the real ones."""

import asyncio
import json
from base64 import b64encode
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
    Orientation,
    Origin,
    OutdoorSpace,
    SaleForm,
    Seller,
    StorageRoom,
    Transaction,
    View,
    merge,
)
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Page, Target
from scout.search.sources.kwfrance import KwFrance

PAGES = Path(__file__).parents[2] / "fixtures" / "kwfrance"
SITE = "https://www.kwfrance.com"
FLAT = f"{SITE}/fr/vente/appartement-t3-3-pieces-angers-49000,VA99001"
HOUSE = f"{SITE}/fr/vente/maison-mitoyenne-1-cote-5-pieces-saint-nazaire-44600,VM99001"
PLOT = f"{SITE}/fr/vente/terrain-constructible-650-00-m2-guerande-44350,VT99001"
BUILDING = f"{SITE}/fr/vente/immeuble-257-50-m2-nantes-44000,VI99001"
NAMES = {FLAT: "flat", HOUSE: "house", PLOT: "plot", BUILDING: "building"}


def data_of(url: str) -> dict[str, Any]:
    """What the invented page hands to its own scripts, in clear."""
    return json.loads((PAGES / f"{NAMES[url]}.json").read_text(encoding="utf-8"))


def served(url: str, data: Any) -> str:
    """The invented page with this data, in base64 as the site sends it."""
    name = NAMES[url]
    body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
    page = (PAGES / f"{name}.html").read_text(encoding="utf-8")
    assert f'"{name}.json"' in page
    return page.replace(f"{name}.json", b64encode(body).decode())


def read(url: str, **fields: Any) -> ListingDraft:
    """The invented page, once the agent filled some fields in another way."""
    data = data_of(url)
    data["prodId"][url.rpartition(",")[2]] |= fields
    return KwFrance().read_page(Page(url, served(url, data)))


# --- The list -------------------------------------------------------------------


def test_a_survey_counts_every_home_for_sale_and_keeps_those_of_the_target():
    class Door:
        async def file(self, url: str) -> bytes:
            assert url == f"{SITE}/sitemap.xml"
            return (PAGES / "sitemap.xml").read_bytes()

    houses_in_saint_nazaire = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44184"})),))
    target = Target(houses_in_saint_nazaire, load_towns())
    found = asyncio.run(KwFrance().discover(target, Door()))
    assert [lead.external_id for lead in found.leads] == ["VM99001", "GM99001"]
    # Five have the number 99001: its letters are part of a reference. One doesn't say where it is.
    assert (found.listed, found.unplaced) == (6, 1)


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("end", "kind", "city", "postcode"),
    [
        ("maison-5-pieces-le-mans-72000,VM1", Kind.HOUSE, "le mans", "72000"),
        ("appartement-t2-2-pieces-l-isle-adam-95290,VA2", Kind.APARTMENT, "l isle adam", "95290"),
        ("terrain-agricole-900-00-m2-angers-49100,VT3", Kind.LAND, "angers", "49100"),
        ("immeuble-90-m2-paris-75009,VI4", Kind.BUILDING, "paris", "75009"),
        ("appartement-2-pieces-monaco,VA5", Kind.APARTMENT, "monaco", None),
        # Some say nothing but a reference, whose second letter is the kind.
        (",VM6", Kind.HOUSE, None, None),
        (",VA7", Kind.APARTMENT, None, None),
        (",VT8", Kind.LAND, None, None),
        (",VI9", Kind.BUILDING, None, None),
        # When the agent corrects the kind, the reference stays.
        ("appartement-4-pieces-angers-49000,VM10", Kind.APARTMENT, "angers", "49000"),
    ],
)
def test_an_address_says_what_is_for_sale_and_where(end, kind, city, postcode):
    draft = KwFrance().read_address(f"{SITE}/vente/{end}")
    known = draft.known
    assert (draft.source, draft.external_id) == ("kwfrance", end.partition(",")[2])
    assert (known.kind, known.city, known.postcode) == (kind, city, postcode)
    assert known.transaction is Transaction.SALE
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


@pytest.mark.parametrize(
    ("start", "name", "expected"),
    [
        ("appartement-3-pieces", "rooms", 3),
        ("appartement-studio-1-piece", "rooms", 1),
        ("appartement-t4-5-4-pieces", "rooms", 4),
        ("immeuble-257-50-m2", "living_area", 257.5),
        ("immeuble-90-m2", "living_area", 90),
        ("immeuble-90-m2", "land_area", None),
        ("terrain-constructible-12345-00-m2", "land_area", 12_345),
        ("terrain-650-m2", "living_area", None),
        ("maison-mitoyenne-2-cotes-5-pieces", "detached", False),
        ("maison-individuelle-5-pieces", "detached", True),
        ("maison-ancienne-5-pieces", "detached", None),
        ("maison-plain-pied-4-pieces", "single_level", True),
        ("maison-ancienne-5-pieces", "single_level", None),
        ("maison-ancienne-5-pieces", "sale_forms", None),
    ],
)
def test_an_address_says_more_about_the_home(start, name, expected):
    reference = f"V{start[0].upper()}1"
    known = KwFrance().read_address(f"{SITE}/vente/{start}-angers-49000,{reference}").known
    assert getattr(known, name) == expected
    assert (known.city, known.postcode) == ("angers", "49000")


def test_the_address_kept_is_where_the_page_is():
    listed = KwFrance().read_address(FLAT.replace("/fr/", "/"))
    assert listed.url == FLAT
    assert KwFrance().read_address(FLAT) == KwFrance().read_address(f"{FLAT}/") == listed


def test_a_life_annuity_is_known_from_its_address():
    draft = KwFrance().read_address(f"{SITE}/viager/maison-4-pieces-angers-49000,GM1")
    assert (draft.external_id, draft.known.kind) == ("GM1", Kind.HOUSE)
    assert draft.known.sale_forms == {SaleForm.LIFE_ANNUITY}
    assert draft.url == f"{SITE}/fr/viager/maison-4-pieces-angers-49000,GM1"


@pytest.mark.parametrize(
    "path",
    [
        "/location/maison-4-pieces-angers-49000,LM1",
        "/vente/stationnement-garage-angers-49000,VS1",
        "/vente/immobilier-pro-bureaux-angers-49000,VP1",
        "/vente/fonds-de-commerce-restaurant-bar-angers-49000,VF1",
        "/vente/droit-au-bail-local-commercial-angers-49000,VB1",
        "/vente/,VS1",
        "/vente/maison",  # the homes of a kind, then those of a town
        "/fr/vente/maison/angers/49000",
        "/vente/maison/angers,VM1",
        "/vente/maison?ville=angers,VM1",
        "/vente/maison-4-pieces\n-angers-49000,VM1",
        "/vente/maison-4-pieces-angers-49000,VM1/photos",
        "/en/sale/house,VM1",
        "/conseiller/camille-exemple,9901",
        "/vendu",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert KwFrance().read_address(f"{SITE}{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT)
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        condition=Condition.GOOD,
        city="Angers",
        postcode="49000",
        latitude=47.47,  # hidden half a kilometre around
        longitude=-0.55,
        price=217_500,
        condo_fees=1_380,
        living_area=68.45,  # search engines are told 68
        rooms=3,
        bedrooms=2,
        bathrooms=2,
        garden=False,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY}),
        pool=False,
        orientations=frozenset({Orientation.SOUTH, Orientation.WEST}),
        views=frozenset({View.OPEN}),
        parking_spaces=2,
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
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}
    assert (draft.external_id, draft.url) == ("VA99001", FLAT)
    assert draft.title == "Dernier étage avec balcon & box"
    assert f"{draft.published_at:%Y-%m-%d %H:%M}" == "2026-11-05 08:00"
    photos = [photo.rsplit("/", 1)[1] for photo in draft.photos]
    assert photos == ["VA99001_3_original.jpg", "VA99001_1_original.jpg"]


def test_a_house_is_read_whole():
    draft = read(HOUSE)
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        detached=False,
        condition=Condition.MAJOR_WORKS,
        city="Saint-Nazaire",
        postcode="44600",
        price=318_000,
        living_area=112.75,
        land_area=420,
        rooms=5,
        bedrooms=4,
        bathrooms=2,
        single_level=True,
        garden=True,
        garden_area=280,
        outdoor_spaces=frozenset({OutdoorSpace.TERRACE}),
        pool=True,
        views=frozenset({View.OPEN}),
        parking_spaces=1,
        heating=frozenset({Heating.HEAT_PUMP}),
        year_built=1968,
        seller=Seller.PROFESSIONAL,
    )
    assert draft.title == ""  # nobody typed one: « Maison 5 pièces à… » is the site's own


def test_a_plot_is_read_whole():
    draft = read(PLOT)
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="Guérande",
        postcode="44350",
        latitude=47.3281,
        longitude=-2.4297,
        price=98_000,
        land_area=650,  # the site repeats it as an area to live in
        views=frozenset({View.OPEN}),
        seller=Seller.PROFESSIONAL,
    )
    assert draft.title == "Terrain plat, à dix minutes des plages"


def test_a_building_is_read_whole():
    assert read(BUILDING).known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.BUILDING,
        condition=Condition.GOOD,
        city="Nantes",
        postcode="44000",
        # hidden six kilometres around: its town says as much
        price=742_000,
        living_area=257.5,
        land_area=180,
        parking_spaces=4,
        lift=False,
        energy_class=EnergyClass.E,
        ghg_class=EnergyClass.C,
        heating=frozenset({Heating.ELECTRIC}),
        year_built=1905,
        seller=Seller.PROFESSIONAL,
    )


def test_the_description_is_the_whole_one():
    assert read(FLAT).description.splitlines() == [
        "Au quatrième et dernier étage, cet appartement s’ouvre sur un parc.",
        "",
        "Copropriété de 24 lots.",
        "Camille Exemple, 06 39 98 12 34, camille@kw.example",
    ]


def test_what_the_address_says_of_a_house_is_said_again_by_its_page():
    address = HOUSE.replace("mitoyenne-1-cote", "plain-pied").replace("/vente/", "/viager/")
    data = data_of(HOUSE)
    data["prodId"]["VM99001"]["storey"] = 0
    known = KwFrance().read_page(Page(address, served(HOUSE, data))).known
    assert (known.single_level, known.detached) == (True, None)
    assert known.sale_forms == {SaleForm.LIFE_ANNUITY}


@pytest.mark.parametrize("name", ["garden", "pool", "lift"])
@pytest.mark.parametrize(("answer", "expected"), [(1, True), (2, False), (0, None), ("", None)])
def test_a_question_left_without_an_answer_is_not_a_no(name, answer, expected):
    assert getattr(read(HOUSE, **{name: answer}).known, name) is expected


def test_the_absence_of_a_cellar_or_an_attic_is_not_stated():
    """Agents also answer « Non » for homes whose description has one."""
    assert read(FLAT, cave=2, attic=2).known.storage_rooms is None


@pytest.mark.parametrize(
    ("floor", "floors", "expected"),
    [
        (4, 4, (4, True)),
        (2, 4, (2, False)),
        (2, 0, (2, None)),
        (5, 4, (5, None)),
        (0, 4, (0, False)),
        (0, 0, (None, None)),  # fields that nobody filled in
        (-1, 4, (-1, None)),
    ],
)
def test_the_top_floor_needs_the_number_of_floors(floor, floors, expected):
    known = read(FLAT, floor=floor, floors=floors).known
    assert (known.floor, known.top_floor) == expected


def test_a_house_is_on_no_floor():
    known = read(HOUSE, floor=0, floors=2).known
    assert (known.floor, known.top_floor) == (None, None)


@pytest.mark.parametrize(
    ("storey", "expected"),
    [
        (1, True),  # « plain-pied »
        (3, True),  # « semi-plain-pied »: with a bedroom on the ground floor
        (2, None),  # « non », that agents also answer for a house that has such a bedroom
        (0, None),
    ],
)
def test_a_house_may_have_everything_on_the_ground_floor(storey, expected):
    assert read(HOUSE, storey=storey).known.single_level is expected


@pytest.mark.parametrize(
    ("works", "expected"),
    [
        (1, Condition.GOOD),
        (6, Condition.GOOD),
        (4, Condition.MAJOR_WORKS),
        (7, Condition.MAJOR_WORKS),
        (99, None),
        (0, None),
    ],
)
def test_the_condition_is_a_number_that_the_page_never_explains(works, expected):
    assert read(FLAT, works=works).known.condition is expected


@pytest.mark.parametrize(
    ("heat", "heat_type", "expected"),
    [
        ([1], 1, {Heating.ELECTRIC}),
        ([2], 1, {Heating.GAS}),
        ([5, 1], 1, {Heating.WOOD, Heating.ELECTRIC}),
        ([8, 1], 0, {Heating.HEAT_PUMP}),
        ([], 2, {Heating.COLLECTIVE}),
        ([9], 1, None),  # an air conditioner may only cool
        ([], 0, None),
    ],
)
def test_the_heating_is_a_list_of_numbers(heat, heat_type, expected):
    assert read(FLAT, heat=heat, heat_type=heat_type).known.heating == expected


@pytest.mark.parametrize(
    ("balconies", "balcony_area", "terrace_area", "expected"),
    [
        (2, 0, 0, {OutdoorSpace.BALCONY}),
        (0, 3.5, 0, {OutdoorSpace.BALCONY}),
        (0, 0, 12, {OutdoorSpace.TERRACE}),
        (0, 0, 0, None),
    ],
)
def test_a_balcony_has_a_number_or_an_area(balconies, balcony_area, terrace_area, expected):
    draft = read(FLAT, balcony=balconies, balcony2=balcony_area, terrasse2=terrace_area)
    assert draft.known.outdoor_spaces == expected


def test_what_the_agent_left_empty_is_not_stated():
    fields = ("rooms2", "sdb", "sde", "park_int", "park_ext", "exposition", "view", "year")
    known = read(FLAT, **dict.fromkeys(fields, 0)).known
    empty = ("bedrooms", "bathrooms", "parking_spaces", "orientations", "views", "year_built")
    assert [getattr(known, name) for name in empty] == [None] * 6


def test_a_number_may_come_as_a_text():
    fields = {"exposition": "06", "view": "3", "floor": "4", "lift": "1", "surface": "68.45"}
    assert read(FLAT, **fields).known == read(FLAT).known


def test_a_view_that_no_criterion_asks_for_is_left_out():
    assert read(FLAT, view=1).known.views is None  # the sea


@pytest.mark.parametrize("sentence", ["DPE en cours.", "Non soumis au DPE.", ""])
def test_the_energy_classes_and_the_costs_of_a_year_come_from_the_legal_notice(sentence):
    known = read(FLAT, legal={"fr": f"Honoraires à la charge du vendeur. {sentence}"}).known
    assert (known.energy_class, known.ghg_class) == (None, None)
    assert known.condo_fees is None  # « charges » is still there: of a month, or of a quarter


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize("flag", [24, 1000, 1001])  # under offer, under contract, sold
def test_a_home_that_can_no_longer_be_bought_is_gone(flag):
    with pytest.raises(SoldError):
        read(FLAT, promo=flag)


@pytest.mark.parametrize("flag", [0, 15, 1002, 555])  # none, a lower price, let, unknown
def test_no_other_flag_takes_a_home_off_the_market(flag):
    assert read(FLAT, promo=flag).known.price == 217_500


def test_a_flag_that_the_page_keeps_to_itself_is_no_announcement():
    """It shows the first one only. An agent may have forgotten the others."""
    assert read(FLAT, promo=23, promo_list='["23","24"]').known.price == 217_500


def test_a_listing_taken_down_leads_elsewhere():
    page = Page(f"{SITE}/fr/vente/appartement/angers/49000", served(FLAT, data_of(FLAT)))
    with pytest.raises(PageGoneError):
        KwFrance().read_page(page)


def test_a_page_without_its_structured_data_is_a_change_of_the_site():
    text = served(FLAT, data_of(FLAT)).replace('"@type":"Product"', '"@type":"Thing"')
    with pytest.raises(SiteChangedError):
        KwFrance().read_page(Page(FLAT, text))


WITHOUT_RECORD = {
    "no data": served(FLAT, {}),
    "data of another shape": served(FLAT, ["prodId"]),
    "records in a list": served(FLAT, {"prodId": [data_of(FLAT)["prodId"]["VA99001"]]}),
    "only others like it": served(FLAT, {"prodId": {"VA99002": {"prod_ref": "VA99002"}}}),
    "an empty record": served(FLAT, {"prodId": {"VA99001": {}}}),
    "a record of another shape": served(FLAT, {"prodId": {"VA99001": ["VA99001", 217_500]}}),
    "cut short": served(FLAT, json.dumps(data_of(FLAT)).encode()[:-9]),
    "not text": served(FLAT, b"\xff\xfe\xfd"),
    "without an end": served(FLAT, b"[" * 100_000),
    "not base64": served(FLAT, data_of(FLAT)).replace('b64_to_utf8("', 'b64_to_utf8("A'),
    "under another name": served(FLAT, data_of(FLAT)).replace("_TEMPLATE_DATA", "_DATA"),
}


@pytest.mark.parametrize("text", WITHOUT_RECORD.values(), ids=WITHOUT_RECORD)
def test_the_essential_is_read_without_the_record_of_the_page(text, caplog):
    draft = KwFrance().read_page(Page(FLAT, text))
    known = draft.known
    assert (known.price, known.living_area, known.rooms) == (217_500, 68, 3)
    assert (known.city, known.postcode) == ("Angers", "49000")
    assert (known.lift, known.floor, known.latitude, known.energy_class) == (None,) * 4
    assert [photo.rsplit("/", 1)[1] for photo in draft.photos] == ["VA99001_3_original.jpg"]
    assert "says less than usual" in caplog.text


def test_a_plot_without_its_record_keeps_what_its_address_says(caplog):
    page = KwFrance().read_page(Page(PLOT, served(PLOT, {})))
    known = merge([*KwFrance().read_address(PLOT).facts, *page.facts])  # as the database does
    assert (known.price, known.land_area, known.living_area) == (98_000, 650, None)
    assert (known.city, known.postcode) == ("guerande", "44350")
    assert "says less than usual" in caplog.text


def test_a_home_without_a_photo_has_none():
    assert read(FLAT, photos=[]).photos == ()  # what search engines get then is not known


def test_a_whole_page_leaves_nothing_in_the_log(caplog):
    read(FLAT)
    assert caplog.text == ""


@pytest.mark.parametrize(
    ("fields", "name"),
    [
        ({"legal": 7}, "energy_class"),
        ({"legal": {"fr": ["Classe énergie C"]}}, "energy_class"),
        ({"geoloc": [47.4736, -0.5542]}, "latitude"),
        ({"heat": 2, "heat_type": "gaz"}, "heating"),
        ({"heat": [[2], {"a": 1}, None, True], "heat_type": None}, "heating"),
        ({"floor": {"a": 4}}, "floor"),
        ({"floors": [4]}, "top_floor"),
        ({"exposition": {"a": 6}}, "orientations"),
        ({"view": "Dégagée"}, "views"),
        ({"works": True}, "condition"),
        ({"lift": "Oui"}, "lift"),
        ({"rooms2": "2 à 3"}, "bedrooms"),
        ({"park_int": "un", "park_ext": []}, "parking_spaces"),
        ({"cp": 49000}, "postcode"),
        ({"city": ["Angers"]}, "city"),
    ],
)
def test_a_field_of_another_shape_is_left_out(fields, name):
    known = read(FLAT, **fields).known
    assert getattr(known, name) is None
    assert (known.price, known.living_area) == (217_500, 68.45)


@pytest.mark.parametrize(
    ("hidden", "position"),
    [
        ({"accurate": True}, (47.4736, -0.5542)),
        ({}, (47.4736, -0.5542)),
        ({"approx": True, "radius": 1}, (47.47, -0.55)),
        ({"approx": True, "radius": "0.5"}, (47.47, -0.55)),
        ({"approx": True, "radius": 1.5}, (None, None)),
        ({"approx": True, "radius": "6"}, (None, None)),
        ({"approx": True, "radius": None}, (None, None)),
        ({"approx": True, "radius": "nan"}, (None, None)),
        ({"approx": True}, (None, None)),
        ({"approx": True, "radius": 1, "latitude": ""}, (None, None)),
        # The rest of the listing must not be lost for a figure of 400 digits.
        ({"approx": True, "radius": 10**400}, (None, None)),
        ({"approx": True, "radius": 1, "latitude": 10**400}, (None, None)),
        ({"approx": True, "radius": 1, "longitude": 10**400}, (None, None)),
        ({"latitude": 10**400}, (None, None)),
    ],
)
def test_a_position_that_its_agency_hides_is_worth_a_kilometre_or_nothing(hidden, position):
    where = {"latitude": "47.473600", "longitude": "-0.554200"} | hidden
    known = read(FLAT, geoloc=where).known
    assert (known.latitude, known.longitude) == position


def test_texts_and_photos_of_another_shape_are_left_out():
    draft = read(FLAT, title="Dernier étage", details=["Au quatrième"], photos=[None, 7, {}])
    assert (draft.title, draft.description, draft.photos) == ("", "", ())


@pytest.mark.parametrize("words", [None, [], {"exposition": [], "view": 3}, {"view": {"3": "x"}}])
def test_the_words_for_each_choice_may_go(words):
    page = Page(FLAT, served(FLAT, data_of(FLAT) | {"type": words}))
    known = KwFrance().read_page(page).known
    assert (known.orientations, known.views, known.lift) == (None, None, True)


@pytest.mark.parametrize(
    "seconds",
    [
        0,
        4_000_000_000,
        1_793_865_600_000,
        -1e18,
        1e300,
        "hier",
        None,
    ],  # the third counts thousandths
)
def test_a_date_that_cannot_be_is_left_out(seconds):
    assert read(FLAT, time_online=seconds).published_at is None
