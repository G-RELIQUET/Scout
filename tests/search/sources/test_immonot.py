"""Immonot, on invented pages that have the bones of the real ones."""

import asyncio
from pathlib import Path

import pytest

from scout.core.errors import PageGoneError, SiteChangedError, SoldError
from scout.core.geo import load_towns
from scout.core.listing import (
    FACT_NAMES,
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
from scout.search.sources.base import Page, Target
from scout.search.sources.immonot import Immonot

PAGES = Path(__file__).parents[2] / "fixtures" / "immonot"
SITE = "https://www.immonot.com"
SALES = f"{SITE}/immobilier-notaire/detail"
AUCTIONS = f"{SITE}/immobilier-vente-interactive/detail"
ANGERS = "49000-angers-maine-et-loire.html"
HOUSE = f"{SALES}/0000099999__w1/achat-maison-a-vendre-{ANGERS}"
FLAT = f"{SALES}/l999999999/achat-appartement-a-vendre-44000-nantes-loire-atlantique.html"
PLOT = f"{SALES}/0000099999_44000-1/achat-terrain-a-batir-a-vendre-44400-reze-loire-atlantique.html"
FILES = {HOUSE: "house.html", FLAT: "flat.html", PLOT: "plot.html"}


def read(url: str, *changes: tuple[str, str], name: str = "") -> ListingDraft:
    """The invented page, once changed the way a site could."""
    text = (PAGES / (name or FILES[url])).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return Immonot().read_page(Page(url, text))


# --- The list -------------------------------------------------------------------


def test_a_survey_reads_the_lists_of_homes_and_no_other():
    files = {
        f"{SITE}/sitemap.xml": "index.xml",
        f"{SITE}/sitemap/annonce_detail_ancien/chunk-1.xml": "sitemap.xml",
    }

    class Door:
        async def file(self, url: str) -> bytes:
            return (PAGES / files[url]).read_bytes()

    houses_in_angers = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"49007"})),))
    found = asyncio.run(Immonot().discover(Target(houses_in_angers, load_towns()), Door()))
    # The last one is a farm: it may have a house.
    assert [lead.external_id for lead in found.leads] == [
        "0000099999__w1",
        "0000099999_7",
        "0000099999_8",
    ]
    assert (found.listed, found.unplaced) == (6, 0)


@pytest.mark.parametrize(
    ("title", "price"),
    [
        ("Maison à vendre Angers (49000) Maine-et-Loire 6 pièces 132 m² 312 000 €", 312_000),
        ("Maison à vendre Angers (49000) Maine-et-Loire 6 pièces 132 m² 98\u202f500 €", 98_500),
        ("Maison à vendre Angers (49000) Maine-et-Loire 6 pièces 132 m²", None),
        ("", None),
    ],
)
def test_the_list_gives_the_price(title, price):
    lead = Immonot().read_entry(HOUSE, title)
    assert (lead.known.price, lead.known.kind) == (price, Kind.HOUSE)


def test_a_first_payment_or_a_first_bid_is_no_price_in_the_list_either():
    title = "Maison à vendre Angers (49000) Maine-et-Loire 6 pièces 132 m² 40 000 €"
    annuity = f"{SITE}/immobilier-notaire/detail/a1/viager-maison-{ANGERS}"
    auction = f"{AUCTIONS}/a1/achat-maison-en-vente-interactive-{ANGERS}"
    for url in (annuity, auction):
        lead = Immonot().read_entry(url, title)
        assert lead.known.sale_forms and lead.known.price is None


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("words", "kind", "city", "insee"),
    [
        ("maison-a-vendre-49000-angers-maine-et-loire", Kind.HOUSE, "angers", "49007"),
        (
            "propriete-a-vendre-93200-saint-denis-seine-saint-denis",
            Kind.HOUSE,
            "saint denis",
            "93066",
        ),
        (
            "appartement-a-vendre-75006-paris-6e-arrondissement-paris",
            Kind.APARTMENT,
            "paris 6e arrondissement",
            "75106",
        ),
        (
            "immeuble-a-vendre-36700-chatillon-sur-indre-indre",
            Kind.BUILDING,
            "chatillon sur indre",
            "36045",
        ),
        (
            "terrain-a-batir-a-vendre-47300-villeneuve-sur-lot-lot-et-garonne",
            Kind.LAND,
            "villeneuve sur lot",
            "47323",
        ),
        (
            "terrain-de-loisirs-bois-etangs-a-vendre-44400-reze-loire-atlantique",
            Kind.LAND,
            "reze",
            "44143",
        ),
        ("maison-a-vendre-44400-reze", Kind.HOUSE, "reze", "44143"),  # no department some day
    ],
)
def test_the_department_that_ends_an_address_is_no_part_of_the_town(words, kind, city, insee):
    url = f"{SALES}/1/achat-{words}.html"
    draft = Immonot().read_address(url)
    known = draft.known
    assert (draft.source, draft.url, known.kind, known.city) == ("immonot", url, kind, city)
    assert [town.insee for town in load_towns().of(known)] == [insee]
    assert (known.transaction, known.sale_forms) == (Transaction.SALE, None)
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


