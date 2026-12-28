"""Le Tuc, on invented pages that have the bones of the real ones."""

import asyncio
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
    View,
)
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Page, Target
from scout.search.sources.letuc import LeTuc

PAGES = Path(__file__).parents[2] / "fixtures" / "letuc"
SALES = "https://www.letuc.com/vente"
FLAT = f"{SALES}/44-loire-atlantique/1000-nantes/2-appartement/t3/99001-trois-pieces-invente/"
HOUSE = f"{SALES}/44-loire-atlantique/1001-vertou/1-maison/t5/99002-maison-inventee/"
PLOT = f"{SALES}/49-maine-et-loire/1002-angers/43-terrain-a-batir/t/99003-/"


def read(url: str, name: str, *changes: tuple[str, str], **rows: str) -> ListingDraft:
    """The invented page, once changed the way a site could. ``rows``: what its tables say."""
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    for row, value in rows.items():
        text, found = re.subn(rf'(--{row}">.*--value">)[^<]*', rf"\g<1> {value} ", text)
        assert found == 1
    return LeTuc().read_page(Page(url, text))


# --- The list -------------------------------------------------------------------


def test_a_survey_tells_two_towns_apart_by_their_department():
    """« Le Pin » is in Loire-Atlantique, in Gard and in eight others."""

    class Door:
        async def file(self, url: str) -> bytes:
            assert url == "https://www.letuc.com/sitemap.xml"
            return (PAGES / "sitemap.xml").read_bytes()

    houses_near_nantes = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44124", "44215"})),))
    found = asyncio.run(LeTuc().discover(Target(houses_near_nantes, load_towns()), Door()))
    # In the order of their numbers, and the one whose title says « vendue » is among them.
    assert [lead.external_id for lead in found.leads] == ["99002", "99004"]
    assert (found.listed, found.unplaced) == (5, 0)


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "kind", "city", "insee", "rooms"),
    [
        ("44-loire-atlantique/7-st-herblain/25-villa/t4", Kind.HOUSE, "st herblain", "44162", 4),
        ("2a-corse-du-sud/7-ajaccio/39-maison-de-village/t", Kind.HOUSE, "ajaccio", "2A004", None),
        ("974-reunion/7-st-denis/18-duplex/t5", Kind.APARTMENT, "st denis", "97411", 5),
        ("93-seine-saint-denis/7-st-denis/4-studio/t", Kind.APARTMENT, "st denis", "93066", None),
        ("49-maine-et-loire/7-angers/45-terrain-de-loisir/t", Kind.LAND, "angers", "49007", None),
        ("49-maine-et-loire/7-angers/21-immeuble/t", Kind.BUILDING, "angers", "49007", None),
        # A kind that could be a house or a flat, or one that the site adds one day.
        ("49-maine-et-loire/7-angers/9-autre/t", None, "angers", "49007", None),
        ("49-maine-et-loire/7-angers/99-peniche/t2", None, "angers", "49007", 2),
        # A studio has one room. A house of one room is one whose rooms nobody counted.
        ("49-maine-et-loire/7-angers/2-appartement/t1", Kind.APARTMENT, "angers", "49007", 1),
        ("49-maine-et-loire/7-angers/1-maison/t1", Kind.HOUSE, "angers", "49007", None),
        # The department is unknown, or wrong: the name alone may be that of two towns.
        ("-/7-vertou/1-maison/t4", Kind.HOUSE, "vertou", "44215", 4),
        ("-/7-etaules/1-maison/t4", Kind.HOUSE, "etaules", None, 4),
        ("vd-vaud/7-etaules/1-maison/t4", Kind.HOUSE, "etaules", None, 4),
        ("44-loire-atlantique/7-lieu-invente/1-maison/t4", Kind.HOUSE, "lieu invente", None, 4),
        ("-/-/1-maison/t4", Kind.HOUSE, None, None, 4),
    ],
)
def test_an_address_says_what_is_for_sale_and_where(path, kind, city, insee, rooms):
    url = f"{SALES}/{path}/99-titre-invente/"
    draft = LeTuc().read_address(url)
    known = draft.known
    assert (draft.source, draft.external_id, draft.url) == ("letuc", "99", url)
    assert (known.kind, known.city, known.insee, known.rooms) == (kind, city, insee, rooms)
    assert (known.transaction, known.sale_forms) == (Transaction.SALE, None)
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


@pytest.mark.parametrize(
    ("path", "forms"),
    [
        ("49-viager-maison/t/99-maison-inventee", {SaleForm.LIFE_ANNUITY}),
        ("2-appartement/t2/99-appartement-invente-en-viager", {SaleForm.LIFE_ANNUITY}),
        ("2-appartement/t2/99-nue-propriete-inventee", {SaleForm.BARE_OWNERSHIP}),
        ("5-terrain/t/99-terrain-invente-vendu-loue", {SaleForm.TENANTED}),
    ],
)
def test_an_address_may_tell_a_sale_that_is_not_ordinary(path, forms):
    known = LeTuc().read_address(f"{SALES}/49-maine-et-loire/7-angers/{path}/").known
    assert known.sale_forms == forms


