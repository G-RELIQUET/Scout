"""The sites made with Netty, on an invented agency that has the bones of the real ones."""

import asyncio
import json
from base64 import b64encode
from pathlib import Path
from time import process_time
from typing import Any

import pytest

from scout.core.agency import Clues
from scout.core.errors import (
    DailyLimitError,
    PageClosedError,
    PageGoneError,
    SiteChangedError,
    SiteRefusedError,
    SiteUnreachableError,
    SoldError,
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
from scout.core.state import SourceInfo
from scout.search.local.netty import Netty
from scout.search.sources.base import Page, Target
from tests.patience import in_time

PAGES = Path(__file__).parents[2] / "fixtures" / "netty"
SITE = "https://www.agence.example"
MAP = f"{SITE}/sitemap.xml"
INFO = SourceInfo(key="agence.example", label="Agence", home=f"{SITE}/", kinds=frozenset(Kind))
AGENCY = Netty().source(INFO, Clues(maps=(MAP,)))
HOUSE = f"{SITE}/vente/maison-individuelle-5-pieces-vertou-44120,VM99011"
FLAT = f"{SITE}/vente/vente-appartement-nantes,VA99012"


def served(url: str, **fields: Any) -> str:
    """The invented house or flat, for sale at this address, with some fields filled in another
    way. Its record comes in base64, as from a real site."""
    name, first = ("flat", "VA99012") if ",VA" in url else ("house", "VM99011")
    data = json.loads((PAGES / f"{name}.json").read_text(encoding="utf-8"))
    data["prodId"][url.rpartition(",")[2]] = data["prodId"].pop(first) | fields
    page = (PAGES / f"{name}.html").read_text(encoding="utf-8")
    assert f'"{name}.json"' in page
    return page.replace(f"{name}.json", b64encode(json.dumps(data).encode()).decode())


def read(url: str, **fields: Any) -> ListingDraft:
    return AGENCY.read_page(Page(url, served(url, **fields)))


def site_map(*paths: str) -> str:
    entries = "".join(f"<url><loc>{SITE}/{path}</loc></url>" for path in paths)
    return f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>'


class Door:
    """Stands for the door of the site: a map, a page for every listing, and what fails there."""

    def __init__(self, listed: str | Exception, **faults: Exception | dict[str, Any]) -> None:
        self.listed, self.faults = listed, faults
        self.opened: list[str] = []

    async def file(self, url: str) -> bytes:
        assert url == MAP
        if isinstance(self.listed, Exception):
            raise self.listed
        return self.listed.encode()

    async def page(self, url: str) -> Page:
        reference = url.rpartition(",")[2]
        self.opened.append(reference)
        fault = self.faults.get(reference, {})
        if isinstance(fault, Exception):
            raise fault
        return Page(url, served(url, **fault))


def look(door: Door) -> Clues | None:
    return asyncio.run(Netty().look(INFO, Page(f"{SITE}/", ""), door))


# --- The site -------------------------------------------------------------------


def test_a_site_is_known_by_what_it_hands_to_its_scripts():
    assert Netty().knows(Page(f"{SITE}/", served(HOUSE)))


@pytest.mark.parametrize(
    "home",
    [
        '<a href="https://www.netty.example">Site réalisé avec Netty</a>',
        '<img src="https://img.netty.example/16/VM1/VM1_1_original.jpg">',
        "<script>window._TEMPLATE_DATA = {}</script>",
        "",
    ],
)
def test_a_site_that_only_names_the_program_is_another_one(home):
    assert not Netty().knows(Page(f"{SITE}/", home))


def test_a_survey_reads_the_map_and_keeps_the_homes_that_name_no_town():
    houses_in_vertou = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44215"})),))
    target = Target(houses_in_vertou, load_towns(), local=True)
    held = (PAGES / "sitemap.xml").read_text(encoding="utf-8")
    found = asyncio.run(AGENCY.discover(target, Door(held)))
    assert [lead.external_id for lead in found.leads] == ["VM99011", "VM99009", "GM99014"]
    assert (found.listed, found.unplaced) == (6, 0)


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("end", "kind", "city", "postcode", "rooms"),
    [
        ("maison-5-pieces-st-nazaire-44600,VM1", Kind.HOUSE, "st nazaire", "44600", 5),
        ("appartement-t2-2-pieces-angers-49000,VA2", Kind.APARTMENT, "angers", "49000", 2),
        # A department, where the others have a town and its postcode.
        ("maison-5-pieces-loire-atlantique-44,VM3", Kind.HOUSE, None, None, 5),
        # Nothing tells where the kind ends: « vente-appartement-loft-nantes ».
        ("vente-maison-oudon,VM4", Kind.HOUSE, None, None, None),
        ("vente-appartement-loft-nantes,VA5", Kind.APARTMENT, None, None, None),
        (",VT6", Kind.LAND, None, None, None),
        (",VI7", Kind.BUILDING, None, None, None),
    ],
)
def test_an_address_says_no_more_than_what_is_sure(end, kind, city, postcode, rooms):
    url = f"{SITE}/vente/{end}"
    draft = AGENCY.read_address(url)
    known = draft.known
    assert (draft.source, draft.external_id, draft.url) == (INFO.key, end.partition(",")[2], url)
    assert (known.kind, known.city, known.postcode, known.rooms) == (kind, city, postcode, rooms)
    assert known.transaction is Transaction.SALE
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