@pytest.mark.parametrize("word", ["bien-agricole", "propriete-viticole", "divers"])
def test_a_word_that_does_not_tell_the_kind_leaves_it_open(word):
    known = Immonot().read_address(f"{SALES}/1/achat-{word}-a-vendre-{ANGERS}").known
    assert (known.kind, known.city, known.postcode) == (None, "angers", "49000")


@pytest.mark.parametrize(
    "reference",
    ["0000099999_49000-1", "0000099999__w1234567890", "4000099990000001", "l999999999"],
)
def test_the_reference_takes_many_forms(reference):
    draft = Immonot().read_address(f"{SALES}/{reference}/achat-maison-a-vendre-{ANGERS}")
    assert draft.external_id == reference


ANNUITY = f"{SALES}/0000099999__w1/viager-maison-{ANGERS}"
AUCTION = f"{AUCTIONS}/01EXEMPLE/achat-maison-en-vente-interactive-{ANGERS}"


@pytest.mark.parametrize(
    ("url", "form"), [(ANNUITY, SaleForm.LIFE_ANNUITY), (AUCTION, SaleForm.AUCTION)]
)
def test_an_address_tells_a_sale_that_is_not_ordinary(url, form):
    known = Immonot().read_address(url).known
    assert known.sale_forms == {form}
    assert (known.kind, known.city, known.postcode) == (Kind.HOUSE, "angers", "49000")


@pytest.mark.parametrize(
    "path",
    [
        f"immobilier-notaire/detail/1/location-maison-{ANGERS}",
        f"immobilier-notaire/detail/1/achat-garage-et-parking-a-vendre-{ANGERS}",
        f"immobilier-notaire/detail/1/achat-fonds-et-ou-murs-commerciaux-a-vendre-{ANGERS}",
        f"immobilier-notaire/detail/1/viager-fonds-et-ou-murs-commerciaux-{ANGERS}",
        "immobilier-neuf/detail/1/programme-neuf-Ccom_49007_49000-angers-immobilier-neuf.html",
        f"immobilier-notaire/annonces/Ccom_49007_49000/achat-maison-a-vendre-{ANGERS}",
        "immobilier-notaire/annonces.html",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert Immonot().read_address(f"{SITE}/{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_house_is_read_whole():
    """Its notary has an office elsewhere, and other houses follow."""
    draft = read(HOUSE)
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        condition=Condition.GOOD,
        city="Angers",
        postcode="49000",
        insee="49007",
        price=312_000,
        living_area=132,
        land_area=1_240,
        rooms=6,
        bedrooms=4,
        bathrooms=3,
        garden=True,
        outdoor_spaces=frozenset({OutdoorSpace.TERRACE}),
        orientations=frozenset({Orientation.SOUTH, Orientation.WEST}),
        parking_spaces=3,
        storage_rooms=frozenset({StorageRoom.CELLAR, StorageRoom.ATTIC}),
        energy_class=EnergyClass.C,
        ghg_class=EnergyClass.A,
        heating=frozenset({Heating.WOOD, Heating.ELECTRIC}),
        year_built=1987,
        seller=Seller.PROFESSIONAL,
    )
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}
    assert (draft.external_id, draft.url) == ("0000099999__w1", HOUSE)
    assert draft.title == ""  # the site only has one made of the kind and the town
    assert draft.published_at is None  # nor any date
    assert draft.photos == tuple(
        "https://cdn.notariat.services/immonot/resize-1024/jpg/exemple"
        f"/maison-en-vente-angers-49000-00{number}.webp"
        for number in (1, 2)
    )
    assert draft.description.splitlines() == [
        "Maison inventée, sur deux niveaux.",
        "Au rez-de-chaussée : une entrée & un séjour.",
        "",
        "Dépendances.",
    ]


def test_a_flat_is_read_whole():
    """Without the land of its building, nor a condition that may mean anything."""
    assert read(FLAT).known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="Nantes",
        postcode="44000",
        insee="44109",
        price=215_000,
        condo_fees=1_250,
        living_area=64,
        rooms=3,
        bedrooms=2,
        bathrooms=1,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY}),
        floor=4,
        lift=True,
        energy_class=EnergyClass.D,
        ghg_class=EnergyClass.E,
        heating=frozenset({Heating.GAS}),
        seller=Seller.PROFESSIONAL,
    )