@pytest.mark.parametrize(
    "path",
    [
        "vente/44-loire-atlantique/1000-nantes/15-garage/t/99-garage-invente/",
        "vente/44-loire-atlantique/1000-nantes/9-parking/t/99-parking-invente/",
        "vente/44-loire-atlantique/1000-nantes/9-cave/t/99-cave-inventee/",
        "vente/44-loire-atlantique/1000-nantes/2-appartement/t3/",  # those of a town
        "vente/44-loire-atlantique/1000-nantes/2-appartement/t3/99-titre/photos/",
        "location/44-loire-atlantique/1000-nantes/2-appartement/t3/99-titre/",
        "location-vacances/44-loire-atlantique/1000-nantes/2-appartement/t3/99-titre/",
        "commerces/vente/44-loire-atlantique/1000-nantes/14-local-commercial/t/99-titre/",
        "lots/44-loire-atlantique/1000-nantes/2-appartement/t2/99-programme-invente/",
        "nos-biens-vendus/1",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert LeTuc().read_address(f"https://www.letuc.com/{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="Nantes",
        postcode="44000",
        insee="44109",
        latitude=47.21,
        longitude=-1.55,
        price=236_000,
        condo_fees=1_680,
        living_area=64.5,
        rooms=3,
        bedrooms=2,
        bathrooms=2,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY}),
        orientations=frozenset({Orientation.SOUTH, Orientation.WEST}),
        views=frozenset({View.OPEN}),
        parking_spaces=3,
        storage_rooms=frozenset({StorageRoom.CELLAR}),
        floor=3,
        lift=True,
        heating=frozenset({Heating.GAS}),
        year_built=1974,
        seller=Seller.PROFESSIONAL,
    )
    assert (draft.external_id, draft.url) == ("99001", FLAT)
    assert draft.title == "Trois pièces inventé au troisième étage"
    assert draft.description.splitlines()[:2] == [
        "Un appartement inventé, avec son balcon.",
        "Il n'existe pas.",
    ]
    assert draft.photos == tuple(
        f"https://photos.example/992xauto/images/biens/0/test/{name}.jpg" for name in "ab"
    )


def test_a_house_is_read_whole():
    draft = read(HOUSE, "house.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        detached=False,
        city="Vertou",
        postcode="44120",
        insee="44215",
        price=389_000,
        living_area=112,
        land_area=1_240,
        rooms=5,
        bedrooms=4,
        bathrooms=2,
        outdoor_spaces=frozenset({OutdoorSpace.TERRACE}),
        pool=True,
        energy_class=EnergyClass.F,
        heating=frozenset({Heating.HEAT_PUMP}),
        year_built=1998,
        seller=Seller.PROFESSIONAL,
    )
    assert draft.photos == ()


def test_a_plot_has_an_area_of_land_and_no_other():
    plot = read(PLOT, "plot.html").known
    assert plot == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="Angers",
        postcode="49000",
        insee="49007",
        price=77_500,
        land_area=1_640,
        seller=Seller.PROFESSIONAL,
    )
    assert read(PLOT, "house.html").known.living_area is None


def test_an_agent_who_wrote_nothing_leaves_neither_title_nor_description():
    """The place stands alone in the title, and the notices of the site in the text."""
    draft = read(PLOT, "plot.html")
    assert (draft.title, draft.description) == ("", "")


def test_a_box_that_says_no_may_be_one_that_nobody_filled_in():
    known = read(FLAT, "flat.html", ASCENSEUR="NON", balcon="NON", cave="NON").known
    assert (known.lift, known.outdoor_spaces, known.storage_rooms) == (None, None, None)


def test_the_only_room_of_a_studio_is_not_a_bedroom():
    known = read(FLAT, "flat.html", nbpiecees="1", nbchambres="1").known
    assert (known.rooms, known.bedrooms) == (1, None)


def test_a_house_of_one_room_is_one_whose_rooms_nobody_counted():
    known = read(HOUSE, "house.html", nbpiecees="1").known
    assert (known.rooms, known.bedrooms) == (None, 4)