def test_the_same_site_may_go_by_another_form_of_its_name():
    for url in (HOUSE.replace("www.", ""), HOUSE.replace("https", "http")):
        assert AGENCY.read_entry(url, "").external_id == "VM99011"
    assert AGENCY.read_entry(HOUSE.replace("https", "http"), "").url == HOUSE


@pytest.mark.parametrize(
    "url",
    [
        f"{SITE}/location/maison-4-pieces-vertou-44120,LM1",
        f"{SITE}/vente/stationnement-garage-vertou-44120,VS1",
        f"{SITE}/vente/immobilier-pro-bureaux-vertou-44120,VP1",
        f"{SITE}/vente/fonds-de-commerce-bar-vertou-44120,VF1",
        f"{SITE}/vente/maison/vertou/44120",
        f"{SITE}/blog/acheter-a-vertou,1",
        SITE,
        "https://www.ailleurs.example/vente/maison-5-pieces-vertou-44120,VM1",
        "https://www.kwfrance.com/vente/maison-5-pieces-vertou-44120,VM1",
        "https://[/vente/,VM1",
    ],
)
def test_any_other_address_is_not_a_listing(url):
    assert AGENCY.read_address(url) is None


def test_addresses_made_to_be_slow_to_read_are_not_read():
    started = process_time()
    for slug in ("a" * 1_900, "maison-" + "1-pieces-" * 200, "maison" + "-1-m2" * 380):
        for number in range(500):
            assert AGENCY.read_address(f"{SITE}/vente/{slug},VM{number}") is None
    in_time(process_time() - started, 1)


# --- The page -------------------------------------------------------------------


def test_a_house_is_read_whole():
    draft = read(HOUSE)
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        detached=True,
        condition=Condition.TO_REFRESH,
        city="Vertou",
        postcode="44120",
        latitude=47.17,
        longitude=-1.47,
        price=364_000,
        living_area=118.4,
        land_area=640,
        rooms=5,
        bedrooms=4,
        bathrooms=2,
        garden=True,
        garden_area=520,
        outdoor_spaces=frozenset({OutdoorSpace.TERRACE}),
        pool=False,
        orientations=frozenset({Orientation.SOUTH}),
        parking_spaces=3,
        storage_rooms=frozenset({StorageRoom.ATTIC}),
        energy_class=EnergyClass.E,
        ghg_class=EnergyClass.D,
        heating=frozenset({Heating.OTHER, Heating.WOOD}),
        year_built=1974,
        seller=Seller.PROFESSIONAL,
    )
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}
    assert (draft.source, draft.external_id, draft.url) == (INFO.key, "VM99011", HOUSE)
    assert draft.title == "Au bout d’un chemin creux"
    assert draft.description.startswith("Séjour avec poêle, cuisine à reprendre.\nÀ l’étage")
    photos = [photo.rsplit("/", 1)[1] for photo in draft.photos]
    assert photos == ["VM99011_1_original.jpg", "VM99011_2_original.jpg"]


def test_a_flat_is_read_whole():
    draft = read(FLAT)
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        condition=Condition.GOOD,
        city="Nantes",
        postcode="44000",
        price=228_000,
        condo_fees=1_560,
        living_area=64.2,
        rooms=3,
        bedrooms=2,
        bathrooms=1,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY}),
        parking_spaces=1,
        storage_rooms=frozenset({StorageRoom.CELLAR}),
        floor=3,
        top_floor=False,
        lift=True,
        heating=frozenset({Heating.COLLECTIVE}),
        year_built=1969,
        seller=Seller.PROFESSIONAL,
    )
    assert (draft.url, draft.title) == (FLAT, "")  # the only title is the site's own


