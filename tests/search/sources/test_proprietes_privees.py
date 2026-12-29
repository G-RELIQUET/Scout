"""Propriétés-privées, on invented pages that have the bones of the real ones."""

import asyncio
import re
import threading
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from scout.core.errors import (
    NoHomeError,
    PageGoneError,
    SiteChangedError,
    SiteUnreachableError,
    SoldError,
    SourceError,
)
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
)
from scout.core.scope import Scope, Zone
from scout.search.sources import proprietes_privees
from scout.search.sources.base import Page, Survey, Target
from scout.search.sources.proprietes_privees import MAP, SITEMAP, ProprietesPrivees
from tests.patience import in_time

PAGES = Path(__file__).parents[2] / "fixtures" / "proprietes_privees"
HOME = "https://www.proprietes-privees.com"
FLAT, HOUSE, PLOT = "900001ABC", "900004ABC", "900003ABC"
NANTES, SAINT_NAZAIRE, GUERANDE, ANGERS = "44109", "44184", "44069", "49007"
EVERYWHERE = Scope(
    (Zone(ProprietesPrivees.info.kinds, frozenset({NANTES, SAINT_NAZAIRE, GUERANDE, ANGERS})),)
)


def changed(name: str, *changes: tuple[str, str]) -> str:
    """The invented file, once changed the way a site could."""
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return text


def read(reference: str, name: str, *changes: tuple[str, str]) -> ListingDraft:
    page = Page(f"{HOME}/annonces/{reference}", changed(name, *changes))
    return ProprietesPrivees().read_page(page)


class Door:
    """The two files of the site. One that is None doesn't come."""

    def __init__(self, page: str | None, sitemap: str | None) -> None:
        self.files = {MAP: page, SITEMAP: sitemap}
        self.asked: list[str] = []

    async def file(self, url: str) -> bytes:
        self.asked.append(url)
        if (body := self.files[url]) is None:
            raise SiteUnreachableError("Ce site ne répond pas.")
        return body.encode()


def survey(*changes: tuple[str, str], scope: Scope = EVERYWHERE, towns=None) -> Survey:
    door = Door(changed("map.html", *changes), changed("sitemap.xml"))
    return asyncio.run(ProprietesPrivees().discover(Target(scope, towns or load_towns()), door))


def lead(reference: str, *changes: tuple[str, str]) -> ListingDraft | None:
    """What the map says of a listing. None when Scout leaves it aside."""
    return next((one for one in survey(*changes).leads if one.external_id == reference), None)


# --- The list -------------------------------------------------------------------


def test_a_survey_keeps_what_the_target_wants_and_counts_what_is_for_sale():
    houses = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({SAINT_NAZAIRE})),))
    found = survey(scope=houses)
    # The most recent last, whatever the order of the map and of the references.
    assert [one.external_id for one in found.leads] == ["900005ABC", "900004ABC"]
    # Neither the shop, nor the house that has two pins. One home is in a town nobody knows.
    assert (found.listed, found.unplaced) == (6, 1)


def test_a_survey_asks_for_two_files_and_no_page():
    door = Door(changed("map.html"), changed("sitemap.xml"))
    asyncio.run(ProprietesPrivees().discover(Target(EVERYWHERE, load_towns()), door))
    assert door.asked == [MAP, SITEMAP]


def test_a_home_is_on_line_as_long_as_one_of_the_two_lists_has_it():
    """« 900005ABC » is only on the map, « 900008ABC » only in the site map."""
    assert survey().online == {f"90000{number}ABC" for number in range(1, 9)}


def test_the_map_says_the_essential_before_any_page_is_opened():
    flat = lead(FLAT)
    assert flat.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="ANGERS",
        postcode="49000",
        price=215_000,
        living_area=68,
        rooms=3,
        bedrooms=2,
    )
    assert {fact.origin for fact in flat.facts} == {Origin.ADDRESS}
    assert flat.url == f"{HOME}/annonces/{FLAT}"


def test_the_area_of_a_plot_on_the_map_is_not_one_to_live_in():
    assert lead(PLOT).known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="GUERANDE",
        postcode="44350",
        price=96_000,
        land_area=640,
    )