@pytest.mark.parametrize(
    ("mode", "of", "found"),
    [
        ("Electrique", "Individuel", {Heating.ELECTRIC}),
        ("Climatisation", "Individuel", {Heating.HEAT_PUMP}),
        ("Gaz", "Collectif", {Heating.GAS, Heating.COLLECTIVE}),
        ("Autre", "AUTRE", None),
    ],
)
def test_a_heating_is_its_energy_and_not_its_kind_of_radiator(mode, of, found):
    """The page says « Convecteur » each time."""
    known = read(FLAT, "flat.html", mode_chauffage=mode, format_chauffage=of).known
    assert known.heating == found


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Logement à consommation énergétique excessive : classe G", EnergyClass.G),
        ("DPE vierge", None),
        ("DPE ANCIENNE VERSION", None),
    ],
)
def test_the_energy_class_is_written_only_when_it_is_one_of_the_worst(text, found):
    change = ("Logement à consommation énergétique excessive : classe F", text)
    assert read(HOUSE, "house.html", change).known.energy_class is found


@pytest.mark.parametrize(
    ("text", "found"),
    [("sans vis-à-vis", {View.NOT_OVERLOOKED}), ("Vue sur lac", None), ("mer", None)],
)
def test_a_view_is_kept_when_it_is_one_that_a_search_may_ask_for(text, found):
    assert read(FLAT, "flat.html", vue=text).known.views == found


def test_the_price_holds_the_fees_of_the_agency():
    """The page has it at its top and in a table: either is enough. Never the one without them."""
    no_top, no_row = ('class="main-info__price"', 'class="price"'), ("_inclus", "_compris")
    assert read(FLAT, "flat.html", no_top).known.price == 236_000
    assert read(FLAT, "flat.html", no_row).known.price == 236_000
    assert read(HOUSE, "house.html", no_top).known.price == 389_000
    on_request = ("236 000 €", "Prix sur demande")
    assert read(FLAT, "flat.html", on_request).known.price is None


def test_the_town_is_the_one_of_the_page():
    """The one of the address may have been corrected since."""
    moved = read(FLAT, "flat.html", ("Nantes (44000)", "Vertou (44120)"), cp="44120").known
    assert (moved.city, moved.postcode, moved.insee) == ("Vertou", "44120", "44215")
    hamlet = read(FLAT, "flat.html", ("Nantes (44000)", "Lieu Inventé (44140)"), cp="44140").known
    assert (hamlet.city, hamlet.postcode, hamlet.insee) == ("Lieu Inventé", "44140", None)


def test_a_picture_that_is_not_of_the_home_is_left_out():
    logo = ("/images/biens/0/test/b.jpg", "/images/agence/logo.jpg")
    assert len(read(FLAT, "flat.html", logo).photos) == 1


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        ("Exclusif", "Vendu"),
        ("Exclusif", "Sous-compromis"),
        ("Exclusif", "Sous offre"),
        ("property-status--exclusif", "property-status--5 property-status--sold"),
        ("property-status--exclusif", "property-status--4 property-status--under--commitment"),
    ],
)
def test_a_banner_says_that_a_home_can_no_longer_be_bought(change):
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", change)


def test_a_title_does_not_make_a_home_sold():
    """« Vendu avec un garage », « vendu loué »: many titles hold this word."""
    title = ("Trois pièces inventé au troisième étage", "Appartement vendu avec un garage")
    assert read(FLAT, "flat.html", title).known.price == 236_000


def test_a_listing_that_leads_elsewhere_is_gone():
    with pytest.raises(PageGoneError):
        read("https://www.letuc.com/nos-biens-vendus/1", "flat.html")


@pytest.mark.parametrize(
    "change",
    [
        ('class="detail-3__status"', 'class="status"'),  # nothing would say « Vendu » any more
        ('<h1 class="title__content">', '<div class="title__content">'),
        ("table-aria__tr--cp", "table-aria__tr--code"),
        ("table-aria__td--value", "table-aria__td--text"),
    ],
)
def test_a_page_of_another_shape_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        read(PLOT, "plot.html", change)


def test_what_a_page_no_longer_has_is_only_missing():
    draft = read(
        FLAT,
        "flat.html",
        ('class="detail-3__text"', 'class="text"'),
        ('class="module-map-poi"', 'class="map"'),
        ("table-aria__tr--vue", "table-aria__tr--panorama"),
        ("table-aria__tr--mode_chauffage", "table-aria__tr--chauffage"),
    )
    known = draft.known
    assert draft.description == ""
    assert (known.latitude, known.longitude, known.views, known.heating) == (None,) * 4
    assert (known.price, known.living_area, known.city) == (236_000, 64.5, "Nantes")


def test_what_makes_no_sense_is_left_out():
    known = read(
        FLAT,
        "flat.html",
        ('data-lat="47.21"', 'data-lat="?"'),
        surf="à préciser",
        nbpiecees="plusieurs",
        nbetage="dernier",
        nb_garage="OUI",
        nb_parking="0",
        ANNEE_CONS="ancienne",
        copropriete_quote_part="",
    ).known
    assert (known.latitude, known.living_area, known.rooms, known.floor) == (None,) * 4
    assert (known.parking_spaces, known.year_built, known.condo_fees) == (None,) * 3
