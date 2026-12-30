"""Espaces Atypiques, on invented pages that have the bones of the real ones."""

import asyncio
import time
from pathlib import Path

import pytest

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.geo import load_towns
from scout.core.listing import (
    Condition,
    EnergyClass,
    Facts,
    Kind,
    ListingDraft,
    Origin,
    OutdoorSpace,
    SaleForm,
    Seller,
    Transaction,
)
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Page, Target
from scout.search.sources.espaces_atypiques import EspacesAtypiques
from tests.patience import in_time

PAGES = Path(__file__).parents[2] / "fixtures" / "espaces_atypiques"
HOME = "https://www.espaces-atypiques.com"
FLAT = f"{HOME}/ventes/49000-angers-maison-perchee-inventee-test1/"
HOUSE = f"{HOME}/ventes/49124-saint-barthelemy-danjou-longere-inventee-test2/"

# What changes in the page of a flat that is sold, or about to be.
FILED_AS_SOLD = ("statut-offre-en-cours", "statut-offre-vendu")
SHOWN_AS_SOLD = ("\t\t312 000 €\t</span>", "\t\tVendu\t</span>")
WITHOUT_ITS_PRICE = ("\tPrix de vente\t", "\tHonoraires\t")
FILED_UNDER_OFFER = ("statut-offre-en-cours", "statut-offre-en-cours statut-offre-sous-offre")
SHOWN_UNDER_OFFER = ('class="upc">\n', 'class="upc">\n<span class="upc">Sous offre</span>\n')


def read(url: str, name: str, *changes: tuple[str, str]) -> ListingDraft:
    """The invented page, once changed the way a site could."""
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return EspacesAtypiques().read_page(Page(url, text))


# --- The list -------------------------------------------------------------------


def test_a_survey_follows_the_lists_of_sales_and_keeps_the_most_recent_last():
    asked = []

    class Door:
        async def file(self, url: str) -> bytes:
            asked.append(url)
            name = "sitemap_index.xml" if url.endswith("index.xml") else "sitemap.xml"
            return (PAGES / name).read_bytes()

    around_angers = frozenset({"49007", "49267"})
    flats = Scope((Zone(frozenset({Kind.APARTMENT}), around_angers),))
    found = asyncio.run(EspacesAtypiques().discover(Target(flats, load_towns()), Door()))
    # A title does not tell the kind: « maison perchée » is a flat. The house is kept too, for
    # its page to tell.
    assert [lead.url for lead in found.leads] == [FLAT, HOUSE]
    assert (found.listed, found.unplaced) == (4, 1)
    assert asked == [
        f"{HOME}/{name}.xml" for name in ("sitemap_index", "vente-sitemap", "vente-sitemap2")
    ]


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "city", "postcode", "towns"),
    [
        ("44000-nantes-", "nantes", "44000", ["Nantes"]),
        (  # its apostrophe is lost
            "49124-saint-barthelemy-danjou-",
            "saint barthelemy danjou",
            "49124",
            ["Saint-Barthélemy-d'Anjou"],
        ),
        (  # Gennes is a part of it
            "49350-gennes-val-de-loire-",
            "gennes val de loire",
            "49350",
            ["Gennes-Val-de-Loire"],
        ),
        ("69003-lyon-", "lyon", "69003", ["Lyon 3e Arrondissement"]),
        ("44000-", None, "44000", ["Nantes"]),
        ("", None, None, []),  # the oldest ones
    ],
)
def test_the_longest_name_of_a_town_of_the_postcode_parts_it_from_the_title(
    start, city, postcode, towns
):
    url = f"{HOME}/ventes/{start}loft-invente-test3/"
    draft = EspacesAtypiques().read_address(url)
    known = draft.known
    assert (draft.source, draft.url) == ("espaces_atypiques", url)
    assert draft.external_id == f"{start}loft-invente-test3"
    assert (known.city, known.postcode, known.kind) == (city, postcode, None)
    assert [town.name for town in load_towns().of(known)] == towns
    assert known.transaction is Transaction.SALE
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


def test_two_homes_may_have_the_same_number():
    homes = ("44000-nantes-loft-invente-test9", "49000-angers-loft-invente-test9")
    leads = [EspacesAtypiques().read_address(f"{HOME}/ventes/{home}/") for home in homes]
    assert [lead.external_id for lead in leads] == list(homes)


def test_a_listing_keeps_its_identifier_however_its_address_is_written():
    """« m² » is « m%c2%b2 » in the list, and may come back in capitals."""
    written = ("loft-de-90-m%c2%b2-test3/", "loft-de-90-m%C2%B2-test3")
    leads = [EspacesAtypiques().read_address(f"{HOME}/ventes/{one}") for one in written]
    assert {lead.external_id for lead in leads} == {"loft-de-90-m²-test3"}


