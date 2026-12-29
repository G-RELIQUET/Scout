"""Citya, on invented pages that have the bones of the real ones."""

import asyncio
import time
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
    Newness,
    Orientation,
    Origin,
    OutdoorSpace,
    Seller,
    StorageRoom,
    Transaction,
    View,
)
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Page, Target
from scout.search.sources.citya import Citya
from tests.patience import in_time

PAGES = Path(__file__).parents[2] / "fixtures" / "citya"
SALES = "https://www.citya.com/annonces/vente"
FLAT = f"{SALES}/appartement/angers-49000/TEST-1"
PLOT = f"{SALES}/terrain/angers-49000/TEST-2"


def read(url: str, name: str, *changes: tuple[str, str]) -> ListingDraft:
    """The invented page, once changed the way a site could."""
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return Citya().read_page(Page(url, text))


# --- The list -------------------------------------------------------------------


def test_a_survey_reads_the_list_and_leaves_aside_the_pages_of_towns():
    class Door:
        async def file(self, url: str) -> bytes:
            assert url == "https://www.citya.com/sitemap.vente.xml"
            return (PAGES / "sitemap.xml").read_bytes()

    houses_in_toulouse = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"31555"})),))
    found = asyncio.run(Citya().discover(Target(houses_in_toulouse, load_towns()), Door()))
    assert [lead.external_id for lead in found.leads] == ["TEST-3"]
    assert (found.listed, found.unplaced) == (3, 0)


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "kind", "city", "postcode", "insee"),
    [
        ("maison/le-mans-72000/A-1", Kind.HOUSE, "le mans", "72000", None),
        ("maison/le-mans-72181/A-1", Kind.HOUSE, "le mans", None, "72181"),
        ("appartement/angers-49000/A-1/", Kind.APARTMENT, "angers", "49000", None),
        (
            "appartement/lyon-8e-arrondissement-69008/A-1",
            Kind.APARTMENT,
            "lyon 8e arrondissement",
            "69008",
            None,
        ),
        ("terrain/ajaccio-2a004/A-1", Kind.LAND, "ajaccio", None, "2A004"),
        ("immeuble/ville-inventee-99999/A-1", Kind.BUILDING, "ville inventee", "99999", None),
    ],
)
def test_the_number_of_an_address_is_a_postcode_or_an_insee_code(path, kind, city, postcode, insee):
    url = f"{SALES}/{path}"
    draft = Citya().read_address(url)
    known = draft.known
    assert (draft.source, draft.external_id, draft.url) == ("citya", "A-1", url)
    assert (known.kind, known.city, known.postcode, known.insee) == (kind, city, postcode, insee)
    assert known.transaction is Transaction.SALE
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


@pytest.mark.parametrize(
    "path",
    [
        "vente/maison/angers-49000",  # the homes of a town
        "vente/t2/angers-49000",
        "vente/parking/angers-49000/A-1",
        "vente/immobilier-professionnel/angers-49000/A-1",
        "vente/autre/angers-49000/A-1",
        "location/maison/angers-49000/A-1",
        "vente/maison/angers-49000/A-1/photos",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert Citya().read_address(f"https://www.citya.com/annonces/{path}") is None


# --- The page -------------------------------------------------------------------


def test_the_number_of_rooms_is_no_part_of_the_area():
    known = read(FLAT, "flat.html", ("vendre 3 pièces 68.5m²", "vendre T4 120 m²")).known
    assert known.living_area == 120


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="Angers",
        postcode="49000",
        latitude=47.47,
        longitude=-0.55,
        price=215_000,
        condo_fees=1_380,
        living_area=68.5,
        rooms=3,
        bedrooms=2,
        bathrooms=2,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY}),
        orientations=frozenset({Orientation.SOUTH, Orientation.WEST}),
        parking_spaces=3,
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
    assert draft.external_id == "TEST-1"
    assert draft.title == ""  # the site only has one made of the town, the rooms and the area
    assert f"{draft.published_at:%Y-%m-%d}" == "2026-11-05"
    assert draft.photos == tuple(
        f"https://www.citya.com/media/images/agences/biens/999/vente/{name}.webp" for name in "ab"
    )


def test_the_description_is_the_whole_one_of_the_screen():
    assert read(FLAT, "flat.html").description.splitlines() == [
        "Appartement inventé au dernier étage.",
        "Cette suite est derrière « Voir plus ».",
        "Elle tient sur deux lignes.",
    ]


def test_an_agency_that_wrote_nothing_leaves_no_description():
    """« ... » and the notice of the law, on the screen and in the structured data."""
    notice = (
        "Les informations sur les risques auxquels ce bien est exposé sont disponibles sur le"
        " site Géorisques : www.georisques.gouv.fr"
    )
    flat = "Appartement inventé au dernier étage."
    nothing = (
        (flat, f"...<br/><br/>{notice}"),
        ("Cette suite est derrière « Voir plus ».<br/>\nElle tient sur deux lignes.", ""),
        ("Voir plus\n", ""),
        ("Texte des moteurs de recherche.", f"...\\n\\n{notice}"),
    )
    assert read(FLAT, "flat.html", *nothing).description == ""
    with_a_text = read(FLAT, "flat.html", (flat, f"{flat}<br/>{notice}"))
    assert with_a_text.description.startswith(flat)
    assert notice in with_a_text.description