def test_a_plot_is_read_whole():
    assert read(PLOT).known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="Rezé",
        postcode="44400",
        insee="44143",
        price=78_000,
        land_area=640,
        seller=Seller.PROFESSIONAL,
    )


def test_a_ground_floor_says_nothing():
    """The site puts everything there, plots of land included, when nobody said better."""
    assert read(FLAT, ("4e étage", "Rez-de-chaussée")).known.floor is None


def test_the_area_of_a_plot_is_not_an_area_to_live_in():
    known = read(PLOT, ("Étage</p>", "Surface habitable</p>"), ("Rez-de-chaussée", "640 m²")).known
    assert (known.living_area, known.land_area) == (None, 640)


@pytest.mark.parametrize("url", [ANNUITY, AUCTION])
def test_a_first_payment_or_a_first_bid_is_no_price(url):
    known = read(url, name="house.html").known
    assert (known.price, known.living_area) == (None, 132)
    assert known.sale_forms == Immonot().read_address(url).known.sale_forms


def test_the_button_under_the_text_of_an_auction_is_no_part_of_it():
    button = '<a href="https://encheres.example/1"><p>Afficher tout le descriptif</p></a>'
    draft = read(
        AUCTION, ("Dépendances. </div>", f"Dépendances… {button}</div>"), name="house.html"
    )
    assert draft.description.endswith("Dépendances…")


TICKED = (
    '<div class="page-content"><div class="page-title"> Les + </div>'
    "<ul><li><p>{}</p></li></ul></div><main"
)


@pytest.mark.parametrize(
    ("word", "stated"),
    [
        ("Terrasse", {"outdoor_spaces": frozenset({OutdoorSpace.TERRACE})}),
        ("Loggia", {"outdoor_spaces": frozenset({OutdoorSpace.LOGGIA})}),
        ("Balcon", {"outdoor_spaces": frozenset({OutdoorSpace.BALCONY})}),
        ("Chauffage collectif", {"heating": frozenset({Heating.COLLECTIVE})}),
        ("Cave", {"storage_rooms": frozenset({StorageRoom.CELLAR})}),
        ("Sous-sol", {"storage_rooms": frozenset({StorageRoom.BASEMENT})}),
        ("Grenier", {"storage_rooms": frozenset({StorageRoom.ATTIC})}),
        ("Jardin", {"garden": True}),
        ("Piscine", {"pool": True}),
        ("Parking/garage", {"parking": True}),
        ("Cuisine", {}),
    ],
)
def test_what_is_ticked_is_a_yes_and_the_rest_is_not_stated(word, stated):
    known = read(PLOT, ("Étage</p>", "WC</p>"), ("<main", TICKED.format(word))).known
    names = ("outdoor_spaces", "storage_rooms", "garden", "pool", "parking", "lift", "heating")
    assert {name: getattr(known, name) for name in names} == dict.fromkeys(names) | stated


def test_a_heating_may_be_shared_and_a_balcony_may_only_have_a_size():
    """« Type de chauffage : Gaz » and the box « Chauffage collectif » speak of the same one."""
    assert read(FLAT, ("Balcon", "Chauffage collectif")).known.heating == {
        Heating.GAS,
        Heating.COLLECTIVE,
    }
    known = read(PLOT, ("Étage</p>", "Surface du balcon</p>")).known
    assert known.outdoor_spaces == {OutdoorSpace.BALCONY}