@pytest.mark.parametrize(
    "path",
    [
        "/ventes/",
        "/ventes/maison/",
        "/ventes/maison/49-maine-et-loire/",
        "/ventes/44000-nantes-loft-invente-test3/?vue=carte",
        "/en/for-sale/44000-nantes-invented-loft-test3/",  # the same home
        "/pro/ventes/44000-nantes-bureaux-inventes-test4/",
        "/locations/44000-nantes-loft-invente-test5/",
        "/biens-vendus/",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert EspacesAtypiques().read_address(f"{HOME}{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        condition=Condition.RENOVATED,
        city="ANGERS",
        postcode="49000",
        latitude=47.4736,
        longitude=-0.5542,
        price=312_000,
        condo_fees=1_150,
        living_area=84.5,
        rooms=4,
        bedrooms=2,
        bathrooms=2,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY, OutdoorSpace.TERRACE}),
        parking_spaces=1,
        floor=3,
        top_floor=True,
        energy_class=EnergyClass.C,
        ghg_class=EnergyClass.B,
        seller=Seller.PROFESSIONAL,
    )
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}
    assert draft.external_id == EspacesAtypiques().read_address(FLAT).external_id
    assert draft.title == "Maison perchée inventée & son balcon"
    assert f"{draft.published_at:%Y-%m-%d}" == "2026-11-05"
    assert [photo.rsplit("/", 1)[1] for photo in draft.photos] == ["a.jpg", "b-1680x1120.jpg"]
    assert draft.description.splitlines() == [
        "Appartement inventé en duplex, au troisième étage d’un immeuble de caractère.",
        "Séjour sous verrière,",
        "puis deux chambres.",
        "Les informations sur les risques auxquels ce bien est exposé sont disponibles sur le site"
        " Géorisques.",
    ]


def test_a_house_is_read_whole():
    assert read(HOUSE, "house.html").known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        condition=Condition.RENOVATED,
        city="SAINT BARTHELEMY D'ANJOU",
        postcode="49124",
        latitude=47.4741,
        longitude=-0.4826,
        price=468_000,
        living_area=142,
        land_area=980,
        rooms=7,
        bedrooms=4,
        bathrooms=1,
        garden=True,
        pool=True,
        parking_spaces=2,
        seller=Seller.PROFESSIONAL,
    )


def test_the_photos_are_those_of_its_own_gallery():
    another = '<a class="rsImg" href="https://www.espaces-atypiques.com/other.jpg"></a>'
    draft = read(FLAT, "flat.html", ('<div id="annonce-contact">', f"<div>{another}"))
    assert [photo.rsplit("/", 1)[1] for photo in draft.photos] == ["a.jpg", "b-1680x1120.jpg"]


def test_the_area_of_a_plot_is_not_one_to_live_in():
    plot = ("type-de-bien-maison", "type-de-bien-terrain")
    known = read(HOUSE, "house.html", plot).known
    assert (known.kind, known.land_area, known.living_area) == (Kind.LAND, 980, None)
    known = read(HOUSE, "house.html", plot, (">Terrain<", ">Façade<")).known
    assert (known.land_area, known.living_area) == (142, None)


@pytest.mark.parametrize(
    ("filed", "kind"),
    [
        ("type-de-bien-immeuble usage-residentiel", Kind.BUILDING),
        ("type-de-bien-immeuble usage-professionnel", Kind.OTHER),  # offices
        ("type-de-bien-bureau usage-professionnel", Kind.OTHER),
        ("type-de-bien-peniche usage-residentiel", None),  # for the user to say
    ],
)
def test_the_kind_is_the_one_that_the_site_files_a_home_under(filed, kind):
    change = ("type-de-bien-appartement usage-residentiel", filed)
    assert read(FLAT, "flat.html", change).known.kind is kind


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (("Étage : 3", "Étage : 2"), (2, None)),
        (("Étage : 3", "Ascenseur"), (None, None)),
        (("3 étages dans", "1 cave dans"), (3, None)),
    ],
)
def test_below_the_last_floor_a_duplex_may_still_reach_the_roof(change, expected):
    known = read(FLAT, "flat.html", change).known
    assert (known.floor, known.top_floor) == expected


def test_a_house_is_on_no_floor():
    house = ("type-de-bien-appartement", "type-de-bien-maison")
    known = read(FLAT, "flat.html", house).known
    assert (known.kind, known.floor, known.top_floor) == (Kind.HOUSE, None, None)