def test_a_plot_is_read_without_structured_data():
    draft = read(PLOT, "plot.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="Angers",
        postcode="49000",
        latitude=47.47,
        longitude=-0.55,
        price=77_500,
        land_area=1_640,
        seller=Seller.PROFESSIONAL,
    )
    assert draft.published_at is None
    assert "Libre de constructeur." in draft.description


def test_the_land_of_a_house_and_its_garden_are_read_from_the_features():
    known = read(
        f"{SALES}/maison/angers-49000/TEST-1",
        "flat.html",
        ("Séjour 24m²", "Terrain 512m²"),
        ("3 niveaux", "Jardin 200m²"),
    ).known
    assert (known.living_area, known.land_area, known.garden_area) == (68.5, 512, 200)
    assert known.garden is True
    assert known.single_level is None


def test_the_features_tell_what_is_new_what_shares_a_wall_and_what_has_a_view():
    house = f"{SALES}/maison/angers-49000/TEST-1"
    walls, view = ("Séjour 24m²", "Mitoyenneté d'1 côté"), ("Etage 4", "Vue dégagée")
    known = read(house, "flat.html", walls, view, ("3 niveaux", "Maison neuve")).known
    assert (known.detached, known.newness, known.views) == (False, Newness.NEW, {View.OPEN})
    known = read(FLAT, "flat.html", walls, ("3 niveaux", "Appartement ancien")).known
    assert (known.detached, known.newness, known.views) == (None, None, None)


@pytest.mark.parametrize(
    ("label", "newness"),
    [
        ("Appartement neuf", Newness.NEW),
        ("Immeuble neuf", Newness.NEW),
        ("Etat neuf", None),  # that of the flat, whose building may be old
        ("Cuisine neuve", None),
    ],
)
def test_a_programme_is_only_what_is_named_so(label, newness):
    assert read(FLAT, "flat.html", ("Etage 4", label)).known.newness is newness


@pytest.mark.parametrize(("label", "floor"), [("Rez-de-chaussée", 0), ("Etage 2", 2)])
def test_a_floor_is_only_what_is_named_so(label, floor):
    known = read(FLAT, "flat.html", ("Etage 4", label)).known
    assert (known.floor, known.top_floor) == (floor, False)


def test_without_a_floor_no_other_number_takes_its_place():
    known = read(FLAT, "flat.html", ("Etage 4", "Plain-pied")).known
    assert (known.floor, known.top_floor) == (None, None)


def test_the_town_of_a_page_may_carry_an_insee_code():
    known = read(PLOT, "plot.html", ("Angers (49000)", "Angers (49007)")).known
    assert (known.postcode, known.insee) == (None, "49007")


def test_a_price_on_request_is_left_out():
    known = read(PLOT, "plot.html", ("77 500 €", "Prix sur demande")).known
    assert known.price is None


# --- What may go wrong ----------------------------------------------------------


def test_a_page_of_figures_is_read_at_once():
    """They could be an area, from each of them to the end."""
    figures = "1" * 300_000
    start = time.process_time()
    known = read(FLAT, "flat.html", ("Séjour 24m²", figures), ("3 niveaux", "123 " * 80_000)).known
    assert (known.living_area, known.land_area) == (68.5, None)
    in_time(time.process_time() - start, 5)


@pytest.mark.parametrize("status", ["SoldOut", "OutOfStock", "Discontinued"])
def test_a_home_that_can_no_longer_be_bought_is_gone(status):
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", ("InStock", status))


def test_a_listing_taken_down_leads_to_the_list_of_its_town():
    with pytest.raises(PageGoneError):
        read(f"{SALES}/appartement/angers-49000", "flat.html")


@pytest.mark.parametrize(
    "change",
    [
        ('class="heading-2 block"', 'class="title"'),
        ('class="ville inline-flex"', 'class="place"'),
        ('class="prix"', 'class="amount"'),
        ("data-characteristics-category", "data-category"),
    ],
)
def test_a_page_of_another_shape_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        read(PLOT, "plot.html", change)


@pytest.mark.parametrize(
    "change",
    [
        ('"RealEstateListing"', '"Thing"'),
        ('"mainEntity": {', '"mainEntity": [], "x": {'),
        ('"amenityFeature": [', '"amenityFeature": null, "x": ['),
        ('"amenityFeature": [', '"amenityFeature": [null, 7,'),
    ],
)
def test_the_essential_is_read_without_the_structured_data(change):
    known = read(FLAT, "flat.html", change).known
    assert (known.price, known.living_area, known.rooms, known.city) == (215_000, 68.5, 3, "Angers")