@pytest.mark.parametrize(
    ("works", "expected"),
    [
        (1, Condition.GOOD),  # « Excellent état »
        (2, Condition.TO_REFRESH),  # « A rafraîchir »
        (3, Condition.TO_REFRESH),  # « Petits travaux à prévoir »
        (4, Condition.MAJOR_WORKS),  # « Gros travaux à prévoir »
        (5, Condition.GOOD),  # « Neuf »
        (6, Condition.GOOD),  # « Bon état »
        (7, Condition.MAJOR_WORKS),  # « A rénover »
        (8, Condition.GOOD),  # « Rafraîchi »
        (0, None),
        (9, None),
        ("2", Condition.TO_REFRESH),
        ({"a": 2}, None),
    ],
)
def test_the_condition_is_a_number(works, expected):
    assert read(HOUSE, works=works).known.condition is expected


@pytest.mark.parametrize(
    ("heat", "heat_type", "expected"),
    [
        ([1], 1, {Heating.ELECTRIC}),
        ([2], 2, {Heating.GAS, Heating.COLLECTIVE}),
        ([3], 1, {Heating.HEAT_PUMP}),  # « Géothermie »
        ([4], 1, {Heating.OTHER}),  # « Fioul »
        ([5, 1], 1, {Heating.WOOD, Heating.ELECTRIC}),
        ([7], 1, {Heating.OTHER}),  # « Solaire »
        ([8], 1, {Heating.HEAT_PUMP}),
        ([11], 1, {Heating.HEAT_PUMP}),  # « Aérothermie »
        ([12], 1, {Heating.WOOD}),  # « Granulés »
        ([13], 1, {Heating.HEAT_PUMP}),  # « Réversible »
        ([15], 1, {Heating.COLLECTIVE}),  # « Réseau urbain »
        # « Au sol », « Climatisation », « Autre », « Tubes radiants »: no energy.
        ([6, 9, 10, 14], 1, None),
        ([], 0, None),
        (["2"], "2", {Heating.GAS, Heating.COLLECTIVE}),
        ([[2], {"a": 1}, None], None, None),
    ],
)
def test_the_heating_is_a_list_of_numbers(heat, heat_type, expected):
    assert read(HOUSE, heat=heat, heat_type=heat_type).known.heating == expected


def test_what_is_paid_the_first_day_for_a_life_annuity_is_not_its_price():
    known = read(f"{SITE}/viager/maison-5-pieces-vertou-44120,GM99014").known
    assert (known.price, known.sale_forms) == (None, {SaleForm.LIFE_ANNUITY})
    assert (known.living_area, known.city) == (118.4, "Vertou")


@pytest.mark.parametrize(
    ("floor", "garden", "expected"),
    [
        (3, 1, (None, None)),  # the park of the residence
        (2, 1, (None, None)),
        (1, 1, (None, None)),
        (0, 1, (True, 2_400)),
        (3, 2, (False, 2_400)),
    ],
)
def test_the_garden_of_a_flat_upstairs_is_the_one_of_the_residence(floor, garden, expected):
    known = read(FLAT, floor=floor, garden=garden).known
    assert (known.garden, known.garden_area) == expected


def test_a_house_keeps_its_garden_whatever_its_floors():
    assert read(HOUSE, floor=2, floors=2).known.garden is True


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize("flag", [24, 1000, 1001])  # under offer, under contract, sold
def test_a_home_that_can_no_longer_be_bought_is_gone(flag):
    with pytest.raises(SoldError):
        read(HOUSE, promo=flag)


@pytest.mark.parametrize("flag", [0, 15, 23, 555])  # none, a lower price, exclusive, unknown
def test_no_other_flag_takes_a_home_off_the_market(flag):
    assert read(HOUSE, promo=flag).known.price == 364_000


@pytest.mark.parametrize(
    "landed", [f"{SITE}/vente/maison/vertou/44120", f"{SITE}/location/maison,LM1", f"{SITE}/"]
)
def test_a_listing_that_leads_elsewhere_is_gone(landed):
    with pytest.raises(PageGoneError):
        AGENCY.read_page(Page(landed, served(HOUSE)))


def test_a_page_without_its_structured_data_is_a_change_of_the_site():
    with pytest.raises(SiteChangedError):
        AGENCY.read_page(Page(HOUSE, served(HOUSE).replace('"Product"', '"Thing"')))


