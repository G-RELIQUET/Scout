"""Mégagence, on invented pages that have the bones of the real ones."""

import asyncio
import time
from pathlib import Path

import pytest

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.geo import load_towns
from scout.core.listing import (
    EnergyClass,
    Facts,
    Kind,
    ListingDraft,
    Origin,
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Page, Target
from scout.search.sources.megagence import Megagence
from tests.patience import in_time

PAGES = Path(__file__).parents[2] / "fixtures" / "megagence"
LISTINGS = "https://www.megagence.com/annonces"
FLAT = f"{LISTINGS}/achat/appartement/angers-49000/900001"
HOUSE = f"{LISTINGS}/achat/maison/angers-49000/900001"
PLOT = f"{LISTINGS}/achat/terrain/saint-herblain-44800/900002"


def read(url: str, name: str, *changes: tuple[str, str]) -> ListingDraft:
    """The invented page, once changed the way a site could."""
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return Megagence().read_page(Page(url, text))


# --- The list -------------------------------------------------------------------


def test_a_survey_puts_the_highest_number_last_and_leaves_aside_shops_and_rentals():
    class Door:
        async def file(self, url: str) -> bytes:
            assert url == "https://www.megagence.com/sitemap.xml"
            return (PAGES / "sitemap.xml").read_bytes()

    houses_in_angers = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"49007"})),))
    found = asyncio.run(Megagence().discover(Target(houses_in_angers, load_towns()), Door()))
    assert [lead.external_id for lead in found.leads] == ["90003", "900010"]
    assert (found.listed, found.unplaced) == (5, 1)


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize("site", ["https://megagence.com", "https://www.megagence.com"])
@pytest.mark.parametrize(
    ("path", "kind", "city", "postcode"),
    [
        ("maison/angers-49000", Kind.HOUSE, "angers", "49000"),
        (
            "appartement/paris-14e-arrondissement-75014",
            Kind.APARTMENT,
            "paris 14e arrondissement",
            "75014",
        ),
        ("terrain/les-sables-dolonne-85100", Kind.LAND, "les sables dolonne", "85100"),
        ("immeuble/angers-49000-49000", Kind.BUILDING, "angers", "49000"),
        ("loft-atelier-surface/nantes-44000", None, "nantes", "44000"),
    ],
)
def test_an_address_is_kept_where_its_page_is(site, path, kind, city, postcode):
    draft = Megagence().read_address(f"{site}/annonces/achat/{path}/900003")
    assert (draft.source, draft.external_id) == ("megagence", "900003")
    assert draft.url == f"{LISTINGS}/achat/{path}/900003"
    known = draft.known
    assert (known.kind, known.city, known.postcode) == (kind, city, postcode)
    assert known.transaction is Transaction.SALE
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


def test_a_loft_adds_no_kind_to_those_a_search_may_ask_for():
    assert Megagence.info.kinds == {Kind.HOUSE, Kind.APARTMENT, Kind.LAND, Kind.BUILDING}


@pytest.mark.parametrize(
    "path",
    [
        "annonces/achat/parking/angers-49000/900001",
        "annonces/achat/local-commercial/angers-49000/900001",
        "annonces/achat/bureaux/angers-49000/900001",
        "annonces/location/maison/angers-49000/900001",
        "annonces/achat/maison/angers-49000",
        "annonces/achat/maison/angers-49000/900001/photos",
        "actualites-du-reseau/une-actualite-inventee",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert Megagence().read_address(f"https://www.megagence.com/{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="angers",
        postcode="49000",
        price=215_000,
        condo_fees=1_380,
        living_area=64.5,
        rooms=3,
        bedrooms=2,
        single_level=True,
        parking_spaces=2,
        storage_rooms=frozenset({StorageRoom.CELLAR}),
        floor=4,
        lift=True,
        energy_class=EnergyClass.C,
        ghg_class=EnergyClass.B,
        year_built=1972,
        seller=Seller.PROFESSIONAL,
    )
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}
    assert (draft.external_id, draft.url) == ("900001", FLAT)
    assert draft.title == "Trois pièces inventé & lumineux"
    assert draft.published_at is None
    assert draft.photos == (
        "https://cdn.megagence.com/bien-photo/9/00/900001/aaaa/rg_nobn-2.jpg",
        "https://cdn.megagence.com/bien-photo/9/00/900001/bbbb/g.jpg",
    )


def test_the_area_of_a_plot_is_never_one_to_live_in():
    assert read(PLOT, "plot.html").known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="saint herblain",
        postcode="44800",
        price=77_500,
        land_area=1_640,
        seller=Seller.PROFESSIONAL,
    )
    without = read(PLOT, "plot.html", ("<li>Surface Terrain : 1640m²</li>", "")).known
    assert (without.living_area, without.land_area) == (None, 1_640)