@pytest.mark.parametrize(
    ("name", "rooms", "bedrooms", "expected"),
    [
        ("Appartement", 1, 0, (1, 0)),  # a studio
        ("Appartement", 0, 0, (None, None)),
        ("Maison", 1, 4, (None, 4)),
        ("Maison", 1, 0, (None, None)),
        ("Immeuble", 8, 0, (8, None)),
        ("Terrain", 4, 3, (None, None)),
    ],
)
def test_rooms_that_nobody_counted_are_not_stated(name, rooms, bedrooms, expected):
    known = lead(
        HOUSE,
        ('type:"Maison",', f'type:"{name}",'),
        ("roomCount:5,bedroomCount:3", f"roomCount:{rooms},bedroomCount:{bedrooms}"),
    ).known
    assert (known.rooms, known.bedrooms) == expected


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (("id:900101,", ""), {}),
        (("salePrice:215000", "salePrice:0"), {"price": None}),
        (("salePrice:215000", "salePrice:g"), {"price": None}),
        (("roomCount:3", 'roomCount:"trois"'), {"rooms": None}),
        (('locationLabel:"ANGERS"', "locationLabel:7"), {"city": None}),
        (
            ('type:"Appartement",reference:"900001ABC"', 'type:7,reference:"900001ABC"'),
            {"kind": None, "living_area": None, "rooms": None, "bedrooms": None},
        ),
    ],
)
def test_a_pin_that_says_less_than_the_others_is_kept(change, expected):
    assert lead(FLAT, change).known == replace(lead(FLAT).known, **expected)


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Maison de village", Kind.HOUSE),
        ("Propriété Equestre", Kind.HOUSE),
        ("Longère", Kind.HOUSE),
        ("Château", Kind.HOUSE),
        ("Mas", Kind.HOUSE),
        ("Corps de ferme", Kind.HOUSE),
        ("Loft", Kind.APARTMENT),
        ("Terrain de loisirs", Kind.LAND),
        ("Etang", Kind.LAND),
        ("Immeuble", Kind.BUILDING),
        ("Domaine forestier", None),
        ("Masure", None),  # not a « mas »: a name that Scout has never met
    ],
)
def test_the_name_on_the_map_tells_the_kind(name, kind):
    """Without a kind when it may be anything: a doubt counts as a yes, and the page settles it."""
    found = lead(HOUSE, ('type:"Maison",', f'type:"{name}",'))
    assert found.known.kind is kind


@pytest.mark.parametrize(
    "name", ["Cession de bail", "Murs", "Local commercial", "Bureaux", "Parking / box", "Garage"]
)
def test_shops_and_garages_are_not_listings(name):
    shop = ('type:"Maison",', f'type:"{name}",')
    assert lead(HOUSE, shop) is None
    assert survey(shop).listed == 5


def test_a_town_is_looked_for_once_however_many_homes_it_has():
    asked = Counter()

    class Counted:
        def of(self, known: Facts):
            asked[known.city] += 1
            return load_towns().of(known)

    survey(towns=Counted())
    assert asked["SAINT-NAZAIRE"] == asked["ANGERS"] > 0  # two houses, and one flat


@pytest.mark.parametrize(
    ("name", "code", "city"),
    [
        ("Appartement", "44600", "SAINT-NAZAIRE"),
        ("Maison", "66570", "SAINT-NAZAIRE"),
        ("Terrain", "44350", "SAINT-MOLF"),
    ],
)
def test_homes_are_told_apart_by_their_kind_and_each_part_of_their_place(name, code, city):
    """The first home of the list differs from a wanted one by a single one of the three."""
    zones = ({Kind.HOUSE}, {SAINT_NAZAIRE}), ({Kind.LAND}, {GUERANDE})
    found = survey(
        ('type:"Maison de maître"', f'type:"{name}"'),
        (
            '900095a.jpg",locationCode:i,locationLabel:j',
            f'900095a.jpg",locationCode:"{code}",locationLabel:"{city}"',
        ),
        scope=Scope(tuple(Zone(frozenset(kinds), frozenset(towns)) for kinds, towns in zones)),
    )
    assert [one.external_id for one in found.leads] == [PLOT, HOUSE]


def test_the_loop_goes_on_beating_while_the_map_is_read(monkeypatch):
    threads = set()

    class Watched(proprietes_privees.NuxtScript):
        def __init__(self, page: str) -> None:
            threads.add(threading.get_ident())
            super().__init__(page)

    monkeypatch.setattr(proprietes_privees, "NuxtScript", Watched)
    survey()
    assert threads
    assert threading.get_ident() not in threads