def test_the_essential_is_read_without_the_record_of_the_page(caplog):
    page = Page(HOUSE, served(HOUSE).replace("_TEMPLATE_DATA", "_DATA"))
    known = AGENCY.read_page(page).known
    assert (known.price, known.living_area, known.city) == (364_000, 118, "Vertou")
    assert (known.condition, known.heating, known.garden) == (None, None, None)
    assert "says less than usual" in caplog.text


# --- A first look at the site ---------------------------------------------------


def test_two_listings_are_enough_one_of_each_kind():
    """The latest ones, of the kinds that the agency sells the most."""
    listed = site_map(
        "vente/,VT99030", "vente/,VA99020", "vente/,VM99021", "vente/,VM99023", "vente/,VA99022"
    )
    door = Door(listed)
    assert look(door) == Clues(maps=(MAP,))
    assert door.opened == ["VM99023", "VA99022"]


SEVERAL = site_map(*(f"vente/,VM{n}" for n in (99021, 99022, 99023, 99024)))


@pytest.mark.parametrize(
    "fault",
    [PageGoneError("partie"), PageClosedError("robots.txt"), SiteChangedError("illisible")],
)
def test_one_page_that_fails_leaves_two_others(fault):
    door = Door(SEVERAL, VM99024=fault)
    assert look(door) == Clues(maps=(MAP,))
    assert door.opened == ["VM99024", "VM99023", "VM99022"]
    door = Door(SEVERAL, VM99024=fault, VM99023=fault)
    assert look(door) is None
    assert door.opened == ["VM99024", "VM99023"], "no need to ask for more"


def test_homes_already_sold_say_nothing_of_the_reader():
    """Some sites leave them in their map for months, the last ones ahead."""
    sold = {f"VM{n}": {"promo": 1001} for n in range(99031, 99035)}
    listed = site_map("vente/,VM99021", "vente/,VM99022", *(f"vente/,{name}" for name in sold))
    door = Door(listed, **sold)
    assert look(door) == Clues(maps=(MAP,))
    assert len(door.opened) == 6
    more = site_map("vente/,VM99021", *(f"vente/,VM{n}" for n in range(99031, 99040)))
    door = Door(more, **{f"VM{n}": SoldError("vendu") for n in range(99031, 99040)})
    assert look(door) is None
    assert len(door.opened) == 6, "a first look is short"


@pytest.mark.parametrize(
    ("others", "faults", "expected"),
    [
        ([], {}, Clues(maps=(MAP,))),
        (["vente/,VM99022"], {"VM99022": {"promo": 1001}}, Clues(maps=(MAP,))),
        (["vente/,VM99022"], {"VM99022": PageGoneError("partie")}, None),
        (["location/,LM99022", "vente/,VS99023"], {}, Clues(maps=(MAP,))),
        ([], {"VM99021": {"promo": 1001}}, None),
        ([], {"VM99021": SiteChangedError("illisible")}, None),
    ],
)
def test_one_listing_is_enough_when_it_is_the_only_one_for_sale(others, faults, expected):
    assert look(Door(site_map("vente/,VM99021", *others), **faults)) == expected


@pytest.mark.parametrize(
    "listed",
    [
        site_map("location/,LM1", "location/maison-4-pieces-vertou-44120,LM2", "vente/,VS3"),
        site_map("viager/,GM1", "viager/,GA2"),  # without a price, nothing proves them right
        site_map(""),
        "<!DOCTYPE html><title>Page introuvable</title>",
        SiteChangedError("pas de fichier"),
        PageClosedError("robots.txt"),
    ],
)
def test_a_site_without_a_home_for_sale_is_left_to_another_reader(listed):
    door = Door(listed)
    assert look(door) is None
    assert door.opened == []


def test_a_listing_without_its_price_proves_nothing():
    class Unpriced(Door):
        async def page(self, url: str) -> Page:
            page = await super().page(url)
            return Page(url, page.text.replace('"price":364000,', ""))

    assert look(Unpriced(SEVERAL)) is None


@pytest.mark.parametrize("error", [SiteRefusedError, SiteUnreachableError, DailyLimitError])
def test_a_fault_of_the_whole_site_comes_out(error):
    with pytest.raises(error):
        look(Door(error("non")))
    with pytest.raises(error):
        look(Door(SEVERAL, VM99024=error("non")))