def test_a_house_has_land_and_one_level_or_more():
    known = read(
        HOUSE,
        "flat.html",
        ("Etage : 4", "Surface Terrain : 512m²"),
        ("Nombre de niveaux : 1", "Nombre de niveaux : 2"),
        ("Digicode", "Piscine"),
    ).known
    assert (known.kind, known.living_area, known.land_area) == (Kind.HOUSE, 64.5, 512)
    assert (known.single_level, known.pool) == (None, True)
    alone = read(HOUSE, "flat.html", ("Digicode", "Piscine")).known
    assert alone.single_level is None, "« 1 » may be the floor above the ground"


def test_what_the_site_shows_without_settling_it_is_left_to_the_text():
    flat, plot = read(FLAT, "flat.html").known, read(PLOT, "plot.html").known
    assert plot.garden is None  # « Jardin », on a bare plot
    assert flat.outdoor_spaces is None  # « Balcon / Terrasse »
    assert flat.bathrooms is None  # « Salles de bain : 1 », and a shower room in the text
    assert (flat.latitude, flat.longitude) == (None, None)  # the centre of Angers


def test_a_title_that_only_names_the_kind_is_left_out():
    assert read(PLOT, "plot.html").title == ""
    named = read(PLOT, "plot.html", (">TERRAIN<", ">Terrain à deux pas du bourg<"))
    assert named.title == "Terrain à deux pas du bourg"


def test_the_description_is_whole_but_for_the_hidden_address_of_the_agent():
    lines = read(FLAT, "flat.html").description.splitlines()
    assert lines[:2] == [
        "Appartement inventé, avec un balcon.",
        "Une salle de bains, une salle d'eau.",
    ]
    assert lines[-1].endswith("E-mail : - EI")


def test_a_text_of_several_paragraphs_is_not_cut():
    draft = read(PLOT, "plot.html", ("Terrain inventé.<br />", "Terrain inventé.</p>\n<p>"))
    assert draft.description == "Terrain inventé.\nLibre de constructeur."


def test_a_list_written_by_the_agent_is_not_the_one_of_the_site():
    listed = "<ul><li>Ascenseur</li><li>Nombre de pièces : 9</li></ul>"
    known = read(PLOT, "plot.html", ("Libre de constructeur.", listed)).known
    assert (known.lift, known.rooms) == (None, None)


def test_a_price_on_request_is_left_out():
    on_request = '<span class="no-price">Nous contacter pour le prix</span>'
    price = '<span itemprop="price">\n77 500\n</span>'
    assert read(PLOT, "plot.html", (price, on_request)).known.price is None


def test_a_class_that_is_not_a_letter_is_left_out():
    known = read(FLAT, "flat.html", ("/C/142/B/9/", "/C/142/NC/0/")).known
    assert (known.energy_class, known.ghg_class) == (EnergyClass.C, None)


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize("banner", ["\n  Vendu\n", "VENDUE", "Sous compromis", "Sous offre"])
def test_a_banner_says_that_the_home_is_sold(banner):
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", (">Exclusivité</div>", f">{banner}</div>"))


@pytest.mark.parametrize("banner", ["Vendu loué", "Nouveauté", ""])
def test_any_other_banner_leaves_it_for_sale(banner):
    draft = read(FLAT, "flat.html", (">Exclusivité</div>", f">{banner}</div>"))
    assert draft.known.price == 215_000


@pytest.mark.parametrize(
    "url",
    ["https://www.megagence.com/", f"{LISTINGS}/achat/parking/angers-49000/900001"],
)
def test_a_listing_that_leads_elsewhere_is_gone_and_not_said_to_be_sold(url):
    with pytest.raises(PageGoneError) as gone:
        read(url, "flat.html")
    assert gone.type is PageGoneError


@pytest.mark.parametrize(
    "change",
    [
        ('class="prop-details-infosbar-price"', 'class="amount"'),
        ('itemprop="price"', 'itemprop="amount"'),
        ("<p>Terrain inventé.<br />\nLibre de constructeur.</p>", ""),
        ("<ul>", "<ol>"),
        ("Référence : 900002", "Référence : 900009"),  # the features of another home
    ],
)
def test_a_page_of_another_shape_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        read(PLOT, "plot.html", change)


def test_features_that_make_no_sense_are_left_out_alone():
    known = read(
        FLAT,
        "flat.html",
        ("Surface : 64.5m²", "Surface : -"),
        ("Nombre de pièces : 3", "Nombre de pièces"),
        ("Année de construction : 1972", "Année de construction : 0"),
        ("Etage : 4", "Etage : dernier"),
    ).known
    assert (known.living_area, known.rooms, known.year_built, known.floor) == (None,) * 4
    assert (known.price, known.bedrooms) == (215_000, 2)


def test_a_page_written_to_slow_scout_down_is_read_at_once():
    start = time.process_time()
    fees = "charges courantes annuelles moyennes de copropriété sont de "
    known = read(
        FLAT,
        "flat.html",
        ("Appartement inventé", fees * 5_000 + "1" * 300_000),
        ("Digicode", " : " * 100_000),
    ).known
    assert (known.condo_fees, known.price) == (1_380, 215_000)
    assert Megagence().read_address(f"{LISTINGS}/achat/maison/{'-49000' * 5_000}/x") is None
    in_time(time.process_time() - start, 5)