def test_the_agency_may_say_that_a_flat_is_the_last_one_up():
    tag = ("hashtag-duplex", "hashtag-appartement-dernier-etage")
    known = read(FLAT, "flat.html", tag, ("Étage : 3", "Étage : 2")).known
    assert (known.floor, known.top_floor) == (2, True)


def test_a_home_to_renovate_may_need_paint_or_a_roof():
    change = ("hashtag-appartement-renove", "hashtag-appartement-a-renover")
    assert read(FLAT, "flat.html", change).known.condition is None


def test_a_home_sold_with_its_tenant_is_told_apart():
    known = read(FLAT, "flat.html", ("Bail en cours : Non", "Bail en cours : Oui")).known
    assert known.sale_forms == {SaleForm.TENANTED}


@pytest.mark.parametrize("label", ["400-vente-interactive", "vente-interactive"])
def test_the_price_of_an_interactive_sale_is_the_first_bid(label):
    known = read(FLAT, "flat.html", ("hashtag-duplex", f"hashtag-{label}")).known
    assert (known.price, known.sale_forms) == (None, {SaleForm.AUCTION})


@pytest.mark.parametrize(
    "change",
    [
        ('312 000 <small class="font-ml">€</small>', "Nous consulter"),
        ("\tPrix de vente\t", "\tMise à prix\t"),  # the first bid of an auction
    ],
)
def test_only_the_price_of_the_sale_is_one(change):
    known = read(FLAT, "flat.html", change).known
    assert (known.price, known.living_area) == (None, 84.5)


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [
        (FILED_AS_SOLD, SHOWN_AS_SOLD, WITHOUT_ITS_PRICE),  # what the site does
        (SHOWN_AS_SOLD, WITHOUT_ITS_PRICE),
        (FILED_AS_SOLD, WITHOUT_ITS_PRICE),
        (FILED_UNDER_OFFER, SHOWN_UNDER_OFFER),  # what the site does: the price stays
        (SHOWN_UNDER_OFFER,),
        (SHOWN_UNDER_OFFER, ("Sous offre", "Sous compromis")),
    ],
)
def test_a_home_that_can_no_longer_be_bought_is_gone(changes):
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", *changes)


@pytest.mark.parametrize(
    "change",
    [
        FILED_AS_SOLD,  # and shown with its price
        ("statut-offre-en-cours", "statut-offre-exclusivite"),  # what does it mean?
        ('<h1 class="annonce-title font1">Maison perchée', '<h1 class="annonce-title">Vendu loué'),
        ("Appartement inventé en duplex", "Vendu"),
    ],
)
def test_a_doubt_never_makes_a_home_sold(change):
    assert read(FLAT, "flat.html", change).known.price == 312_000


def test_a_page_that_no_longer_says_whether_a_home_is_sold_is_noted(caplog):
    read(FLAT, "flat.html")
    assert not caplog.records
    known = read(FLAT, "flat.html", ("statut-offre-en-cours ", "")).known
    assert known.price == 312_000
    assert "says less than usual" in caplog.text


def test_a_listing_taken_down_leads_elsewhere():
    with pytest.raises(PageGoneError):
        read(f"{HOME}/ventes/", "flat.html")


@pytest.mark.parametrize("change", [("type-vente", "type-bien"), ("infos-cles", "chiffres")])
def test_a_page_of_another_shape_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        read(HOUSE, "house.html", change)


@pytest.mark.parametrize(
    "change",
    [
        ('"RealEstateListing"', '"Thing"'),
        ('"RealEstateListing",', '"RealEstateListing"'),  # no JSON any more
        ('"mainEntity":{', '"mainEntity":[],"x":{'),
        ('"geo":{', '"geo":7,"x":{'),
        ('"latitude":47.4736', '"latitude":{"a":1}'),
    ],
)
def test_the_essential_is_read_without_the_structured_data(change):
    draft = read(FLAT, "flat.html", change)
    known = draft.known
    assert (known.price, known.living_area, known.rooms, known.city) == (312_000, 84.5, 4, "ANGERS")
    assert (known.latitude, known.longitude) == (None, None)
    assert draft.description.startswith("Appartement inventé")


def test_the_description_is_in_the_structured_data_too():
    draft = read(FLAT, "flat.html", ('id="annonce-description"', 'id="texte"'))
    assert draft.description == "Texte des moteurs de recherche."


def test_a_page_of_figures_is_read_at_once():
    start = time.process_time()
    known = read(
        FLAT,
        "flat.html",
        ("Taxe foncière : 1 020 €", "1" * 300_000),
        ("12 lots de copropriété", "12345 " * 50_000),
    ).known
    assert (known.price, known.living_area, known.city) == (312_000, 84.5, "ANGERS")
    in_time(time.process_time() - start, 5)