def test_what_an_agent_writes_is_not_a_pin():
    text = r"properties:{reference:\"900099ABC\",id:1} et properties:{"
    found = survey(("Studio inventé", text))
    assert (found.listed, "900099ABC" in found.online) == (6, False)


@pytest.mark.parametrize("before", ["Studio inventé", 'www.proprietes-privees.com"'])
def test_a_text_written_to_waste_time_does_not(before):
    """The second one is never closed: the quote at its end is lost."""
    start = time.process_time()
    assert survey((before, r"properties:{\"" * 20_000)).listed == 6
    in_time(time.process_time() - start, 10)


@pytest.mark.parametrize(
    "change",
    [
        ("window.__NUXT__=", "window.__DATA__="),
        ("properties:{", "details:{"),
        ("properties:{id:90010", "details:{id:90010"),  # a single home is left
        ("locationCode:i", "location:{code:i}"),  # pins of another shape
        ("roomCount:5", "roomCount:count(5)"),
        ("reference:", "ref:"),
        ('reference:"9', 'reference:"8'),  # not those of the site map
        (",location", ",place"),  # not one town left
        ('"44600","SAINT-NAZAIRE","44000"', '"44600"'),  # names that stand for nothing
    ],
)
def test_a_map_that_scout_cannot_read_fails_the_whole_survey(change):
    with pytest.raises(SiteChangedError, match="illisible ou incomplète"):
        survey(change)


@pytest.mark.parametrize(
    ("name", "spoil"),
    [
        ("map.html", lambda text: None),
        ("map.html", lambda text: text[:2_000]),
        ("sitemap.xml", lambda text: None),
        ("sitemap.xml", lambda text: text[:-20]),
        ("sitemap.xml", lambda text: "<!DOCTYPE html><html><body>Maintenance</body></html>"),
        ("sitemap.xml", lambda text: text.replace("/annonces/", "/biens/")),
        ("sitemap.xml", lambda text: re.sub("annonces/90000[1-6]", "biens/1", text)),  # two left
    ],
)
def test_one_list_cut_or_missing_fails_the_whole_survey(name, spoil):
    """Homes missing from it would be taken for withdrawn."""
    files = {one: changed(one) for one in ("map.html", "sitemap.xml")}
    files[name] = spoil(files[name])
    target = Target(EVERYWHERE, load_towns())
    with pytest.raises(SourceError):
        asyncio.run(ProprietesPrivees().discover(target, Door(*files.values())))


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize("reference", ["900001ABC", "9001ABCD", "900001A-BCDE", "900001ABC2"])
@pytest.mark.parametrize("end", ["", "/"])
def test_an_address_holds_a_reference_and_nothing_else(reference, end):
    url = f"{HOME}/annonces/{reference}{end}"
    draft = ProprietesPrivees().read_address(url)
    assert (draft.source, draft.external_id, draft.url) == ("proprietes_privees", reference, url)
    assert draft.known == Facts(transaction=Transaction.SALE)
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


@pytest.mark.parametrize(
    "path",
    [
        "/annonces-immobilieres",
        "/annonces/nantes",
        "/annonces/900001ABC/photos",
        "/achat/maison/nantes",
        "/location/appartement/angers",
        "/negociateur/camille.exemple",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert ProprietesPrivees().read_address(f"{HOME}{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        condition=Condition.GOOD,
        city="ANGERS",
        postcode="49000",
        price=215_000,
        living_area=68,
        rooms=3,
        bedrooms=2,
        bathrooms=2,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY, OutdoorSpace.LOGGIA}),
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
    assert draft.external_id == FLAT
    assert draft.title == "Dernier étage avec balcon & vue sur les toits"
    assert draft.description.splitlines()[:3] == [
        "Au quatrième et dernier étage, cet appartement s'ouvre sur un parc.",
        "",
        "Résidence de 24 lots avec ascenseur.",
    ]
    assert draft.photos == tuple(
        f"{HOME}/_ipx/w_1024&f_jpeg/https://images.example/annonce/900001ABC/{number}.jpg"
        for number in (1, 2)
    )


def test_a_house_is_read_whole():
    draft = read(HOUSE, "house.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        condition=Condition.TO_REFRESH,
        city="SAINT-NAZAIRE",
        postcode="44600",
        price=312_000,
        living_area=104,
        land_area=820,
        rooms=5,
        bedrooms=3,
        bathrooms=3,
        single_level=True,
        garden=True,
        outdoor_spaces=frozenset({OutdoorSpace.TERRACE}),
        pool=True,
        orientations=frozenset({Orientation.EAST, Orientation.WEST}),
        parking_spaces=2,
        storage_rooms=frozenset({StorageRoom.ATTIC, StorageRoom.BASEMENT}),
        energy_class=EnergyClass.B,
        ghg_class=EnergyClass.A,
        heating=frozenset({Heating.HEAT_PUMP}),
        year_built=1998,
        seller=Seller.PROFESSIONAL,
    )
    assert draft.title == ""  # « Maison Saint-Nazaire 5 pièce(s) 104 m2 »


def test_what_the_agent_left_empty_is_not_stated():
    """Every box of this plot is at « false », as those of any other plot."""
    assert read(PLOT, "plot.html").known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="GUERANDE",
        postcode="44350",
        price=96_000,
        land_area=640,
        seller=Seller.PROFESSIONAL,
    )


