"""The sites made with La Boîte Immo, on an invented agency dressed as Le Tuc is."""

import asyncio
from pathlib import Path
from time import process_time

import pytest

from scout.core.agency import Clues
from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.geo import load_towns
from scout.core.listing import (
    Facts,
    Heating,
    Kind,
    ListingDraft,
    Origin,
    SaleForm,
    Seller,
    Transaction,
)
from scout.core.scope import Scope, Zone
from scout.core.state import SourceInfo
from scout.search.local.la_boite_immo import LaBoiteImmo
from scout.search.sources.base import Page, Target
from tests.patience import in_time

PAGES = Path(__file__).parents[2] / "fixtures" / "la_boite_immo"
SITE = "https://www.agence.example"
MAP = f"{SITE}/sitemap.xml"
INFO = SourceInfo(key="agence.example", label="Agence", home=f"{SITE}/", kinds=frozenset(Kind))
AGENCY = LaBoiteImmo().source(INFO, Clues(maps=(MAP,)))
HOUSE = f"{SITE}/vente/1001-vertou/maison/t5/99021-la-maison-du-puits/"


def saved(name: str) -> str:
    return (PAGES / name).read_text(encoding="utf-8")


def read(*changes: tuple[str, str]) -> ListingDraft:
    """The invented house, once its page is changed the way a site could."""
    text = saved("house.html")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return AGENCY.read_page(Page(HOUSE, text))


class Door:
    """Stands for the door of the site: its map, and the same page for every listing."""

    def __init__(self, page: str) -> None:
        self.held, self.opened = saved(page), []

    async def file(self, url: str) -> bytes:
        assert url == MAP
        return (PAGES / "sitemap.xml").read_bytes()

    async def page(self, url: str) -> Page:
        self.opened.append(url.rstrip("/").rpartition("/")[2][:5])
        return Page(url, self.held)


# --- The site -------------------------------------------------------------------


def test_a_site_is_known_by_the_name_that_the_program_gives_itself():
    assert LaBoiteImmo().knows(Page(f"{SITE}/", saved("house.html")))


@pytest.mark.parametrize(
    "home",
    [
        '<meta name="generator" content="WordPress 6.9">'
        '<a href="https://www.la-boite-immo.example">Site réalisé par La Boîte Immo</a>',
        '<img src="//agence.staticlbi.example/images/logo.png">',
        "",
    ],
)
def test_a_site_that_only_names_its_editor_is_another_one(home):
    assert not LaBoiteImmo().knows(Page(f"{SITE}/", home))


def test_a_survey_reads_the_map():
    houses_in_vertou = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44215"})),))
    target = Target(houses_in_vertou, load_towns(), local=True)
    found = asyncio.run(AGENCY.discover(target, Door("house.html")))
    assert [lead.external_id for lead in found.leads] == ["99021", "99023"]
    assert (found.listed, found.unplaced) == (3, 0)


def test_a_look_tries_a_listing_of_each_kind():
    door = Door("house.html")
    home = Page(f"{SITE}/", "")
    assert asyncio.run(LaBoiteImmo().look(INFO, home, door)) == Clues(maps=(MAP,))
    assert door.opened == ["99023", "99022"]


def test_a_dress_that_nobody_has_seen_is_left_to_another_reader():
    door = Door("other_dress.html")
    assert asyncio.run(LaBoiteImmo().look(INFO, Page(f"{SITE}/", ""), door)) is None
    assert len(door.opened) == 2


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "kind", "city", "insee", "rooms"),
    [
        # Every dress has its own.
        ("vente/7-vertou/maison/99-titre", Kind.HOUSE, "vertou", "44215", None),
        ("vente/7-st-herblain/appartement/t2/99-titre/", Kind.APARTMENT, "st herblain", "44162", 2),
        ("vente/44-loire-atlantique/7-nantes/5-terrain/t/99-/", Kind.LAND, "nantes", "44109", None),
        ("ventes/49-maine-et-loire/7-angers/1-maison/t4/99-t/", Kind.HOUSE, "angers", "49007", 4),
        ("vente/7-angers/maison-de-village/99-titre", Kind.HOUSE, "angers", "49007", None),
        ("vente/7-angers/rez-de-jardin/t3/99-t/", Kind.APARTMENT, "angers", "49007", 3),
        ("vente/7-angers/autre/99-titre", None, "angers", "49007", None),
        # Several towns have this name, and only one of the two addresses says which.
        ("vente/44-loire/7-le-pin/1-maison/t/99-t/", Kind.HOUSE, "le pin", "44124", None),
        ("vente/7-le-pin/maison/99-titre", Kind.HOUSE, "le pin", None, None),
    ],
)
def test_an_address_says_what_is_for_sale_and_where(path, kind, city, insee, rooms):
    draft = AGENCY.read_address(f"{SITE}/{path}")
    known = draft.known
    assert (draft.source, draft.external_id) == (INFO.key, "99")
    assert draft.url == f"{SITE}/{path}"
    assert (known.kind, known.city, known.insee, known.rooms) == (kind, city, insee, rooms)
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