def test_the_rest_of_the_page_speaks_of_other_homes():
    elsewhere = (
        "<div><p>Surface habitable</p><p>999 m²</p></div><ul><li>Piscine</li></ul>"
        "<dl><dt>charges prévisionnelles annuelles</dt><dd>9 999 €</dd></dl>"
    )
    other = 'id="autres-annonces">'
    assert read(HOUSE, (other, other + elsewhere)).known == read(HOUSE).known


@pytest.mark.parametrize(
    ("change", "postcode"),
    [
        (("postCode=49000", "postCode=49100"), "49000"),
        (('"postalCode": "49000"', '"postalCode": "49100"'), "49100"),
    ],
)
def test_two_postcodes_that_disagree_leave_the_town_to_its_name(change, postcode):
    known = read(HOUSE, change).known
    assert (known.city, known.postcode, known.insee) == ("Angers", postcode, None)


@pytest.mark.parametrize("shown", ["0 €", "Prix sur demande"])
def test_a_price_on_request_is_left_out(shown):
    known = read(PLOT, ('"78000"', '"0"'), ("78 000 €", shown)).known
    assert (known.price, known.land_area) == (None, 640)


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize("status", ["SoldOut", "OutOfStock", "Discontinued"])
def test_a_home_that_can_no_longer_be_bought_is_gone(status):
    with pytest.raises(SoldError):
        read(HOUSE, ("InStock", status))


@pytest.mark.parametrize(
    "url", [f"{SITE}/immobilier-notaire/annonces/achat-maison-a-vendre.html", f"{SITE}/"]
)
def test_a_listing_taken_down_leads_to_another_page(url):
    with pytest.raises(PageGoneError):
        read(url, name="house.html")


@pytest.mark.parametrize(
    "change",
    [
        ("Caractéristiques", "Le bien"),
        ('class="page-title"', 'class="title"'),
        ('class="page-content"', 'class="content"'),
        ("<p", "<span"),
    ],
)
def test_a_page_of_another_shape_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        read(PLOT, change)


def essential(draft: ListingDraft) -> tuple:
    """What a person looks at first."""
    known = draft.known
    place = known.city.lower(), known.postcode, load_towns().of(known)
    figures = known.price, known.living_area, known.rooms
    return place, figures, draft.description.split(), draft.photos


@pytest.mark.parametrize(
    "change",
    [
        ("application/ld+json", "text/plain"),
        ('"BuyAction"', '"Thing"'),
        ('"@graph": [', '"@graph": [null, 7], "x": ['),
    ],
)
def test_the_essential_is_read_without_the_data_for_search_engines(change, caplog):
    assert essential(read(HOUSE, change)) == essential(read(HOUSE))
    assert "says less than usual" in caplog.text


@pytest.mark.parametrize(
    "change",
    [
        ('"price": "312000",\n', '"price": null,\n'),
        ('"location": {', '"location": [], "x": {'),
        ('"object": {', '"object": "?", "x": {'),
        ("hero-detail-content-prix-title", "price"),
        ("whitespace-pre-line", "text"),
        ("codeInsee=", "code="),
    ],
)
def test_what_one_place_loses_is_read_in_another(change):
    assert essential(read(HOUSE, change)) == essential(read(HOUSE))


@pytest.mark.parametrize(
    "change",
    [
        ("6 pièces</p>", "Studio</p>"),
        ("1 salle de bain<", "Oui<"),
        ("2 salles d'eau<", "<"),
        ("Sud-Ouest", "Traversant"),
        ("1987", "XVIIIe siècle"),
        ('data-dpe-classe="C"', 'data-dpe-classe=""'),
        (">Bois<", ">Radiateur<"),
        ("<figcaption", "<p"),
        ("codeInsee=49007", "codeInsee="),
    ],
)
def test_a_field_with_something_else_in_it_only_loses_itself(change):
    whole, known = read(HOUSE).known, read(HOUSE, change).known
    lost = {name for name in FACT_NAMES if getattr(known, name) != getattr(whole, name)}
    assert len(lost) == (2 if change[0] == "<figcaption" else 1)
    assert known.price == 312_000