def test_the_position_of_the_town_is_not_taken_for_that_of_the_home():
    known = read(FLAT, "flat.html").known
    assert (known.latitude, known.longitude) == (None, None)


@pytest.mark.parametrize(
    ("written", "kind"),
    [
        ("house", Kind.HOUSE),
        ("building", Kind.BUILDING),
        ("store", Kind.OTHER),
        ("parking", Kind.OTHER),
        ("other", None),
    ],
)
def test_the_kind_of_a_page(written, kind):
    assert read(FLAT, "flat.html", ('i.type="flat"', f'i.type="{written}"')).known.kind is kind


@pytest.mark.parametrize(
    ("floor", "floors", "expected"),
    [
        (2, 4, (2, False)),
        (0, 4, (None, None)),  # also said of a flat on the first floor
        (2, 0, (2, None)),
        (5, 4, (5, None)),
        ("null", 4, (None, None)),
    ],
)
def test_the_top_floor_needs_the_number_of_floors(floor, floors, expected):
    said = "i.floorsCount={};i.floor={};"
    known = read(FLAT, "flat.html", (said.format(4, 4), said.format(floors, floor))).known
    assert (known.floor, known.top_floor) == expected


@pytest.mark.parametrize(
    ("places", "where", "garage", "expected"),
    [
        (22, "extérieur", "a", (None, None)),  # those of the whole residence
        (22, "extérieur", "c", (None, True)),
        (0, "garage", "c", (None, True)),
        (0, "garage", "a", (None, None)),
        (3, "sous-sol", "c", (3, None)),
    ],
)
def test_the_places_that_all_the_neighbours_share_are_not_counted(places, where, garage, expected):
    known = read(
        FLAT,
        "flat.html",
        (
            'parkingSpaceCount=2;i.parkingSpaceType="garage"',
            f'parkingSpaceCount={places};i.parkingSpaceType="{where}"',
        ),
        ("i.garage=c", f"i.garage={garage}"),
    ).known
    assert (known.parking_spaces, known.parking) == expected


@pytest.mark.parametrize(
    ("written", "condition"),
    [
        ("Excellent", Condition.GOOD),
        ("Bon", Condition.GOOD),
        ("Etat moyen", Condition.TO_REFRESH),
        ("Travaux à prévoir", Condition.TO_REFRESH),
        ("A rénover", Condition.MAJOR_WORKS),
        ("A réhabiliter", Condition.MAJOR_WORKS),
        ("Un mot nouveau", None),
    ],
)
def test_the_condition_of_a_home(written, condition):
    known = read(
        FLAT, "flat.html", ('internalState="Très bon"', f'internalState="{written}"')
    ).known
    assert known.condition is condition


@pytest.mark.parametrize(
    ("change", "form"),
    [
        (('i.category="old"', 'i.category="life"'), SaleForm.LIFE_ANNUITY),
        (("i.auction=a", "i.auction=c"), SaleForm.AUCTION),
    ],
)
def test_a_sale_that_is_not_an_ordinary_one_says_so(change, form):
    assert read(FLAT, "flat.html", change).known.sale_forms == {form}