def test_a_title_may_tell_a_sale_that_is_not_ordinary():
    known = AGENCY.read_address(f"{SITE}/vente/7-angers/maison/99-maison-en-viager").known
    assert known.sale_forms == {SaleForm.LIFE_ANNUITY}


@pytest.mark.parametrize(
    "path",
    [
        "location/7-angers/maison/99-titre",
        "locations/49-maine-et-loire/7-angers/1-maison/t4/99-titre/",
        "location-vacances/7-angers/maison/99-titre",
        "vente-pro/7-angers/local-commercial/99-titre",
        "commerces/vente/49-maine-et-loire/7-angers/14-local-commercial/t/99-titre/",
        "vente/7-angers/bureaux/99-titre",
        "vente/7-angers/commerce/99-titre",
        "vente/7-angers/entrepot/99-titre",
        "vente/7-angers/fonds-de-commerce/99-titre",
        "vente/7-angers/local-commercial/99-titre",
        "vente/7-angers/locaux/99-titre",
        "vente/7-angers/murs-commerciaux/99-titre",
        "vente/7-angers/cave/99-titre",
        "vente/7-angers/garage/99-titre",
        "vente/49-maine-et-loire/7-angers/9-parking/t/99-titre/",
        "vente/1",
        "vente/maison/1",
        "vente/7-angers/1",
        "vente/7-angers/maison/1",
        "vente/49-maine-et-loire/7-angers/1-maison/t4/1",
        "99-maison-angers.html",  # for sale or to let: this dress doesn't say
        "biens-vendus/1",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert AGENCY.read_address(f"{SITE}/{path}") is None


def test_the_listings_of_another_site_are_not_its_own():
    assert AGENCY.read_address(HOUSE.replace("agence", "ailleurs")) is None
    assert AGENCY.read_entry(HOUSE.replace("https://www.", "http://"), "").external_id == "99021"


def test_addresses_made_to_be_slow_to_read_are_not_read():
    started = process_time()
    for end in ("7-angers/maison/99-" + "viager-" * 270, "7-" + "a-" * 900 + "/maison/99-t"):
        for _ in range(500):
            assert AGENCY.read_address(f"{SITE}/vente/{end}") is None
    in_time(process_time() - started, 1)


# --- The page -------------------------------------------------------------------


def test_a_house_is_read_as_le_tuc_shows_it():
    draft = read()
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        city="Vertou",
        postcode="44120",
        insee="44215",
        price=298_000,
        living_area=104,
        land_area=480,
        rooms=5,
        bedrooms=3,
        heating=frozenset({Heating.GAS}),
        seller=Seller.PROFESSIONAL,
    )
    assert (draft.source, draft.external_id, draft.url) == (INFO.key, "99021", HOUSE)
    assert draft.title == "La maison du puits"
    assert draft.description == "Une maison inventée, avec un puits dans la cour."
    assert draft.photos == (
        "https://agence.staticlbi.example/992xauto/images/biens/1/exemple/a.jpg",
    )


@pytest.mark.parametrize("banner", ["Vendu", "Sous-compromis", "Sous-offre"])
def test_a_banner_says_that_a_home_can_no_longer_be_bought(banner):
    with pytest.raises(SoldError):
        read(("Exclusivité", banner))


def test_a_listing_that_leads_elsewhere_is_gone():
    for landed in (f"{SITE}/vente/1", f"{SITE}/location/7-angers/maison/99-titre", f"{SITE}/"):
        with pytest.raises(PageGoneError):
            AGENCY.read_page(Page(landed, saved("house.html")))


def test_a_page_in_another_dress_is_not_read():
    """Not even its banner: what says « Sous-offre » there may be another home."""
    with pytest.raises(SiteChangedError):
        AGENCY.read_page(Page(HOUSE, saved("other_dress.html")))