@pytest.mark.parametrize(
    ("title", "is_kept"),
    [
        ("Appartement Angers 3 pièce(s) 68.5 m2", False),
        ("ANGERS - Appartement T3 68m2", False),
        ("A vendre appartement 2 chambres à Angers", False),
        ("Appartement T3 Angers La Doutre", True),
        ("Appartement 3 pièces avec balcon", True),
    ],
)
def test_only_the_title_that_a_person_wrote_is_kept(title, is_kept):
    draft = read(FLAT, "flat.html", ("Dernier étage avec balcon & vue sur les toits", title))
    assert draft.title == (title if is_kept else "")


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize("mark", ["sold", "commitment", "removed"])
def test_a_home_that_can_no_longer_be_bought_is_gone(mark):
    with pytest.raises(SoldError, match="vendu"):
        read(FLAT, "flat.html", (f"i.{mark}=a", f"i.{mark}=c"))


def test_a_home_to_let_is_not_a_listing():
    """Some are in the site map, and nothing in their address tells them apart."""
    with pytest.raises(NoHomeError):
        read(FLAT, "flat.html", ('"buy"', '"rent"'))


def test_a_listing_taken_down_leads_elsewhere():
    page = Page(f"{HOME}/achat/appartement/angers", changed("flat.html"))
    with pytest.raises(PageGoneError):
        ProprietesPrivees().read_page(page)


@pytest.mark.parametrize(
    "change",
    [
        ("window.__NUXT__=", "window.__DATA__="),
        ("i.favorite=a", "i.favorite=load(a)"),
        ("}(false,", "}(load(),"),
        ("return {data:{", "return {answers:{"),
        ("return {data:{", "return {data:[],more:{"),
        ("m,data:i}", "m,data:d}"),
        ("m,data:i}", "m,data:[i]}"),
        ('"900001ABC",68', '"900002ABC",68'),  # another home
        ("i.salePrice=", "i.price="),
    ],
)
def test_the_screen_is_read_without_the_record_of_the_page(change, caplog):
    whole, draft = read(FLAT, "flat.html"), read(FLAT, "flat.html", change)
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        city="ANGERS",
        postcode="49000",
        price=215_000,
        seller=Seller.PROFESSIONAL,
    )
    for name in ("title", "description", "photos"):
        assert getattr(draft, name) == getattr(whole, name)
    assert "says less than usual" in caplog.text


@pytest.mark.parametrize(
    "change",
    [
        ('class="trade-detail"', 'class="detail"'),
        ("Ref. 900001ABC", "Ref. 900002ABC"),  # another home
        ("215\u202f000\xa0€", ""),  # the price of a home nearby is still there
    ],
)
def test_a_page_without_either_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError, match="a changé ses pages"):
        read(FLAT, "flat.html", ("window.__NUXT__=", "window.__DATA__="), change)


NOWHERE = {"city": None, "postcode": None}


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (('i.salePrice="215000.00"', 'i.salePrice="0.00"'), {"price": None}),
        (("i.location={", "i.location=d;i.place={"), NOWHERE),
        (("i.location={", 'i.location="Angers";i.place={'), NOWHERE),
        (("i.picturesUrls=[", "i.picturesUrls=d;i.pictures=["), {}),
        (("i.picturesUrls=[", "i.picturesUrls=[1,{},"), {}),
        (("i.title=", "i.title=7;i.name="), {}),
        (("i.description=", "i.description=[];i.text="), {}),
        (
            ("i.type=", "i.type={};i.kind="),
            {"kind": None, "living_area": None, "rooms": None, "bedrooms": None},
        ),
        (("i.exposure=", "i.exposure=7;i.side="), {"orientations": None}),
        (("i.heating=", "i.heating={};i.heat="), {"heating": None}),
        (("i.internalState=", "i.internalState=[];i.state="), {"condition": None}),
        (("i.constructionYear=", "i.constructionYear={};i.year="), {"year_built": None}),
        (("i.floor=4", "i.floor=[4]"), {"floor": None, "top_floor": None}),
        (("i.floorsCount=4", 'i.floorsCount="4"'), {"top_floor": None}),
        (("i.parkingSpaceCount=2", 'i.parkingSpaceCount="deux"'), {"parking_spaces": None}),
        (("i.bathroomCount=e", 'i.bathroomCount="une"'), {"bathrooms": 1}),
        (("i.balcony=c", 'i.balcony="oui"'), {"outdoor_spaces": frozenset({OutdoorSpace.LOGGIA})}),
    ],
)
def test_what_cannot_be_used_is_left_out_alone(change, expected):
    assert read(FLAT, "flat.html", change).known == replace(
        read(FLAT, "flat.html").known, **expected
    )
