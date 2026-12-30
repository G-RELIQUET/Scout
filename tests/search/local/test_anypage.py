"""The page of any listing, on invented pages: one file for each way to write one.

``rows.html``: a table, a gallery, two scales of classes, then other homes.
``icons.html``: figures before their names, no postcode with the town, classes as pictures.
``data.html``: structured data, and a text that a script reveals.
``lost.html``: an old site, that lost its accents in its own encoding.
"""

import re
from pathlib import Path
from time import process_time

import pytest

from scout.core.errors import NoHomeError, SiteChangedError, SoldError
from scout.core.listing import (
    Channel,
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
from scout.search.local.anypage import left_to_read, read_any
from scout.search.sources.base import CHANGED, GONE, Page
from tests.patience import in_time

PAGES = Path(__file__).parents[2] / "fixtures" / "anypage"
SITE = "https://www.agence.example"
HERE = f"{SITE}/bien/7"
TITLE = "Maison 5 pièces à Rezé (44400)"
PRICE = "<p>250 000 €</p>"
SIZE = "<p>Surface habitable : 112 m²</p>"


def read(url: str, name: str) -> ListingDraft:
    text = (PAGES / name).read_text(encoding="utf-8")
    return read_any(Page(url, text), source="agence.example", external_id="7")


def page(*pieces: str, title: str = TITLE, head: str = "", url: str = HERE) -> ListingDraft:
    """A small page: its title, then these pieces."""
    text = f"<html><head>{head}</head><body><h1>{title}</h1>{''.join(pieces)}</body></html>"
    return read_any(Page(url, text), source="agence.example", external_id="7")


def data(home: str) -> str:
    return f'<script type="application/ld+json">{home}</script>'


LABELS = [
    ("Superficie habitable", "112 m²", "living_area", 112),
    ("Surface du logement", "112 m²", "living_area", 112),
    ("Surface totale du terrain", "640 m²", "land_area", 640),
    ("Taille du terrain", "640 m²", "land_area", 640),
    ("Superficie cadastrale", "640 m²", "land_area", 640),
    ("Surface jardin", "79 m²", "garden_area", 79),
    ("Pièces principales", "5", "rooms", 5),
    ("Chambres", "4 ch.", "bedrooms", 4),
    ("Montant annuel des charges", "1 200 €", "condo_fees", 1_200),
    ("Charges prévisionnelles annuelles", "1 200 €", "condo_fees", 1_200),
    ("Étiquette énergie", "D", "energy_class", EnergyClass.D),
    ("Bilan carbone", "B", "ghg_class", EnergyClass.B),
    ("État du logement", "À rénover", "condition", Condition.MAJOR_WORKS),
    ("Système de chauffage", "Gaz", "heating", {Heating.GAS}),
    ("Exposition principale", "Sud", "orientations", {Orientation.SOUTH}),
    ("Présence d'un ascenseur", "Oui", "lift", True),
]
"""How sites name the same thing. Leboncoin and SeLoger have their own words too."""


# --- Whole pages ----------------------------------------------------------------


def test_an_old_site_may_put_its_whole_page_in_a_form():
    search = "<form><p>Prix : 99 000 €</p></form>"
    text = f"<body>{search}<form id='all'><h1>{TITLE}</h1>{PRICE}{SIZE}</form></body>"
    known = read_any(Page(HERE, text), source="agence.example", external_id="7").known
    assert (known.price, known.living_area, known.city) == (250_000, 112, "Rezé")


@pytest.mark.parametrize("hidden", ["<div style='display:none'>{}</div>", "<nav>{}</nav>"])
def test_a_title_that_is_hidden_shows_nothing_of_what_holds_it(hidden):
    twin = hidden.format(f"<h1>{TITLE}</h1><p>99 000 €</p>")
    assert page(twin, PRICE, SIZE).known.price == 250_000


def test_a_table_is_read_whole_and_nothing_of_the_other_homes():
    url = f"{SITE}/bien/maison-5-pieces-reze-7/"
    draft = read(url, "rows.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        city="Rezé",
        postcode="44400",
        price=249_900,
        living_area=112.5,
        land_area=1_240,
        rooms=5,
        bedrooms=4,
        bathrooms=2,
        year_built=1974,
        heating=frozenset({Heating.GAS}),
        orientations=frozenset({Orientation.SOUTH, Orientation.WEST}),
        parking_spaces=3,
        outdoor_spaces=frozenset({OutdoorSpace.TERRACE}),
        energy_class=EnergyClass.D,
        ghg_class=EnergyClass.E,
        seller=Seller.PROFESSIONAL,
    )
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}
    assert (draft.source, draft.external_id) == ("agence.example", "7")
    assert (draft.channel, draft.url, draft.title) == (Channel.SITE, url, "")
    assert draft.description.startswith("À deux pas du tramway")
    assert draft.description.endswith("8 000 € de travaux.")  # and nothing of the legal notice
    uploads = f"{SITE}/wp-content/uploads/2026/10"
    assert draft.photos == (f"{uploads}/facade.jpg", f"{uploads}/sejour.jpg")


def test_figures_before_their_names_are_read_and_the_office_is_not_where_the_home_is():
    draft = read(f"{SITE}/fr/annonce/9001/appartement-angers", "icons.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="Angers",
        postcode="49000",
        price=218_500,
        living_area=68.4,
        rooms=3,
        bedrooms=2,
        bathrooms=1,
        condo_fees=1_140,
        floor=5,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY}),
        storage_rooms=frozenset({StorageRoom.CELLAR}),
        energy_class=EnergyClass.C,
        ghg_class=EnergyClass.B,
        seller=Seller.PROFESSIONAL,
    )
    assert draft.title == "Sous les toits, avec vue sur la Maine"
    assert draft.description.startswith("Au cinquième et dernier étage")
    assert draft.description.endswith("Une cave complète ce bien.")
    photos = "https://cdn.example/biens/9001"
    rooms = ("salon", "cuisine", "chambre")
    assert draft.photos == tuple(f"{photos}/{room}.jpg" for room in rooms)


def test_structured_data_completes_what_the_page_shows():
    draft = read(f"{SITE}/annonces/77", "data.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.HOUSE,
        city="Saint-Herblain",
        postcode="44800",
        price=485_000,  # and not the one of the data
        living_area=141.6,
        land_area=730,
        rooms=6,
        bedrooms=4,
        energy_class=EnergyClass.C,
        ghg_class=EnergyClass.A,
        seller=Seller.PROFESSIONAL,
    )
    assert draft.published_at.isoformat() == "2026-12-04T08:30:00+00:00"
    assert draft.description.startswith("Dessinée en 2008")
    photos = "https://cdn.example/photos"
    assert draft.photos == (f"{photos}/77-1.jpg?w=1200", f"{photos}/77-2.jpg?w=1200")


def test_a_site_that_lost_its_accents_is_read_all_the_same():
    draft = read(f"{SITE}/fiche-12.html", "lost.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="Couëron",
        postcode="44220",
        price=128_000,
        land_area=640,
        seller=Seller.PROFESSIONAL,
    )
    assert draft.title == ""


# --- What belongs to this home --------------------------------------------------


@pytest.mark.parametrize(
    "hidden",
    [
        *(f"<{tag}>99 000 €</{tag}>" for tag in ("nav", "footer", "form", "button", "del", "s")),
        "<select><option>99 000 €</option></select>",
        '<div style="color: red; display: none">99 000 €</div>',
    ],
)
def test_menus_forms_and_old_prices_are_not_read(hidden):
    assert page(hidden, PRICE).known.price == 250_000


@pytest.mark.parametrize(
    "link",
    [
        "/bien/8",
        "/annonces/8/photos-2/",
        "/ventes/8",
        "/detail-8.htm",
        "../maison-nantes-8",
        "https://agence.example/achat/8",
    ],
)
def test_the_small_element_that_leads_to_another_listing_is_left_out(link):
    card = f'<div><p>99 000 €</p><p>Cave : oui</p><a href="{link}">Voir</a></div>'
    known = page(card, PRICE).known
    assert (known.price, known.storage_rooms) == (250_000, None)


def test_what_is_written_in_a_link_to_another_listing_is_left_out():
    known = page(PRICE, '<a href="/bien/8"><p>Surface habitable : 70 m²</p></a>').known
    assert known.living_area is None


@pytest.mark.parametrize(
    "link",
    [
        "#photos",
        "/bien/7/",
        "/biens-a-vendre",
        "/agence/2",
        "https://www.portail.example/annonces/7",
        "/programmes/58-villa-blanche/",
        "mailto:contact@agence.example",
        "http://[/bien/8",
    ],
)
def test_any_other_link_hides_nothing(link):
    known = page(f'<div><p>250 000 €</p><a href="{link}">Voir</a></div><p>99 000 €</p>').known
    assert known.price == 250_000


def test_a_link_to_the_next_listing_beside_the_title_hides_nothing():
    text = f'<div><h1>{TITLE}</h1>{PRICE}<a href="/bien/8">Suivant</a></div><p>99 000 €</p>'
    draft = read_any(Page(HERE, text), source="agence.example", external_id="7")
    assert draft.known.price == 250_000


@pytest.mark.parametrize(
    "title",
    [
        "Nos biens similaires",
        "Annonces similaires",
        "Autres biens à découvrir",
        "Nos autres annonces",
        "Vous aimerez aussi",
        "Vous apprécierez également",
        "Vous pourriez aussi aimer",
        "Ces maisons pourraient vous plaire",
        "Ces maisons pourraient aussi vous plaire",
        "Ces biens pourraient également vous intéresser",
        "Ces annonces peuvent vous intéresser",
        "En découvrir plus",
        "Nos derniers biens vendus",
        "Les biens récemment vendus",
        "Biens déjà vendus",
        "Nos dernières ventes",
        "Nos coups de cœur",
        "Nos coups de coeur",
    ],
)
def test_all_that_follows_the_title_of_other_homes_is_left_out(title):
    others = "<p>Vendu</p><p>Surface habitable : 70 m²</p>"
    assert page(PRICE, f"<h2>{title}</h2>", others).known.living_area is None


@pytest.mark.parametrize("about", ["sur ce bien", "Sur cette maison", "sur ce logement"])
def test_what_there_is_to_discover_may_be_this_very_home(about):
    title = f"<h2>En découvrir plus</h2><h3>{about}</h3>"
    known = page(PRICE, title, SIZE, "<p>5 pièces</p>").known
    assert (known.living_area, known.rooms) == (112, 5)


def test_a_tab_or_a_sentence_is_not_the_title_of_other_homes():
    tab = (
        '<a href="#autres">Biens similaires</a><p>Cette maison pourrait vous plaire ?</p>'
        "<p>Cette annonce peut vous intéresser</p>"
        "<p>En découvrir plus sur cette maison</p>"
    )
    text = (
        "Dans cette maison de famille, vous apprécierez également le séjour, la cuisine ouverte,"
        " la terrasse et le jardin clos de murs, à deux pas des écoles."
    )
    assert page(tab, f"<p>{text}</p>", PRICE).known.price == 250_000


# --- Labels and their values ----------------------------------------------------


@pytest.mark.parametrize(
    "written",
    [
        "<table><tr><th>Surface habitable</th><td>112 m²</td></tr></table>",
        "<dl><dt>Surface habitable (m²)</dt><dd>112</dd></dl>",
        "<ul><li>Surface habitable : 112 m²</li></ul>",
        "<ul><li><span>Surface habitable</span> <strong>112</strong><i>m²</i></li></ul>",
        "<p>Surface habitable <b>112</b><i>m2</i></p>",
        "<p>Surface habitable <b>112</b><i>m\N{REPLACEMENT CHARACTER}</i></p>",
        "<p>112 m² habitables</p>",
        "<p>112 m<sup>2</sup> habitables</p>",
        "<p><b>112 m2</b><i>habitables</i></p>",
        "<p>112.0m² hab.</p>",
        "<p>112 m² hab</p>",
        "<p>Surface : 112 m²</p>",
        "<p>Superficie : 112 m²</p>",
        "<p>112 m²</p><p>5 pièces</p>",
        "<p><b>Surf. hab.</b><i>112 m² env</i></p>",
        "<p>Surface habitable : environ 112 m²</p>",
        "<p>Loi Carrez : 112 m²</p>",
        "<p><b>Surf. Carrez</b><i>112 m²</i></p>",
        "<p>Loi Carrez : 110 m²</p><p>Surface : 112 m²</p>",
        "<a href='javascript:void(0)'><b>112 m²</b><i>Surface habitable Carrez</i></a>",
    ],
)
def test_an_area_is_read_however_it_is_written(written):
    assert page(PRICE, written).known.living_area == 112


@pytest.mark.parametrize(
    "written",
    [
        "<p>Terrain : 10</p>",  # that many for sale
        "<p>1 200 hab.</p>",  # who live in the town
        "<p>120 hab./km²</p>",
        "<p>45 m²/hab.</p>",  # of green spaces, in the town
        "<p><b>45 m²</b><i>/ hab</i></p>",
        "<p>Surface : 112</p>",
        "<p>Surface habitable : 112</p>",
        "<p>Surface habitable : nous consulter</p>",
        "<p><b>Terrain</b> <i>500 m²</i></p><p>5 pièces</p>",
        "<p>Séjour : 40 m²</p>",
        "<p>Surf. totale : 64 m²</p>",  # that of its cellar and its terrace
        '<a href="/guide">Surface habitable : 70 m²</a>',
    ],
)
def test_an_area_of_something_else_is_not_the_one_of_the_home(written):
    known = page(PRICE, written).known
    assert (known.living_area, known.land_area) in {(None, None), (None, 500)}


@pytest.mark.parametrize(
    ("home", "written", "area"),
    [
        ("Maison 5 pièces", "<p>15,3 m² habitables</p>", None),
        ("Maison 5 pièces", "<p>15,3 m² habitables</p><p>Surface : 112 m²</p>", 112),
        ("Maison 5 pièces", "<p>Surface : 34 m²</p>", None),
        ("Maison 5 pièces", "<p>Surface : 35 m²</p>", 35),
        ("Studio", "<p>Surface : 9 m²</p>", 9),
    ],
)
def test_nobody_has_five_rooms_in_the_size_of_one(home, written, area):
    """« 1 grenier : 15,3 m² habitables », among the rooms of a house."""
    assert page(PRICE, written, title=f"{home} à Rezé (44400)").known.living_area == area


def test_the_number_of_a_room_is_not_how_many_there_are():
    rooms = "<p><b>12,8 m²</b><i>Chambre 1</i></p><p><b>10 m²</b><i>Chambre 2</i></p>"
    known = page(PRICE, rooms, "<p>Salle d'eau 1</p>", title="Duplex à Rezé (44400)").known
    assert (known.living_area, known.bedrooms, known.bathrooms) == (None, None, None)
    assert page(PRICE, "<p>Chambres : 2</p>").known.bedrooms == 2
    assert page(PRICE, "<p>Garage 16 m²</p>").known.parking is True


@pytest.mark.parametrize("label", ["Surface terrain", "Surface du terrain"])
def test_the_surface_of_a_plot_needs_no_unit(label):
    assert page(PRICE, f"<p><b>{label}</b><i>480</i></p>").known.land_area == 480


@pytest.mark.parametrize("label", ["Terrain", "1 Terrain", "1 parcelle", "Surface de la parcelle"])
def test_the_land_has_several_names(label):
    assert page(PRICE, f"<p><b>{label}</b><i>480 m²</i></p>").known.land_area == 480


def test_the_garden_is_not_as_large_as_what_comes_before_it():
    rows = "<ul><li><b>1 WC</b><i>2 m²</i></li><li><b>1 Jardin</b>{}</li><li>1 Cave</li></ul>"
    assert page(PRICE, SIZE, rows.format("<i>283 m²</i>")).known.garden_area == 283
    assert page(PRICE, SIZE, rows.format("")).known.garden_area is None


@pytest.mark.parametrize(
    ("title", "written", "area"),
    [
        ("Maison 5 pièces 112m2 à Rezé", "", 112),
        ("Maison 5 pièce(s), 3 chambres, 112 m² à Rezé", "", 112),
        ("Appartement à Rezé", "<p>3 Pièces - 2 Chambres - 62.5m<sup>2</sup></p>", 62.5),
        ("Achat appartement 2 pièce(s) de 48.5 m2", "", 48.5),
        ("Maison 5 pièces, 500 m² de terrain à Rezé", "", None),
        # The page says something else: about the land, or surer than a title.
        ("Maison 5 pièces 112 m² à Rezé", "<p>Surface</p><p>1372 m²</p>", 112),
        ("Maison 5 pièces 112 m² à Rezé", "<p>150 m²</p><p>5 pièces</p>", 150),
        ("Maison 5 pièces 112 m² à Rezé", "<p>Surface habitable : 150 m²</p>", 150),
    ],
)
def test_the_area_just_after_the_rooms_is_the_one_of_the_home(title, written, area):
    assert page(PRICE, written, title=title).known.living_area == area


def test_a_line_that_sums_the_home_up_tells_its_bedrooms():
    known = page(PRICE, "<p>3 pièces | 2 chambres | 62 m²</p>", title="T3 à Rezé").known
    assert (known.rooms, known.bedrooms) == (3, 2)


@pytest.mark.parametrize(
    ("written", "bedrooms", "bathrooms"),
    [
        ("<p><b>3</b><i>chambres</i></p><p><b>2</b><i>salles de bain</i></p>", 3, 2),
        ("<p><i>Chambres</i><b>3</b></p><p><i>Salles de bain</i><b>2</b></p>", 3, 2),
        ("<b>Chambres</b><i>:</i><b>3</b><b>Salles de bain</b><i>:</i><b>2</b>", 3, 2),
        ("<i>5</i><i>Chambres :</i><i>3</i><i>Salles de bain :</i><i>2</i>", 3, 2),
        ("<i>2</i><i>Chambres</i><i>3</i>", None, None),  # which one?
        ("<i>Chambres :</i><i>3</i><i>Salles de bain</i><i>Plan</i>", 3, None),
        ("<p>3 chambres</p><p>Salle(s) d'eau : 1</p><p>2 salles de bains</p>", 3, 3),
        ("<p>1 salle de douche</p><p>1 salle de bains / toilettes</p>", None, 2),
    ],
)
def test_a_value_goes_with_the_closest_label_and_with_a_single_one(written, bedrooms, bathrooms):
    known = page(PRICE, written).known
    assert (known.bedrooms, known.bathrooms) == (bedrooms, bathrooms)


@pytest.mark.parametrize(
    "both",
    [
        "SDB/SDE : 2",
        "Salles de bain/eau : 2",
        "2 salles de bain / d'eau",
        "Salles d'eau/de bain : 2",
    ],
)
def test_a_count_of_both_kinds_of_bathroom_is_the_whole_of_it(both):
    assert page(PRICE, f"<p>{both}</p>").known.bathrooms == 2
    parts = "<p>Salle de bain : 2</p><p>Salle d'eau : 2</p>"  # the same two, under both names
    assert page(PRICE, parts, f"<p>{both}</p>").known.bathrooms == 2


def test_a_list_may_have_a_line_for_each_room():
    rooms = ("1 Chambre", "1 Salle de douche", "1 Salle de douche / toilettes", "1 Chambre")
    listed = "".join(f"<li>{room} <b>9 m²</b></li>" for room in rooms)
    known = page(PRICE, f"<ul>{listed}</ul>").known
    assert (known.bedrooms, known.bathrooms) == (2, 2)
    assert page(PRICE, "<p>3 chambres</p>", f"<ul>{listed}</ul>").known.bedrooms == 3
    twice = "<div><p>1 salle d'eau</p></div><ul><li>1 salle d'eau</li></ul>"  # the same one
    assert page(PRICE, twice).known.bathrooms == 1


@pytest.mark.parametrize(
    ("written", "floor"),
    [
        ("Étage : 2", 2),
        ("Étage : RDC", 0),
        ("Nombre d'étages : 4", None),
        ("Étages : 4", None),
    ],
)
def test_the_floors_of_the_building_are_not_the_one_of_the_flat(written, floor):
    flat = "Appartement 3 pièces à Rezé (44400)"
    assert page(PRICE, f"<p>{written}</p>", title=flat).known.floor == floor
    assert page(PRICE, f"<p>{written}</p>").known.floor is None  # a house has some too


@pytest.mark.parametrize(
    ("written", "fees"),
    [
        ("<p>Charges de copropriété : 1 200 € / an</p>", 1_200),
        ("<p><i>Charges annuelles</i><b>1 200 €</b></p>", 1_200),
        ("<p>Charges mensuelles : 100 €</p>", 1_200),
        ("<p>Charges : 0 € / an</p><p>Charges de copropriété : 1 200 € / an</p>", 1_200),
        ("<p>Charge annuelle : 1 200 €</p>", 1_200),
        ("<p>Charge mensuelle : 100 €</p>", 1_200),
        ("<p>Charges mensuelles : 110 €</p><p>Charges annuelles : 1 200 €</p>", 1_200),
        ("<p>Charges : 1 200 €</p>", None),
    ],
)
def test_fees_are_those_of_a_year_when_the_page_says_the_period(written, fees):
    assert page(PRICE, written).known.condo_fees == fees


@pytest.mark.parametrize(
    ("said", "fees"),
    [
        ("Le montant moyen annuel de la quote-part de charges courantes est de 1 200 €.", 1_200),
        ("Copropriété de 12 lots, charges annuelles : 1 200 EUR.", 1_200),
        ("Quote-part annuelle du budget prévisionnel : 1 200 €", 1_200),
        ("Copropriété de 12 lots. Charges de copropriété : 1 200 €/an.", 1_200),
        ("Copropriété de 12 lots, charges : 1 200 € par an.", 1_200),
        ("Charges courantes : 1 200 €.", None),  # each month, or each year?
        ("Loyer hors charges : 9 600 € par an.", None),
        ("Montant annuel des charges d'énergie : 1 200 €.", None),
        ("Loyer annuel charges comprises : 9 600 €.", None),
        ("Charges annuelles. Taxe foncière : 1 200 €.", None),
    ],
)
def test_the_sentence_of_the_law_tells_the_fees_of_a_year(said, fees):
    assert page(PRICE, f"<p>{TEXT} {said}</p>").known.condo_fees == fees


@pytest.mark.parametrize(
    ("written", "pool"),
    [
        ("<p>Piscine : oui</p>", True),
        ("<p>Piscine : 1</p>", True),
        ("<p><b>Piscine</b><i>32 m²</i></p>", True),
        ("<p>Piscine : non</p>", None),  # or not filled in
        ("<p>Piscine : 0</p>", None),
        ("<p>Piscine : oui</p><p>Piscine : non</p>", None),
        ("<p>Piscine : oui</p><p>Piscine : 0</p>", None),
        ("<p>Piscine</p>", None),
    ],
)
def test_a_box_counts_only_when_it_is_ticked_each_time(written, pool):
    assert page(PRICE, written).known.pool == pool


def test_a_table_of_the_rooms_gives_their_sizes_and_counts_none():
    rooms = ("Salle de bain : 8 m²", "Salle d'eau : 4 m²", "Garage : 40 m²", "Parking : 12 m²")
    for bathrooms in (rooms, ("SDB/SDE : 8 m²", *rooms[2:])):
        known = page(PRICE, *(f"<p>{room}</p>" for room in bathrooms)).known
        assert (known.bathrooms, known.parking_spaces) == (None, None)


@pytest.mark.parametrize(("label", "value", "name", "meant"), LABELS)
@pytest.mark.parametrize(
    "written",
    [
        "<p>{label} : {value}</p>",
        "<ul><li><span>{label}</span><span>{value}</span></li></ul>",
        "<table><tr><th>{label}</th><td>{value}</td></tr></table>",
    ],
)
def test_the_other_words_of_a_label_mean_the_same(written, label, value, name, meant):
    row = written.format(label=label, value=value)
    known = page(PRICE, row, title="Maison à Rezé (44400)").known
    assert getattr(known, name) == meant


def test_the_floor_of_a_flat_has_several_names_too():
    row = "<p>Étage de votre bien : 3</p>"
    assert page(PRICE, row, title="Appartement à Rezé (44400)").known.floor == 3


@pytest.mark.parametrize(
    ("written", "name", "meant"),
    [
        ("Classe énergie D", "energy_class", EnergyClass.D),
        ("DPE classé B", "energy_class", EnergyClass.B),
        ("GES A", "ghg_class", EnergyClass.A),
        ("Exposition plein sud", "orientations", {Orientation.SOUTH}),
        ("DPE A VENIR", "energy_class", None),
        ("DPE en cours", "energy_class", None),
        ("Exposition au bruit", "orientations", None),
        ("Énergie : A, B, C", "energy_class", None),
    ],
)
def test_a_value_may_follow_its_label_without_a_sign(written, name, meant):
    assert getattr(page(PRICE, SIZE, f"<li>{written}</li>").known, name) == meant


@pytest.mark.parametrize(
    "row",
    [
        ("5 pièces", "4 chambres", "118 m²", "Terrain 640 m²"),
        ("118 m²", "5 pièces", "4 chambres", "640 m²", "Terrain"),
        ("5 pièces", "118 m²", "4 chambres", "Terrain", "640 m²"),
    ],
)
def test_the_area_stands_beside_the_rooms_in_any_order(row):
    figures = "".join(f"<li>{one}</li>" for one in row)
    known = page(PRICE, f"<ul>{figures}</ul>", title="Maison à vendre à Rezé (44400)").known
    assert (known.living_area, known.land_area) == (118, 640)
    assert (known.rooms, known.bedrooms) == (5, 4)


def test_in_a_list_of_homes_the_area_after_the_rooms_is_that_of_none():
    homes = "".join(f"<li>{n} pièces</li><li>{n * 20} m²</li>" for n in (3, 4, 5))
    known = page(PRICE, f"<ul>{homes}</ul>", title="Vente à Rezé (44400)").known
    assert known.living_area is None


def test_where_the_living_room_faces_is_not_where_the_home_does():
    """The text of such a home said « triple exposition »."""
    row = "<p>Exposition séjour : Nord</p>"
    assert page(PRICE, SIZE, row).known.orientations is None


def test_a_page_says_in_a_row_that_it_sells_a_life_annuity():
    known = page(PRICE, SIZE, "<p>Type de vente : Viager</p>").known
    assert known.sale_forms == {SaleForm.LIFE_ANNUITY}
    assert page(PRICE, SIZE, "<p>Type de vente : Ancien</p>").known.sale_forms is None


@pytest.mark.parametrize(
    ("written", "spaces", "parking"),
    [
        ("<p>Garage : oui</p>", None, True),
        ("<p>Stationnement : oui</p>", None, True),
        ("<p>Garage : 40 m²</p>", None, True),
        ("<p>Parking : 12,50 m²</p>", None, True),
        ("<p>Garage : non</p>", None, None),
        ("<p>Garage : 0</p>", None, None),
        ("<p>Garage : oui</p><p>Garage : non</p>", None, None),
        ("<p>Garage : 1</p>", 1, None),
        ("<p>Garage : oui</p><p>Garage : 2</p>", 2, None),
        ("<p>Garage : oui</p><p>Parking : 2</p>", 2, None),
    ],
)
def test_a_ticked_garage_is_at_least_one_place_and_no_count(written, spaces, parking):
    known = page(PRICE, written).known
    assert (known.parking_spaces, known.parking) == (spaces, parking)


@pytest.mark.parametrize(
    "written",
    [
        "<p><b>Autres:</b><i>Cave - Terrasse - Ascenseur -</i></p>",
        "<div><h3>Équipements</h3><p>Fibre optique, cave, terrasse, ascenseur</p></div>",
        "<p>Prestations : Digicode, Ascenseur, Terrasse, Cave</p>",
        "<div><h3>Prestations</h3><ul><li>Digicode</li><li>Ascenseur</li><li>Terrasse</li>"
        "<li>Cave</li></ul></div><p>Balcon</p><p>Grenier</p>",
    ],
)
def test_a_list_under_its_title_ticks_each_box(written):
    known = page(PRICE, written).known
    assert known.lift is True
    assert known.outdoor_spaces == {OutdoorSpace.TERRACE}
    assert known.storage_rooms == {StorageRoom.CELLAR}


@pytest.mark.parametrize(
    "written", ["Extérieurs : jardin clos, terrasse, store", "Annexe : Terrasse"]
)
def test_what_is_outside_or_beside_the_home_is_such_a_list(written):
    assert page(PRICE, f"<p>{written}</p>").known.outdoor_spaces == {OutdoorSpace.TERRACE}


def test_the_rows_after_an_empty_one_are_not_the_items_of_its_list():
    """« Annexe » without a word, last of its column, then « Stationnement : — » in the next one."""
    left = "<div><p><b>Ascenseur</b><i>Oui</i></p><p><b>Annexe</b></p></div>"
    rows = (("Année de construction", "1967"), ("Stationnement", "—"), ("Cave", "Oui"))
    right = "".join(f"<p><b>{label}</b><i>{value}</i></p>" for label, value in rows)
    known = page(PRICE, SIZE, f"<section>{left}<div>{right}</div></section>").known
    assert (known.lift, known.year_built) == (True, 1967)
    assert (known.parking, known.parking_spaces) == (None, None)
    assert known.storage_rooms == {StorageRoom.CELLAR}  # its own row says so


def test_a_garage_or_a_parking_is_a_place_in_a_list_and_no_count_elsewhere():
    listed = "<div><h3>Équipements</h3><ul><li>Fibre</li><li>Garage / Parking</li></ul></div>"
    assert page(PRICE, listed).known.parking is True
    written = "<p>Garage : 1</p><p>Garage + parking : 2</p>"
    assert page(PRICE, written).known.parking_spaces == 1


@pytest.mark.parametrize(
    "written",
    [
        "<p><b>Autres:</b><i>Balcon / Terrasse</i></p>",  # one of them
        "<p><b>Autres:</b><i>Une terrasse exposée au sud</i></p>",
        "<p><b>Autres:</b><i>Terrasse</i></p><p>Terrasse : non</p>",
        "<p>Commodités : écoles, terrasse, commerces</p>",  # what is around the home
        "<ul><li>Terrasse</li><li>Autre</li><li>Digicode</li></ul>",  # maybe not all are ticked
        "<ul><li>Digicode</li><li>Autre</li><li>Terrasse</li></ul>",
    ],
)
def test_nothing_else_ticks_a_box(written):
    assert page(PRICE, written).known.outdoor_spaces is None


def test_a_list_of_boxes_tells_no_figure():
    listed = "<p><b>Autres:</b><i>Cave, Surface, Chambre, Étage</i></p>"
    known = page(PRICE, listed, title="Appartement à Rezé (44400)").known
    assert (known.living_area, known.bedrooms, known.floor) == (None, None, None)
    with pytest.raises(SiteChangedError):  # and gives no home its size
        page(PRICE, listed, title="Nos services")


@pytest.mark.parametrize(
    ("written", "condition"),
    [
        ("<p>État intérieur : En excellent état</p>", Condition.GOOD),
        ("<p>État intérieur : Très bon</p>", Condition.GOOD),
        ("<p>État général : Bon état</p>", Condition.GOOD),
        ("<p>État : Neuf</p>", Condition.GOOD),
        ("<p>État intérieur : Rénové</p>", Condition.RENOVATED),
        ("<p>État intérieur : Refait à neuf</p>", Condition.RENOVATED),
        ("<p>État du bien : À rafraîchir</p>", Condition.TO_REFRESH),
        ("<p><b>État général</b><i>A rénover</i></p>", Condition.MAJOR_WORKS),
        ("<p>État intérieur : À réhabiliter</p>", Condition.MAJOR_WORKS),
        ("<p>État général : Bon état</p><p>État intérieur : Très bon</p>", Condition.GOOD),
        ("<p>État général : Moyen</p>", None),
        ("<p>État général : Travaux à prévoir</p>", None),
        ("<p>État général : Travaux à prévoir</p><p>État intérieur : Bon</p>", None),
        ("<p>État général : Bon état</p><p>État intérieur : À rénover</p>", None),
        ("<p>État de la toiture : Bon</p>", None),
    ],
)
def test_the_condition_is_read_when_its_word_is_plain(written, condition):
    assert page(PRICE, SIZE, written).known.condition == condition


def test_the_other_labels():
    known = page(
        PRICE,
        "<p>Construction : 1987</p><p>Type de chauffage : pompe à chaleur</p>",
        "<p>Orientation : nord</p><p>Ascenseur : oui</p><p>Balcon : oui</p><p>Cave : 1</p>",
        "<p>Garage : 1</p><p>Boxes : 1</p><p>Parking : 1</p><p>Places de parking : 2</p>",
    ).known
    assert (known.year_built, known.heating) == (1987, frozenset({Heating.HEAT_PUMP}))
    assert (known.orientations, known.lift) == (frozenset({Orientation.NORTH}), True)
    assert known.outdoor_spaces == frozenset({OutdoorSpace.BALCONY})
    assert known.storage_rooms == frozenset({StorageRoom.CELLAR})
    assert known.parking_spaces == 3
    assert page(PRICE, "<p>Construction : en cours</p>").known.year_built is None


@pytest.mark.parametrize(
    ("written", "name", "value"),
    [
        ("Surface habitable Carrez : 62 m²", "living_area", 62),
        ("Surface totale : 62 m²", "living_area", 62),
        ("Énergie (DPE) : C", "energy_class", EnergyClass.C),
        ("Climat (GES) : B", "ghg_class", EnergyClass.B),
        ("Émissions de gaz à effet de serre : B", "ghg_class", EnergyClass.B),
        ("Ascenceur : oui", "lift", True),  # two sites write it so
        ("Chauffage : gaz", "heating", frozenset({Heating.GAS})),
        ("Énergie de chauffage : gaz", "heating", frozenset({Heating.GAS})),
        ("Nb. de chambres(e) : 2", "bedrooms", 2),
        ("Année d'achèvement : 1998", "year_built", 1998),
        ("Date de construction : 1998", "year_built", 1998),
        ("Numéro étage : 3", "floor", 3),
        ("Numéro d'étage : 3", "floor", 3),
        ("Grenier : oui", "storage_rooms", frozenset({StorageRoom.ATTIC})),
        ("Parking : 2", "parking_spaces", 2),
        ("Places de stationnement : 2", "parking_spaces", 2),
        ("Box : 2", "parking_spaces", 2),
        ("Boxes : 2", "parking_spaces", 2),
        ("Salle de douche : 2", "bathrooms", 2),
    ],
)
def test_a_label_has_several_names(written, name, value):
    flat = page(PRICE, f"<p>{written}</p>", title="Appartement à Rezé (44400)")
    assert getattr(flat.known, name) == value


# --- What is for sale -----------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("Villa contemporaine à Rezé", Kind.HOUSE),
        ("Longère rénovée à Rezé", Kind.HOUSE),
        ("Pavillon à Rezé", Kind.HOUSE),
        ("Chalet à Rezé", Kind.HOUSE),
        ("Ferme à rénover à Rezé", Kind.HOUSE),
        ("Propriété avec terrain à Rezé", Kind.HOUSE),
        ("Demeure de caractère à Rezé", Kind.HOUSE),
        ("Loft à Rezé", Kind.APARTMENT),
        ("Studio à Rezé", Kind.APARTMENT),
        ("Duplex à Rezé", Kind.APARTMENT),
        ("Appartement rue du Château à Rezé", Kind.APARTMENT),
        ("Belle demeure à Rezé, appartement au calme", Kind.APARTMENT),
        ("Maison/appartement à Rezé", None),
        ("Appartement / maison à Rezé", None),
        ("T5, résidence du Château à Rezé", None),
        ("T3 avec garage à Rezé", None),
        ("T2, parking à Rezé", None),
        ("Terrain à Rezé", Kind.LAND),
        ("Immeuble avec local à Rezé", Kind.BUILDING),
    ],
)
def test_the_title_names_the_kind(title, kind):
    known = page(PRICE, "<p>Surface : 80 m²</p>", title=title).known
    assert (known.kind, known.price) == (kind, 250_000)


@pytest.mark.parametrize(
    "said",
    [
        {"pieces": "<p>Type de bien : maison</p>"},
        {"pieces": "<p>Type : MAISON</p>"},
        {"pieces": "<p><b>Type de bien</b><i>Demeure</i></p>"},
        {"url": f"{SITE}/vente/maison/7"},
        {"head": '<meta property="og:title" content="Maison à vendre">'},
        {"head": "<title>Maison à vendre</title>"},
    ],
)
def test_the_kind_may_be_said_elsewhere(said):
    pieces = said.pop("pieces", "")
    known = page(PRICE, "<p>Surface : 80 m²</p>", pieces, title="Au calme", **said).known
    assert known.kind is Kind.HOUSE


@pytest.mark.parametrize("of_what", ["Garage", "Cave", "Parking extérieur", "Terrain clos"])
def test_a_type_is_first_that_of_what_its_title_says(of_what):
    """« Stationnement, type : garage » says nothing of the house that it goes with."""
    typed = f"<h3>À noter</h3><p>Type : {of_what}</p>"
    known = page(PRICE, SIZE, typed).known
    assert (known.kind, known.living_area) == (Kind.HOUSE, 112)
    assert page(PRICE, SIZE, "<p>Type : Appartement</p>", title="Au calme").known.kind is (
        Kind.APARTMENT
    )
    if of_what == "Terrain clos":  # when its title is silent
        assert page(PRICE, "<p>Surface : 800 m²</p>", typed, title="Au calme").known.kind is (
            Kind.LAND
        )
    else:
        with pytest.raises(NoHomeError):
            page(PRICE, "<p>Surface : 15 m²</p>", typed, title="Au calme")


@pytest.mark.parametrize(
    ("beside", "kind", "floor"),
    [
        ("<small>- Appartement</small>", Kind.APARTMENT, 2),
        ("<p>Appartement T3 au calme</p>", Kind.APARTMENT, 2),
        ('<a href="/maisons">#Maison en pierre</a>', Kind.HOUSE, None),
        ("<p>Terrain de 450 m²</p>", None, None),  # what a house stands on
        ("<p>Cave</p>", None, None),
        ("<p>Près de la maison des associations</p>", None, None),
        ('<a href="/maisons">Maison</a><a href="/appartements">Appartement</a>', None, None),
    ],
)
def test_the_kind_may_be_alone_beside_the_title(beside, kind, floor):
    known = page(beside, PRICE, SIZE, "<p>Étage : 2</p>", title="Au cœur de Rezé (44400)").known
    assert (known.kind, known.floor) == (kind, floor)


def test_a_page_that_lists_homes_begins_with_a_kind_too():
    with pytest.raises(SiteChangedError):
        page("<p>Maison de ville</p>", PRICE, title="Vos biens à Rezé (44400)")


@pytest.mark.parametrize(
    "title",
    [
        "Local commercial à Rezé",
        "Locaux d'activité à Rezé",
        "Bureau à Rezé",
        "À vendre : bureaux à Rezé",
        "Commerce à Rezé",
        "Droit au bail à Rezé",
        "Vente d'un fonds de commerce à Rezé",
        "Vente station-service, murs et fonds, avec maison à Rezé",
        "Garage à Rezé",
        "Parking à Rezé",
        "Cave à Rezé",
        "Programme neuf à Rezé, du studio au T5",
    ],
)
def test_what_is_no_home_is_said_so(title):
    with pytest.raises(NoHomeError, match="logement à vendre"):
        page(PRICE, "<p>Surface : 80 m²</p>", title=title)


@pytest.mark.parametrize(
    ("title", "text"),
    [
        ("Vente immeuble commercial", "Au rez-de-chaussée, une salle de 56 places."),
        ("Immeuble de bureaux à Rezé", ""),
        ("Immeuble à usage professionnel", ""),
        ("Immeuble disponible à Rezé", "À vendre local commercial libre d'occupant."),
        ("Immeuble à Rezé", "Vente de bureaux, sur deux niveaux, près de la gare."),
    ],
)
def test_a_building_to_work_in_is_no_home(title, text):
    told = f"<p>{text} Un bien rare, en parfait état, au cœur d'un quartier recherché.</p>"
    with pytest.raises(NoHomeError, match="logement à vendre"):
        page(PRICE, "<p>Surface : 641 m²</p>", told if text else "", title=title)


@pytest.mark.parametrize(
    ("title", "text"),
    [
        ("Immeuble à Rezé", "Un immeuble de rapport, à deux pas de la gare et des commerces."),
        ("Immeuble de rapport avec local commercial et appartements", ""),
        ("Immeuble commercial et d'habitation", ""),
        ("Immeuble commercial à Rezé", "Un commerce loué, et deux appartements à l'étage."),
        ("Immeuble à Rezé", "À vendre local commercial, avec un logement au-dessus."),
        ("Immeuble à Rezé", "Quatre plateaux, au-dessus d'un local commercial."),
        ("Immeuble à Rezé - Immeubles, commerces, terrains : notre agence", ""),
        ("Immeuble commercial", "Une boutique louée et, à l'étage, 2 appts loués."),
        ("Immeuble commercial", "Une boutique au rez-de-chaussée, un T2bis au premier."),
        ("Immeuble commercial", "Une boutique et un T 3 de 65 m² à l'étage, vendus loués."),
        ("Immeuble commercial", "Une boutique, et une partie habitable à l'étage."),
        ("Immeuble commercial", "Une boutique puis, à l'étage, séjour et trois chambres."),
        ("Immeuble commercial", "Une boutique et son logt de fonction, refait à neuf."),
        ("Immeuble commerce et habitat", "Une boutique louée, et de quoi vivre au-dessus."),
        ("Immeuble professionnel et résidentiel", "Deux niveaux, une cour, une cave."),
        ("Immeuble à Rezé", "Vente d'un local commercial et du triplex au-dessus, avec jardin."),
    ],
)
def test_a_building_with_homes_above_its_shop_is_one(title, text):
    told = f"<p>{text} Un bien rare, en parfait état, au cœur d'un quartier recherché.</p>"
    known = page(PRICE, "<p>Surface : 641 m²</p>", told if text else "", title=title).known
    assert known.kind is Kind.BUILDING


@pytest.mark.parametrize(
    "beside",
    [
        "<ul><li>Rez-de-chaussée : boutique</li><li>1er étage : appartement T3</li></ul>",
        "<table><tr><td>Nombre d'appartements</td><td>3</td></tr></table>",
        "<h2>Composition</h2><p>Un commerce, et deux appartements loués à l'année.</p>",
        "<div><span>Chambres</span><span>4</span></div>",
    ],
)
def test_the_homes_of_a_building_may_be_told_beside_its_text(beside):
    told = "<p>Un emplacement rare pour ce bien vendu loué, au cœur d'un quartier recherché.</p>"
    pieces = (PRICE, "<p>Surface : 641 m²</p>", told)
    assert page(*pieces, beside, title="Immeuble commercial").known.kind is Kind.BUILDING
    head = "<title>Immeuble commercial et deux logements</title>"
    assert page(*pieces, title="Immeuble commercial", head=head).known.kind is Kind.BUILDING
    elsewhere = '<a href="/appartements">Nos appartements</a><p>Une chambre froide</p>'
    with pytest.raises(NoHomeError, match="logement à vendre"):
        page(*pieces, elsewhere, title="Immeuble commercial")


@pytest.mark.parametrize(
    ("title", "rooms"),
    [("Maison 5 pièces", 5), ("Appartement T3", 3), ("Appartement F4 au calme", 4), ("T45", None)],
)
def test_the_title_tells_the_rooms(title, rooms):
    assert page(PRICE, "<p>Surface : 80 m²</p>", title=title).known.rooms == rooms


def test_bedrooms_that_can_not_fit_in_the_home_are_a_slip():
    told = "<p>Surface : 56 m²</p><p>Pièces : 2</p>"
    known = page(PRICE, told, "<p>Chambres : 13</p>").known
    assert (known.rooms, known.bedrooms) == (2, None)
    assert page(PRICE, told, "<p>Chambres : 1</p>").known.bedrooms == 1


def test_the_only_room_of_a_studio_is_not_a_bedroom():
    counts = "<p>1 pièce</p><p>1 chambre</p><p>Surface habitable : 24 m²</p>"
    known = page(PRICE, counts, title="Studio à Rezé (44400)").known
    assert (known.rooms, known.bedrooms) == (1, None)


def test_the_area_of_a_plot_is_its_land_and_a_flat_has_none():
    written = "<p>Surface : 640 m²</p><p>Pièces : 1</p><p>Chambres : 1</p>"
    plot = page(PRICE, written, title="Terrain à Rezé (44400)").known
    assert (plot.land_area, plot.living_area) == (640, None)
    assert (plot.rooms, plot.bedrooms) == (None, None)
    assert page(PRICE, title="Terrain à bâtir de 640 m² à Rezé").known.land_area == 640
    flat = page(PRICE, "<p>Surface du terrain : 640 m²</p>", title="Appartement T3 à Rezé").known
    assert flat.land_area is None


# --- Its price ------------------------------------------------------------------


@pytest.mark.parametrize(
    "written",
    [
        "<p>250 000 €</p>",
        "<p>Prix : 250.000 € *</p>",
        "<p><b>250 000</b> <span>€</span></p>",
        "<p><b>250 000</b> <span>euros</span></p>",
        "<p><b>250 000</b> <span>\N{REPLACEMENT CHARACTER}</span></p>",
        "<p>250\N{NARROW NO-BREAK SPACE}000 euros FAI</p>",
        "<p>250 000 \N{REPLACEMENT CHARACTER}</p>",
        "<p>Prix honoraires inclus : 250 000 €, dont 4 % à la charge de l'acquéreur</p>",
        "<p>Honoraires compris : 250 000 €</p>",
        "<p>250 000 €</p><p>Année de construction : 1998</p>",
    ],
)
def test_a_price_is_read_however_it_is_written(written):
    assert page(written).known.price == 250_000


@pytest.mark.parametrize(
    "written",
    [
        "Honoraires : 12 000 €",
        "Prix hors honoraires : 240 000 €",
        "Prix hors droits : 240 000 €",
        "Prix net vendeur : 240 000 €",
        "Prix au m² : 5 200 €",
        "10 500 €/m²",
        "10 500 €/m2",
        "10 500 \N{REPLACEMENT CHARACTER}/m\N{REPLACEMENT CHARACTER}",
        "Soit 10 500 € le m²",
        "10 500 € du m²",
        "10 500 € au m²",
        "10 500 € par mètre carré",
        "Offre : jusqu'à 15 000 € de remise",
        "Remise de 8 000 € !",
        "Moins de 12 000 € pour le notaire !",
        "SAS au capital de 12 000 €",
        "Frais de notaire : 18 000 €",
        "Taxe foncière : 5 100 €",
        "Charges : 6 000 € / an",
        "Loyer annuel : 9 600 €",
        "Apport : 25 000 €",
        "Mensualités : 5 400 €",
        "Bien estimé 260 000 €",
        "Bouquet : 50 000 €",
        "Rente annuelle : 6 000 €",
        "Mise à prix : 50 000 €",
        "Dépôt de garantie : 850 €",
        "</p><p><b>Honoraires</b> <i>12 000 €</i>",
        "Prévoir 30 000 € de travaux pour cette maison, dont la toiture et les façades, puis une"
        " cuisine, une salle de bain et un jardin à reprendre entièrement.",
    ],
)
def test_another_amount_is_not_the_price(written):
    assert page(f"<p>{written}</p>", PRICE).known.price == 250_000


def test_an_amount_in_a_link_is_not_the_price():
    assert page('<a href="/budget">Moins de 99 000 €</a>', PRICE).known.price == 250_000


def test_the_cheapest_flat_of_a_new_building_is_not_a_home():
    with pytest.raises(NoHomeError):
        page("<p>À partir de</p><p>250 000 €</p>", "<p>Surface : 80 m²</p>")


@pytest.mark.parametrize("price", ["Prix : nous consulter", "0 €"])
def test_a_home_without_a_price_is_still_for_sale(price):
    known = page(f"<p>{price}</p>", "<p>Surface : 80 m²</p>").known
    assert (known.price, known.living_area) == (None, 80)


@pytest.mark.parametrize(
    "spent",
    [
        "<p>1 700 € par an</p>",
        "<p>Énergie : 6 100 € / an</p>",
        "<p>Énergie : 6 100 € annuels</p>",
        "<p>Dépenses annuelles d'énergie : 6 100 €</p>",
        "<p><b>5 640 €</b> par an.</p>",
        "<p>Entre 5 200 € et 7 100 €</p>",
        "<p>Énergie : entre <b>5 200 €</b> et <b>7 100 €</b> en moyenne</p>",
    ],
)
def test_what_is_spent_in_a_year_is_neither_a_price_nor_a_rent(spent):
    assert page(spent, SIZE).known.price is None
    assert page(spent, PRICE).known.price == 250_000
    with pytest.raises(NoHomeError):
        page(spent, "<p>850 € / mois</p>", SIZE)


@pytest.mark.parametrize(
    ("title", "path"),
    [
        ("Appartement T3 à Rezé", "/vente/bien-7"),
        ("Appartement T3 à Rezé", "/achat/bien-7"),
        ("À vendre : appartement T3 à Rezé", "/bien/7"),
    ],
)
def test_a_flat_sold_with_its_tenant_may_show_nothing_but_his_rent(title, path):
    known = page("<p>Loyer : 650 € / mois</p>", SIZE, title=title, url=SITE + path).known
    assert (known.kind, known.price) == (Kind.APARTMENT, None)


@pytest.mark.parametrize(
    ("said", "form"),
    [
        ("Viager occupé, maison à Rezé (44400)", SaleForm.LIFE_ANNUITY),
        ("Vente aux enchères, maison à Rezé (44400)", SaleForm.AUCTION),
    ],
)
def test_a_first_payment_is_not_a_price(said, form):
    known = page("<p>95 000 €</p>", "<p>Surface : 80 m²</p>", title=said).known
    assert (known.price, known.sale_forms) == (None, frozenset({form}))


@pytest.mark.parametrize(
    ("title", "path", "written"),
    [
        ("Maison à louer à Rezé", "/bien/7", "Surface : 80 m²"),
        ("Maison à Rezé", "/location/maison-7", "Surface : 80 m²"),
        ("Maison à Rezé", "/bien/7", "850 €"),
        ("Maison à Rezé", "/bien/7", "Loyer charges comprises : 850 €"),
        ("Maison à louer à Rezé", "/vente-et-location/7", "850 €"),
        ("Maison à Rezé", "/bien/7", "Honoraires à la charge du locataire : 450 €"),
        ("Maison à Rezé", "/bien/7", "Honoraires : 450 €. Dépôt de garantie : 850 €"),
    ],
)
def test_a_rental_is_no_home_for_sale(title, path, written):
    with pytest.raises(NoHomeError):
        page(f"<p>{written}</p>", "<p>Surface : 80 m²</p>", title=title, url=SITE + path)


@pytest.mark.parametrize(
    "fees",
    [
        "Honoraires de location : 8 €/m² à la charge du locataire",
        "Visite et bail : 11 € par m², à la charge du locataire",
        "Dépôt de garantie de 5 % à la signature du compromis",
        "8 €/m²</p><p>À la charge du locataire",
        "Barème de location</p><p>Honoraires à la charge du locataire",
    ],
)
def test_the_fees_that_an_agency_asks_of_everyone_make_no_rental(fees):
    known = page("<p>Prix : nous consulter</p>", SIZE, f"<p>{fees}</p>").known
    assert (known.price, known.living_area) == (None, 112)


def test_a_rent_by_the_month_is_not_a_fee_by_the_square_metre():
    terms = "Honoraires à la charge du locataire : 450 €. Loyer de base : 800 €/mois."
    with pytest.raises(NoHomeError):
        page(f"<p>{terms}</p>", SIZE)


def test_a_lease_that_goes_on_with_the_sale_makes_no_rental():
    terms = "<p>Vendu loué, bail en cours. Dépôt de garantie versé par le locataire.</p>"
    assert page("<p>Honoraires : 9 000 €</p>", terms, SIZE).known.transaction is Transaction.SALE
    assert page(PRICE, "<p>Dépôt de garantie : 850 €</p>").known.price == 250_000


# --- Sold, or not ---------------------------------------------------------------


@pytest.mark.parametrize(
    "banner",
    [
        "Vendu",
        "VENDUE !",
        "Ancien, déjà vendu",
        "Vendu - Maison à Rezé",
        "Vendu par nos soins en huit jours",
        "Vendu par l'agence",
        "Vendu par notre agence",
        "Sous compromis",
        "Sous offre",
        "Sous promesse de vente",
        "Sous promesse d'achat",
        "Compromis signé",
        "Compromis en cours",
        "Offre acceptée",
        "Réservé",
        "RÉSERVÉ",
        "RESERVE",
        "Réservée !",
        "Sold",
        "Cette maison a été vendue par notre agence.",
        "Il a été vendu en huit jours.",
        "Elle a déjà été vendue.",
        "Cet appartement n'est plus disponible.",
        "Ce bien n'est plus disponible.",
        "Oups, cette annonce n'est plus disponible !",
        "L'annonce a été supprimée par son auteur",
        "Annonce désactivée ? Cette annonce est désactivée.",
        "Cette annonce n'existe plus.",
        "Cette annonce a expiré",
    ],
)
def test_a_banner_says_that_this_home_is_sold(banner):
    with pytest.raises(SoldError, match=GONE):
        page(f"<span>{banner}</span>", PRICE)


@pytest.mark.parametrize("begun", ["Sous compromis : ", "! SOUS OFFRE ! ", "SOUS COMPROMIS - "])
def test_its_text_may_begin_with_the_banner(begun):
    with pytest.raises(SoldError, match=GONE):
        page(PRICE, f"<p>{begun}{TEXT} {MORE}</p>")


@pytest.mark.parametrize(
    "written",
    [
        "<p>Vendu loué</p>",
        "<p>Vendu avec cave</p>",
        "<p>Sous offre de prêt, cette maison est à visiter dès maintenant avec un conseiller</p>",
        "<p>Biens vendus</p>",
        "<p>Vendus</p>",
        "<p>Maison vendue</p><p>Appartement vendu</p>",  # how an agency shows what it sold
        "<p>Réserve</p><p>Buanderie</p>",  # one of its rooms
        '<a href="/references">Vendu</a>',
        "<i>Vendu</i><i>Sous offre</i><i>Sous compromis</i>",  # all the banners of the site
        '<div><p>Vendu</p><a href="/bien/8">Voir</a></div>',
        '<a href="/compromis">Sous compromis : que faire ?</a>',
        "<p>Une maison sous compromis, puis libérée</p>",
        "<p>Signaler : cette annonce n'existe plus, le prix est faux</p>",
        "<p>Cette annonce n'est plus disponible ? Signalez-le.</p>",
    ],
)
def test_a_home_is_not_sold_on_a_doubt(written):
    assert page(PRICE, written).known.price == 250_000


OVER = "Cette annonce n'est plus disponible."


@pytest.mark.parametrize("banner", [OVER, "Vendu", "Sous offre : trop tard !"])
@pytest.mark.parametrize(
    "window",
    [
        "<div hidden><p>{}</p></div>",
        '<div class="modal" aria-hidden="true"><div><p>{}</p></div></div>',
        "<dialog><p>{}</p></dialog>",
        '<div style="display: none"><p>{}</p></div>',
        "<p data-scout-unseen>{}</p>",
    ],
)
def test_a_window_that_waits_for_the_day_of_the_sale_says_nothing(window, banner):
    """Claude would believe it too."""
    waits = window.format(banner)
    assert page(PRICE, SIZE, waits).known.price == 250_000
    for times in (1, 9):  # of a short page, nothing else is left out
        text = f"<h1>{TITLE}</h1>{PRICE}{SIZE}{f'<p>{TEXT}</p>' * times}{waits}"
        left = left_to_read(Page(HERE, text)).text
        assert banner not in left
        assert left.count(TEXT) == times


@pytest.mark.parametrize(
    "shown",
    [
        "<dialog open><p>{}</p></dialog>",
        '<div aria-hidden="false"><p>{}</p></div>',
        "<p>{}</p><p data-scout-unseen>{}</p>",
    ],
)
def test_a_window_that_is_open_says_that_the_home_is_sold(shown):
    with pytest.raises(SoldError, match=GONE):
        page(PRICE, SIZE, shown.format(OVER, OVER))


def test_what_a_click_unfolds_is_about_the_home_all_the_same():
    fold = f"<div hidden><p>{TEXT} {MORE}</p><p>Année de construction : 1987</p></div>"
    found = page(PRICE, SIZE, fold)
    assert (found.known.year_built, MORE in found.description) == (1987, True)
    assert MORE in left_to_read(Page(HERE, f"<h1>{TITLE}</h1>{PRICE}{fold}")).text


# --- What is no listing ---------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "",
        "<html></html>",
        "<h1>Nos honoraires</h1><p>Forfait : 5 000 €</p>",
        "<h1>Nos maisons</h1><p>Contactez-nous.</p>",
        "<h1>Bien choisir son carrelage</h1><p>Surface : 80 m²</p>",
        "<h1>Vendre sa maison au bon prix</h1><p>250 000 €</p>",
        "<h1>Page introuvable</h1>",
    ],
)
def test_a_page_without_a_home_is_none(text):
    with pytest.raises(SiteChangedError, match=CHANGED):
        read_any(Page(f"{SITE}/page/7", text), source="agence.example", external_id="7")


def test_a_list_whose_homes_are_left_out_is_no_home():
    """All that remains of it: a filter, or the figures of a card without a link."""
    rest = "<p>5 pièces</p><p>118 m²</p><p>4 chambres</p>"
    with pytest.raises(SiteChangedError, match=CHANGED):
        page(rest, title="Nos biens en vente")
    assert page(rest, PRICE, title="Nos biens en vente").known.price == 250_000
    assert page(rest, title="Maison en vente").known.kind is Kind.HOUSE
    assert page(rest, title="En vente à Rezé (44400)").known.city == "Rezé"


def test_a_house_that_its_builder_shows_is_not_for_sale():
    built = ("<p>Réalisations</p>", SIZE, "<p>Chambres : 4</p>")
    with pytest.raises(SiteChangedError, match=CHANGED):
        page(*built)
    for word in ("<p>Prix : nous consulter</p>", "<p>À vendre</p>", "<p>Mandat n° 12</p>"):
        assert page(*built, word).known.living_area == 112
    assert page(*built, url=f"{SITE}/vente/7").known.living_area == 112


@pytest.mark.parametrize("seller", [None, *Seller])
def test_who_sells_is_what_scout_knows_of_the_site_and_nothing_else(seller):
    text = f"<h1>{TITLE}</h1>{PRICE}{SIZE}<p>Annonce de particulier</p>"
    draft = read_any(Page(HERE, text), source="agence.example", external_id="7", seller=seller)
    assert draft.known.seller is seller


def test_a_home_with_a_price_and_a_town_needs_no_size():
    known = page(PRICE, title="Maison à Rezé (44400)").known
    assert (known.price, known.city, known.living_area) == (250_000, "Rezé", None)


# --- Where it is ----------------------------------------------------------------

OFFICE = "<p>Agence Exemple, 1 quai de l'Exemple, 44000 Nantes</p>"
FAR = "<p>-</p>" * 12
"""Enough to be no longer beside the title."""


@pytest.mark.parametrize(
    ("title", "city", "postcode"),
    [
        ("Maison à Rezé (44400)", "Rezé", "44400"),
        ("Maison 44400 REZE, proche tramway", "Rezé", "44400"),
        ("Maison à La Chapelle sur Erdre 44240", "La Chapelle-sur-Erdre", "44240"),
        ("Maison à Romorantin (41200)", "Romorantin-Lanthenay", "41200"),
        ("Appartement à Paris (75011)", "Paris", "75011"),
        ("Appartement Paris 11 75011", "Paris 11e Arrondissement", "75011"),
        ("Maison haute (44115)", None, None),  # not Haute-Goulaine: Basse-Goulaine has it too
        ("Château 44690, vue sur la Maine", None, None),  # not Château-Thébaud
    ],
)
def test_the_title_names_the_town_with_its_code(title, city, postcode):
    known = page(PRICE, SIZE, FAR, OFFICE, title=title).known
    assert (known.city, known.postcode) == (city, postcode)


@pytest.mark.parametrize(
    ("title", "url", "written", "city", "postcode"),
    [
        ("Studio à nantes (AB12)", "/bien/7", "<p>Code postal</p><p>44000</p>", "Nantes", "44000"),
        ("Duplex au calme", "/annonces/86000-poitiers-12/", "", "Poitiers", "86000"),
    ],
)
def test_a_label_or_the_address_gives_the_code(title, url, written, city, postcode):
    known = page(PRICE, SIZE, FAR, written, OFFICE, title=title, url=SITE + url).known
    assert (known.city, known.postcode) == (city, postcode)


def test_a_line_beside_the_title_names_it_too():
    known = page("<p>44400 Rezé</p>", PRICE, title="Maison au calme").known
    assert (known.city, known.postcode) == ("Rezé", "44400")
    assert page("<p>44000 Nantes</p>", PRICE).known.city == "Rezé"  # a title is surer


def test_the_title_may_be_another_one_than_the_first_of_the_page():
    name = "Maison au calme"
    shown = f"{FAR}<h2>{name}</h2><p>44400 Rezé</p>{PRICE}{SIZE}"
    text = f"<html><head><title>{name}</title></head><body>{shown}</body></html>"
    known = read_any(Page(HERE, text), source="agence.example", external_id="7").known
    assert (known.city, known.postcode) == ("Rezé", "44400")


@pytest.mark.parametrize(
    ("above", "below", "city", "postcode"),
    [
        ("VERTOU", "44000 Nantes", "Vertou", None),  # the code is that of the agency
        ("Vertou", "44120 Vertou", "Vertou", "44120"),
        ("Exclusivité", "44400 Rezé", "Rezé", "44400"),
        ('<a href="/vertou">Vertou</a>', "44400 Rezé", "Rezé", "44400"),  # a way back
    ],
)
def test_a_town_alone_just_above_the_title_wins_over_the_office(above, below, city, postcode):
    text = f"<p>{above}</p><h1>Maison au calme</h1><p>{below}</p>{PRICE}{SIZE}{FAR}{OFFICE}"
    known = read_any(Page(HERE, text), source="agence.example", external_id="7").known
    assert (known.city, known.postcode) == (city, postcode)


@pytest.mark.parametrize(
    ("lines", "city"),
    [
        (["VERTOU (44120)"], "Vertou"),
        (["VERTOU (44120)", "Vertou - 44120"], "Vertou"),
        (["VERTOU (44120)", "REZÉ (44400)"], "Nantes"),  # which one?
        (["44120 Vertou"], "Nantes"),  # the end of an address
        (["Écoles de Vertou (44120)"], "Nantes"),
        (['<a href="/vertou">VERTOU (44120)</a>'], "Nantes"),
    ],
)
def test_a_town_with_its_code_alone_on_a_line_wins_over_the_office(lines, city):
    written = "".join(f"<p>{line}</p>" for line in lines)
    assert page(OFFICE, PRICE, SIZE, FAR, written, title="Maison au calme").known.city == city


@pytest.mark.parametrize(
    ("title", "path", "beside", "code"),
    [
        ("Maison à Rezé", "/bien/maison-reze-7", "", None),
        ("Maison au calme", "/bien/maison-reze-7", "<p>Rezé</p>", None),
        ("Maison au calme", "/bien/maison-reze-7", "<p>44400 Rezé</p>", "44400"),
        ("Maison au calme", "/bien/maison-44400-reze-7", "", "44400"),
        ("Maison au calme", "/bien/reze-44400-maison-7", "", "44400"),
    ],
)
def test_that_line_may_be_the_office_when_the_page_is_named_after_its_town(
    title, path, beside, code
):
    office = "<p>1 quai de l'Exemple</p><p>Nantes (44000)</p>"
    known = page(beside, PRICE, SIZE, FAR, office, title=title, url=SITE + path).known
    assert (known.city, known.postcode) == ("Rezé", code)


def test_a_town_just_above_the_title_wins_over_that_line_too():
    text = f"<p>REZÉ</p><h1>Maison au calme</h1>{PRICE}{SIZE}{FAR}<p>Nantes (44000)</p>"
    known = read_any(Page(HERE, text), source="agence.example", external_id="7").known
    assert (known.city, known.postcode) == ("Rezé", None)


def test_a_town_that_is_only_close_does_not_hide_that_line():
    title, path = "Maison à proximité de Clisson", "/bien/maison-a-proximite-de-clisson-7"
    known = page(PRICE, SIZE, FAR, "<p>GORGES (44190)</p>", title=title, url=SITE + path).known
    assert (known.city, known.postcode) == ("Gorges", "44190")


@pytest.mark.parametrize(
    ("title", "city"),
    [
        ("Maison à 20 km au nord de Nantes", None),
        ("Maison à 20 min de Nantes", None),
        ("Maison proche Nantes (44000)", None),
        ("Maison à Rezé (44400), proche Nantes", "Rezé"),
        ("Maison à Nantes, proche tramway", "Nantes"),
        ("Maison Clos-des-Prés, Nantes 44000", "Nantes"),  # « prés », and not « près »
        ("Maison Les Prés, Nantes 44000", "Nantes"),
        ("Maison près Nantes 44000", None),
    ],
)
def test_a_town_that_is_only_close_is_not_the_one_of_the_home(title, city):
    head = data('{"@type": "House", "address": {"addressLocality": "Nantes"}}')
    known = page(PRICE, SIZE, FAR, OFFICE, title=title, head=head).known
    code = re.search("[0-9]{5}", title)
    assert (known.city, known.postcode) == (city, code[0] if city and code else None)


def test_the_office_and_the_towns_of_the_text_are_not_where_it_is():
    text = (
        "Maison de famille, avec un jardin et un garage, à dix minutes de Vertou (44120), de ses"
        " écoles et de ses commerces."
    )
    known = page(f"<p>{text}</p>", PRICE, SIZE, FAR, OFFICE, title="Maison au calme").known
    assert (known.city, known.postcode) == (None, None)


@pytest.mark.parametrize(
    ("title", "url", "city"),
    [
        ("Maison Vertou, au calme", "/bien/maison-vertou-7", "Vertou"),
        ("Maison Saint-Sébastien", "/bien/maison-saint-sebastien-7", "Saint-Sébastien-sur-Loire"),
        ("Maison La Chapelle", "/bien/maison-la-chapelle-7", None),  # which one?
        ("Maison Vertou, au calme", "/bien/7", None),  # or a way of speaking
        ("Maison Beaune, au calme", "/bien/maison-beaune-7", None),  # too far
        ("Maison vue Loire", "/bien/maison-vue-loire-7", None),  # Vue is a town, and a word
        ("Maison Val, au calme", "/bien/maison-val-7", None),  # not Val d'Erdre-Auxence
    ],
)
def test_without_a_code_two_places_name_a_town_near_the_office(title, url, city):
    known = page(PRICE, SIZE, FAR, OFFICE, title=title, url=SITE + url).known
    assert (known.city, known.postcode) == (city, None)


@pytest.mark.parametrize(
    "said",
    [
        "<p>À Vertou</p>",
        "<p>À Vertou, cette maison a une cuisine, un séjour, une cave, un jardin et un garage.</p>",
    ],
)
def test_the_second_place_may_be_a_line_or_the_text(said):
    assert page(PRICE, said, FAR, OFFICE, title="Maison Vertou").known.city == "Vertou"


@pytest.mark.parametrize(
    ("url", "said", "city"),
    [
        ("/achat/appartement/vertou/7", "", "Vertou"),
        ("/achat/7", "", None),  # maybe that of the agency
        ("/achat/7", "<p>À dix minutes de Vertou, cette maison a une cave et un jardin.</p>", None),
    ],
)
def test_a_town_alone_on_its_line_is_read_as_a_title(url, said, city):
    known = page("<p>Vertou</p>", PRICE, SIZE, said, FAR, OFFICE, title="T2", url=SITE + url).known
    assert known.city == city


def test_without_any_code_only_a_large_town_is_known():
    found = {
        name: page(PRICE, SIZE, title=f"Maison {name}", url=f"{SITE}/bien/maison-{name.lower()}-7")
        for name in ("Angers", "Vertou")
    }
    assert {name: draft.known.city for name, draft in found.items()} == {
        "Angers": "Angers",
        "Vertou": None,
    }


def test_the_data_and_a_title_name_a_town_without_its_code():
    head = data('{"@type": "House", "address": {"addressLocality": "Blain"}}')
    named, unnamed = (page(PRICE, SIZE, title=t, head=head) for t in ("Maison - blain", "Maison"))
    assert (named.known.city, unnamed.known.city) == ("Blain", None)  # or that of the agency


def test_the_data_name_a_town_that_merged_since():
    address = '{"addressLocality": "Saint-Exemple", "postalCode": "44999"}'
    head = data(f'{{"@type": "House", "address": {address}}}')
    known = page(PRICE, FAR, OFFICE, title="Maison au calme", head=head).known
    assert (known.city, known.postcode) == ("Saint-Exemple", "44999")


# --- Its energy -----------------------------------------------------------------


def scale(chosen: str = "", *, tag: str = "li", mark: str = "") -> str:
    letters = "ABCDEFG"
    return "".join(
        f"<{tag if one in chosen else 'li'} class='bar {mark if one in chosen else ''}'>{one}"
        f"</{tag if one in chosen else 'li'}>"
        for one in letters
    )


DRAWN = "".join(
    f"<g><text class='{'biggest' if one == 'E' else 'large'}'>{one}</text></g>" for one in "ABCDEFG"
)


@pytest.mark.parametrize(
    ("written", "energy", "climate"),
    [
        ("<p>DPE : C</p><p>GES : B</p>", "C", "B"),
        ("<p>Classe énergie : C (180 kWh/m²/an)</p>", "C", None),
        ("<p>Cette maison est classée. DPE : C, GES : B.</p>", "C", "B"),
        ("<p>Après travaux, classe énergie : C.</p>", None, None),
        ("<p>Diagnostics : DPE A VENIR, GES A VENIR.</p>", None, None),
        ("<p>Diagnostics : DPE A REALISER, GES A REALISER.</p>", None, None),
        ("<p>Diagnostics : DPE A FAIRE, GES A FAIRE.</p>", None, None),
        ("<p>Consommations : C Émissions : B</p>", "C", "B"),
        (f"<p>DPE</p><ul>{scale()}</ul>", None, None),
        (f"<p>DPE</p><ul>{scale('C', mark='on')}</ul>", "C", None),
        (f"<ul>{scale('C', tag='b')}<li>kWh/m²/an</li></ul>", "C", None),
        (f"<ul>{scale('B', mark='on')}<li>kg CO2/m²/an</li></ul>", None, "B"),
        (f"<p>DPE</p><ul>{scale('CD', mark='on')}</ul>", None, None),
        (f"<p>DPE</p><ul>{scale('C', mark='on').replace('bar ', 'first', 1)}</ul>", None, None),
        (
            f"<p>DPE</p><ul>{scale('C', mark='on')}</ul><p>GES</p><ul>{scale('B', mark='on')}</ul>",
            "C",
            "B",
        ),
        ('<img src="/dpe-C.png"><img src="/ges-B.png">', "C", "B"),
        ('<img src="/energie-C.png"><img src="/emissions-B.png">', "C", "B"),
        ('<img src="/consommation-C.png"><img src="/climat-B.png">', "C", "B"),
        ('<img src="/dpe-chauffage.png">', None, None),
        ('<img src="/dpe-C.png"><p>DPE : D</p>', "D", None),
        ('<img src="/dpe-ges-B.png"><img src="/dpe-a-venir.png">', None, "B"),
        ('<img src="/dpe/c.png"><img src="/dpe/co2-b.png">', "C", "B"),
        ('<p class="new-dpe-conso-C"><b><i>180</i></b></p><p class="dpe-gaz-B">20</p>', "C", "B"),
        ('<p class="dpe d-flex">180</p>', None, None),
        ('<p id="dpe-indice-c">180</p><p id="ges-indice-a">20</p>', "C", None),  # always « a »
        (f'<svg id="ges-indice-a">{DRAWN}<text>kg CO₂/m²</text></svg>', None, "E"),
        ('<p id="consommateur dâ€™énergie">180</p>', None, None),  # no name, but a text
        ("<p><b>Note DPE</b><i>C</i></p><p><b>Classe GES</b><i>B</i></p>", "C", "B"),
        (
            "<p><b>Diagnostic de performance énergétique</b><i>C</i></p>"
            "<p><b>Indice d'émission de gaz à effet de serre</b><i>B</i></p>",
            "C",
            "B",
        ),
        ("<p>DPE : C</p><p>Classe énergie : D</p>", None, None),
        ("<p>DPE : C</p><p>Classe énergie : D, classe climat : B</p>", None, "B"),
        (f"<p>Consommation gaz</p><ul>{scale('B', mark='on')}</ul>", None, "B"),
        ("<p>DPE C 151 kWh/m²/an</p><p>A : 4 kg CO2/m²/an</p>", "C", "A"),
        ("<p>Énergie : C 151,5 kWh/m²/an. Climat : A 4 kg CO2/m²/an.</p>", "C", "A"),
        ("<p>L'A83 à 5 km, villa C 151 m²</p>", None, None),
        ("<p>Énergie</p><i>kWh / m² / an</i><i>151</i><b>C</b><p>Climat</p><b>A</b>", "C", "A"),
        ("<b>Énergie (kWh</b><sub>ep</sub><b>/m².an) :</b><p>C (151)</p>", "C", None),
        ('<img src="/dpe.png"><p>C</p><img src="/ges.png"><p>A</p>', "C", "A"),
        ("<p>Bilan énergétique</p><i>kWh/m²/an</i><b>C</b><b>D</b>", None, None),
        ("<b>C</b><p>Énergie</p><b>A</b><p>Climat</p>", None, "A"),  # each before its title
        ("<p>Énergie</p><p>Bâtiment</p><b>C</b>", None, None),
        (
            '<div data-class="C" data-unit="kWhEP/m².an"></div>'
            '<div data-class="A" data-unit="kg CO2/m².an"></div>',
            "C",
            "A",
        ),
        ('<div data-size="C"></div><div data-size="A" data-src="/bkg-co.jpg"></div>', None, None),
        ('<div data-class="C" data-unit="kWhEP/m².an">Voir la carte</div>', None, None),
    ],
)
def test_a_class_is_read_when_a_single_letter_is_told(written, energy, climate):
    known = page(PRICE, written).known
    found = [one and one.value for one in (known.energy_class, known.ghg_class)]
    assert found == [energy, climate]


# --- Structured data ------------------------------------------------------------


@pytest.mark.parametrize(
    "home",
    [
        '{"@type": "House", "numberOfBedrooms": 3}',
        '{"@type": "Apartment", "numberOfBedrooms": 3}',
        '{"@type": "SingleFamilyResidence", "numberOfBedrooms": 3}',
        '{"@type": ["Product", "House"], "numberOfBedrooms": 3}',
        '{"@type": "Product", "offers": [{"itemOffered": {"numberOfBedrooms": 3}}]}',
        '{"@type": "RealEstateListing", "about": {"numberOfBedrooms": 3}}',
        '{"@type": "RealEstateListing", "mainEntity": {"numberOfBedrooms": 3}}',
    ],
)
def test_the_home_is_found_in_the_structured_data(home):
    assert page(PRICE, head=data(home)).known.bedrooms == 3


@pytest.mark.parametrize(
    "home",
    [
        '{"@type": "Organization", "numberOfBedrooms": 3}',
        '{"@type": "House", "numberOfBedrooms": 3',
        '{"@type": "House", "numberOfBedrooms": {"value": []}, "offers": [], "image": [[]]}',
        "[" * 100_000,
    ],
)
def test_data_about_something_else_or_broken_say_nothing(home):
    known = page(PRICE, head=data(home)).known
    assert (known.price, known.bedrooms) == (250_000, None)


def test_the_area_of_the_data_counts_as_the_page_shows_it():
    head = data('{"@type": "House", "floorSize": 80}')
    assert page(PRICE, "<p>Belle maison de 80,40 m².</p>", head=head).known.living_area == 80.4
    assert page(PRICE, "<p>Terrain de 1080 m².</p>", head=head).known.living_area is None


def test_the_data_tell_the_year_and_the_condition_when_the_page_does_not():
    said = '{"name": "État", "value": "À rafraîchir"}'
    head = data(f'{{"@type": "House", "yearBuilt": 1975, "additionalProperty": [{said}]}}')
    known = page(PRICE, head=head).known
    assert (known.year_built, known.condition) == (1975, Condition.TO_REFRESH)
    shown = "<p>Année de construction : 1974</p><p>État : Bon</p>"
    known = page(PRICE, shown, head=head).known
    assert (known.year_built, known.condition) == (1974, Condition.GOOD)
    head = data('{"@type": "House", "yearBuilt": "à venir"}')
    assert page(PRICE, head=head).known.year_built is None


# --- Its title, its text and its photos -----------------------------------------


@pytest.mark.parametrize(
    ("title", "kept"),
    [
        ("Maison 5 pièces 120 m² Rezé (44400)", False),
        ("Vente appartement T3, quartier centre, Rezé (44400)", False),
        ("Maison ancienne à Rezé (44400)", False),
        ("Rezé (44400), le charme des années trente", True),
    ],
)
def test_a_title_is_kept_when_somebody_wrote_it(title, kept):
    assert page(PRICE, "<p>Surface : 80 m²</p>", title=title).title == (title if kept else "")


def test_a_title_that_is_written_twice_is_read_once():
    title = "Rezé (44400), le charme des années trente"
    assert page(f"<h1>{title}</h1>", PRICE, SIZE, title=title).title == title


def test_the_name_of_the_site_is_no_title():
    head = '<title>Exemple du Port | Maison</title><meta property="og:site_name" content="{}">'
    named, unnamed = (
        page(PRICE, "<p>Surface : 80 m²</p>", title="", head=head.format(name))
        for name in ("Exemple du port", "")
    )
    assert (named.title, unnamed.title) == ("", "Exemple du Port - Maison")


TEXT = "Maison de famille avec un séjour, une cuisine ouverte, trois chambres et un grand jardin."
MORE = "Elle est à deux pas du tramway, des écoles et de la rivière, dans une impasse sans bruit."


@pytest.mark.parametrize(
    "written",
    [
        f"<div><p>{TEXT}</p><p>{MORE}</p></div>",
        f"<div>{TEXT}<br><br>{MORE}</div>",
        f"<div><h2>Description</h2><p>{TEXT}</p><p>{MORE}</p></div>",
        f"<section><div><p>{TEXT}</p><p>{MORE}</p></div><ul><li>Cave</li><li>Jardin</li><li>Box"
        "</li><li>Terrasse</li><li>Balcon</li></ul></section>",
        f"<section><div><p>{TEXT}</p><p>{MORE}</p></div><div><p>Notre agence vous accompagne dans"
        " tous vos projets, de la première visite à la signature.</p></div></section>",
    ],
)
def test_the_whole_text_is_kept_and_nothing_else(written):
    assert page(PRICE, written).description == f"{TEXT}\n{MORE}"


SHORT = ("Au rez-de-chaussée :", "- une entrée", "- 2 chambres", "- un cellier", "À voir !")
SCALE = "<div>" + "".join(f"<div><p>{letter}</p></div>" for letter in "ABCDEFG") + "</div>"
NUMBERS = "".join(
    f"<div><span>{label}</span> <b>{value}</b></div>"
    for label, value in (
        ("Consommation", "184 kWh/m².an"),
        ("Émissions", "6 kgCO2/m².an"),
        ("Logement économe", "A"),
        ("Logement énergivore", "G"),
    )
)


def test_the_short_lines_of_a_text_are_part_of_it():
    lines = [TEXT, *SHORT, MORE, *SHORT]
    for between in ("</p><p>", "<br>"):
        written = f"<div><p>{between.join(lines)}</p></div>"
        assert page(PRICE, written).description == "\n".join(lines)


@pytest.mark.parametrize("tag", ["h4", "strong"])
def test_what_is_under_the_next_title_is_neither_kept_nor_in_the_way(tag):
    energy = f"<{tag}>Diagnostic de performance énergétique</{tag}>{NUMBERS}{SCALE}"
    for text in ((TEXT, MORE), (TEXT, *SHORT, MORE)):
        lines = "".join(f"<p>{line}</p>" for line in text)
        written = f"<div><h2>Description</h2>{lines}{energy}<p>DPE réalisé en 2023.</p></div>"
        assert page(PRICE, written).description == "\n".join(text)


QUARTER = "Le quartier de l'exemple plaît aux familles, avec ses parcs et sa maison des arts."


def test_the_text_stops_at_the_titles_around_it():
    ours = f"<h2>Description</h2><p>{TEXT}</p><p>{MORE}</p>"
    after = f"<h3><b>Le quartier</b></h3><p>{QUARTER}</p>"
    written = f"<div><p>{QUARTER}</p>{ours}{after}</div>"
    assert page(PRICE, written).description == f"{TEXT}\n{MORE}"


def test_a_long_title_is_not_the_text_but_a_whole_text_may_be_written_as_one():
    title = "Maison avec garage, cave, terrasse et jardin, à deux pas des écoles et du tramway"
    assert page(PRICE, f"<div><h2>{title}</h2><p>{MORE}</p></div>").description == MORE
    assert page(PRICE, f"<div><h2>{TEXT} {MORE}</h2></div>").description == f"{TEXT} {MORE}"


def test_the_title_in_the_path_to_the_page_is_not_the_text():
    title = "Maison avec garage, cave, terrasse et jardin, à deux pas des écoles et du tramway"
    path = f"<div><a href='/'>Accueil</a><i>›</i><i>Nos biens</i><i>›</i><b>{title}</b></div>"
    rows = "<ul><li><b>Rezé</b><i>Ville</i></li><li><b>5</b><i>Pièces</i></li></ul>"
    written = f"<section>{path}{rows}<div><p>{TEXT}</p><p>{MORE}</p></div></section>"
    assert page(PRICE, written, title=title).description == f"{TEXT}\n{MORE}"
    whole = f"{TEXT} {MORE}"  # some sites write the text itself as the title
    assert page(PRICE, SIZE, title=whole).description.startswith(whole)


def test_a_text_goes_on_with_the_sizes_of_the_rooms():
    rooms = "À l'étage, un palier de 4m² dessert trois espaces de 12m², 11m² et 9m² sous les toits."
    written = f"<section><div><p>{TEXT}</p><p>{MORE}</p></div><div><p>{rooms}</p></div></section>"
    assert page(PRICE, written).description == f"{TEXT}\n{MORE}\n{rooms}"


def test_the_longest_text_wins_when_none_says_more_of_a_home():
    links = "".join(f"<li>Nos conseils n° {n}</li>" for n in range(9))
    advice = "Notre équipe vous aide à vendre votre maison au meilleur prix, sans attendre."
    others = f"<section><p>{advice}</p><ul>{links}</ul></section>" * 4
    ours = f"Cette maison {MORE.removeprefix('Elle ')}"
    assert page(PRICE, others, f"<p>{ours}</p>").description == ours


def test_the_title_above_tells_what_a_text_is_about():
    ours = f"<section><h2>Maison avec garage et jardin</h2><div><p>{MORE}</p></div></section>"
    others = f"<section><h2>Autour</h2><div><p>{QUARTER}</p></div></section>"
    assert page(PRICE, ours, others).description == MORE


COOKIES = "<p>Ce site utilise des cookies pour mesurer son audience et améliorer ses services.</p>"
ADVICE = "<li><a href='/x'>Acheter une maison, un appartement ou un terrain : nos conseils</a></li>"


@pytest.mark.parametrize("written", [f"<div>{COOKIES * 3}</div>", f"<ul>{ADVICE * 5}</ul>"])
def test_a_page_without_a_text_of_its_own_has_none(written):
    assert page(PRICE, SIZE, written).description == ""


@pytest.mark.parametrize(
    "notice",
    [
        "Prix honoraires inclus, à la charge de l'acquéreur, affiché en agence.",
        "Honoraires à la charge du vendeur, affichés à l'agence.",
        "Barème affiché à l'agence et sur ce site.",
        "Montant estimé des dépenses annuelles d'énergie pour un usage standard.",
        "Montant moyen des charges annuelles de la copropriété.",
        "Les risques auxquels ce bien est exposé sont sur le site Géorisques.",
        "Exemple SARL, au capital de 1 000 €, RCS Nantes.",
        "Agent commercial, inscrit au RSAC de Nantes.",
        "Simulation de prêt sans engagement, chez nos partenaires.",
    ],
)
def test_the_legal_notice_after_a_text_is_no_part_of_it(notice):
    written = f"<div><p>{TEXT}</p><p>{MORE}</p><p>{notice}</p></div>"
    assert page(PRICE, written).description == f"{TEXT}\n{MORE}"


@pytest.mark.parametrize(
    ("times", "speaks_of", "more"),
    [
        (3, "votre maison, votre appartement, votre terrain ou votre garage", MORE),
        (
            1,
            "maison, appartement, studio, terrain, immeuble, garage",
            "Garage, cave et terrasse, avec une vue dégagée sur la rivière.",
        ),
    ],
)
def test_the_text_of_the_home_wins_over_those_of_the_agency(times, speaks_of, more):
    links = "".join(f"<li>Nos conseils n° {n}</li>" for n in range(9))
    agency = f"<section><p>Vendez avec nous : {speaks_of}.</p><ul>{links}</ul></section>"
    home = f"<div><p>{TEXT}</p><p>{more}</p></div>"
    assert page(PRICE, home, agency * times).description == f"{TEXT}\n{more}"


def photo(name: str, attribute: str = "src") -> str:
    return f'<img {attribute}="https://cdn.example/{name}">'


@pytest.mark.parametrize("attribute", ["src", "data-src", "data-lazy-src"])
def test_the_photos_are_those_of_the_fullest_folder(attribute):
    lazy = [
        one.replace("<img", '<img src="data:image/gif;base64,R0lGOD/x"', attribute != "src")
        for one in (photo("7/a.jpg", attribute), photo("7/b.jpg", attribute))
    ]
    others = map(photo, ("7/logo.jpg", "7/avatar.jpg", "7/agent.jpg", "7/plan.svg", "equipe/x.jpg"))
    found = page(PRICE, *others, *lazy).photos
    assert found == ("https://cdn.example/7/a.jpg", "https://cdn.example/7/b.jpg")


def test_the_photos_may_stand_behind_links():
    photos = tuple(f"https://cdn.example/7/{name}" for name in ("a.jpg", "b.png", "c.webp"))
    assert page(PRICE, *(f'<a href="{one}">Agrandir</a>' for one in photos)).photos == photos


def test_or_in_buttons_that_say_nothing_else():
    buttons = (f"<button>{photo(f'7/{name}.jpg')}<i>99 000 €</i></button>" for name in "ab")
    draft = page(*buttons, PRICE)
    assert draft.photos == ("https://cdn.example/7/a.jpg", "https://cdn.example/7/b.jpg")
    assert draft.known.price == 250_000


def test_the_photo_of_a_link_tells_which_folder():
    slides = (photo(f"site/{name}.jpg") for name in "abcd")
    large = f'<a href="https://cdn.example/7/a.jpg">{photo("7/small.jpg")}</a>'
    found = page(PRICE, *slides, large, photo("7/b.jpg")).photos
    assert found == ("https://cdn.example/7/small.jpg", "https://cdn.example/7/b.jpg")


@pytest.mark.parametrize(
    ("shown", "kept"),
    [
        (("a.jpg?w=900", "a.jpg?w=90", "b.jpg?w=900"), (0, 2)),
        (("a-1600x900.jpg", "a-150x150.jpg", "a.jpg", "b-1600x900.jpg"), (0, 3)),
        (("photo.php?id=1", "photo.php?id=2"), (0, 1)),
        (("plan-1.jpg", "plan-2.jpg"), (0, 1)),
    ],
)
def test_a_photo_in_two_sizes_is_shown_once(shown, kept):
    everywhere = tuple(f"https://cdn.example/7/{name}" for name in shown)
    once = tuple(everywhere[at] for at in kept)
    links = (f'<a href="{one}">Agrandir</a>' for one in everywhere)
    listed = ", ".join(f'"{one}"' for one in everywhere)
    head = data(f'{{"@type": "House", "image": [{listed}]}}')
    assert page(PRICE, *(f'<img src="{one}">' for one in everywhere)).photos == once
    assert page(PRICE, head=head).photos == once
    if not any("?" in one for one in shown):
        assert page(PRICE, *links).photos == once


def test_each_photo_may_have_a_folder_of_its_own():
    large, small = ([photo(f"{n}/{size}.jpg") for n in range(1, 5)] for size in ("large", "small"))
    found = page(photo("site/b.jpg"), "<p>Photos</p>", *large, *small, PRICE).photos
    assert found == tuple(f"https://cdn.example/{n}/large.jpg" for n in range(1, 5))
    head = '<meta property="og:image" content="https://cdn.example/7/a.jpg">'
    others = (
        photo(f"{folder}/{name}.jpg") for folder in ("site", "equipe", "ville") for name in "abc"
    )
    found = page(PRICE, photo("7/a.jpg"), *others, head=head).photos
    assert found == ("https://cdn.example/7/a.jpg",)


def test_an_image_without_an_address_in_the_data_is_left_out():
    images = '[{"url": {"@id": 1}}, {"url": "https://cdn.example/7/a.jpg"}, null]'
    head = data(f'{{"@type": "House", "image": {images}}}')
    assert page(PRICE, head=head).photos == ("https://cdn.example/7/a.jpg",)


def test_the_main_picture_tells_which_folder_and_one_alone_may_be_anything():
    head = '<meta property="og:image" content="https://cdn.example/7/a.jpg">'
    others = (photo("site/a.jpg"), photo("site/b.jpg"))
    assert page(PRICE, *others, photo("7/b.jpg"), head=head).photos == (
        "https://cdn.example/7/b.jpg",
    )
    assert page(PRICE, photo("equipe/x.jpg")).photos == ()


@pytest.mark.parametrize(
    "other",
    [
        photo("7/grande-banner.jpg"),
        photo("7/placeholder-600.webp"),
        photo("7/exemple-no-photo_2.jpg?s=300"),
        photo("7/noimage.jpg"),
        f'<div class="property-adviser">{photo("7/camille.jpg")}</div>',
        f'<div class="photoAgent">{photo("7/camille.jpg")}</div>',
        f'<div class="bloc conseiller-7">{photo("7/camille.jpg")}</div>',
        f'<div class="bloc_negociateur">{photo("7/camille.jpg")}</div>',
        f'<div class="card-mandataire"><p><a>{photo("7/camille.jpg")}</a></p></div>',
        f'<div class="haut-branding">{photo("7/enseigne.jpg")}</div>',
        f'<div class="bloc-contact">{photo("7/camille.jpg")}</div>',
        f'<a href="/">{photo("7/enseigne.jpg")}</a>',
        f'<a href="{SITE}"><b>{photo("7/enseigne.jpg")}</b></a>',
    ],
)
def test_what_stands_in_for_a_photo_and_a_portrait_are_left_out(other):
    ours = ("7/a.jpg", "7/piano_photo.jpg")
    found = page(PRICE, other, *map(photo, ours)).photos
    assert found == tuple(f"https://cdn.example/{one}" for one in ours)


def test_a_banner_does_not_tell_which_folder():
    head = '<meta property="og:image" content="https://cdn.example/site/default.jpg">'
    pictures = map(photo, ("site/grande-banner.jpg", "7/a.jpg", "7/b.jpg"))
    found = page(PRICE, *pictures, head=head).photos
    assert found == ("https://cdn.example/7/a.jpg", "https://cdn.example/7/b.jpg")


def test_icons_may_be_more_than_the_photos():
    icons = [photo(f"img/{name}") for name in ("a.png", "b.png", "c.gif?v=2")]
    found = page(PRICE, *icons, photo("7/a.jpg"), photo("7/b.jpg")).photos
    assert found == ("https://cdn.example/7/a.jpg", "https://cdn.example/7/b.jpg")
    drawn = [photo(f"7/{name}.png") for name in "abcd"]  # photos may be written that way too
    assert len(page(PRICE, *icons, *drawn).photos) == 4


def test_the_name_of_a_site_says_nothing_of_its_photos():
    ours = tuple(f"https://www.agents.example/7/{name}.jpg" for name in "ab")
    assert page(PRICE, *(f'<img src="{one}">' for one in ours)).photos == ours


def test_the_picture_of_another_home_goes_with_its_price():
    card = f'{photo("7/z.jpg")}<div><p>180 000 €</p><a href="/bien/8">Voir</a></div>'
    ours = f"{photo('7/a.jpg')}{photo('7/b.jpg')}<p>Belle vue</p>"
    found = page(PRICE, f"<div>{ours}<article>{card}</article></div>").photos
    assert found == ("https://cdn.example/7/a.jpg", "https://cdn.example/7/b.jpg")


# --- A page made to keep Scout busy ---------------------------------------------


def test_what_comes_after_ten_thousand_pieces_is_not_read():
    assert page(PRICE, "<p>Piscine : oui</p>", FAR * 900).known.pool is True
    assert page(PRICE, FAR * 900, "<p>Piscine : oui</p>").known.pool is None


def test_nor_is_what_comes_after_ten_thousand_letters_of_a_piece():
    texts = (f"<p>{'x ' * times}DPE : C, GES : B.</p>" for times in (10, 6_000))
    short, long = (page(PRICE, text).known for text in texts)
    assert (short.energy_class, long.energy_class) == (EnergyClass.C, None)


@pytest.mark.parametrize(
    "piece",
    [
        "<p>250 000 €</p>",
        "<div><p>1 €",
        "<p>Surface</p>",
        "<li>A</li>",
        "<p>44000 Nantes</p>",
        '<a href="/bien/8">1 €</a>',
        "1 \N{REPLACEMENT CHARACTER} dpe-",
        f'<a href="/{"7" * 100_000}/a">Voir</a>',
        '<button><img src="/7/a.jpg"></button>',
        "<li>1 Chambre</li>",
        "charges annuelles ",
        '<i data-a="A" data-b="kwh"></i>',
    ],
)
def test_a_huge_page_is_soon_read(piece, monkeypatch):
    from scout.search.local import anypage

    around = f'<div class="{"a " * 4_000}">'
    many = piece * (600_000 // len(piece))
    soup = anypage.read_html(f"<h1>{TITLE}</h1>{PRICE}{around}{many}")
    monkeypatch.setattr(anypage, "read_html", lambda _: soup)  # its time is not ours
    started = process_time()
    assert page().known.price == 250_000
    in_time(process_time() - started, 5)  # half a second on a recent computer


# --- What is left to Claude ------------------------------------------------------


def test_what_no_rule_can_read_is_left_as_a_person_sees_it():
    text = (PAGES / "rows.html").read_text(encoding="utf-8")
    left = left_to_read(Page(f"{SITE}/bien/maison-5-pieces-reze-7/", text))
    lines = left.text.splitlines()
    assert "À deux pas du tramway" in left.text
    assert "249 900 €" in lines  # its figure and its unit were in two elements
    assert not [line for line in lines if "<" in line or not line.strip()]
    uploads = f"{SITE}/wp-content/uploads/2026/10"
    assert left.photos == (f"{uploads}/facade.jpg", f"{uploads}/sejour.jpg")
    whole = read(f"{SITE}/bien/maison-5-pieces-reze-7/", "rows.html")
    assert left.photos == whole.photos


def test_neither_the_menus_nor_the_other_homes_are_left_to_claude():
    other = '<div><a href="/annonces/maison-8">Maison à Vertou</a><p>99 000 €</p></div>'
    words = "<p>Une maison claire, au calme, avec son jardin et ses deux terrasses.</p>" * 6
    text = f"<body><nav>Acheter Louer</nav><h1>{TITLE}</h1>{words}{other}</body>"
    left = left_to_read(Page(HERE, text)).text
    assert left.startswith(TITLE)
    assert "Une maison claire" in left
    for unwanted in ("Acheter", "Vertou", "99 000"):
        assert unwanted not in left


@pytest.mark.parametrize("words", ["<p>Une maison claire, au calme.</p>" * 20, ""])
@pytest.mark.parametrize("top", ["<header>{}</header>", "<div role='banner'><p>{}</p></div>"])
def test_who_is_signed_in_is_not_told_to_claude(top, words):
    """Not even when all the words of the page are left, for want of enough of them."""
    signed_in = top.format("Bonjour Camille Exemple <b>Ma recherche : 350 000 € maximum</b>")
    left = left_to_read(Page(HERE, f"<body>{signed_in}<h1>{TITLE}</h1>{PRICE}{words}</body>")).text
    assert TITLE in left
    assert "250 000 €" in left
    assert "Camille" not in left
    assert "350 000" not in left


@pytest.mark.parametrize(
    "page",
    [
        f"<main><header><h2>{TITLE}</h2>{PRICE}</header></main>",
        f"<article><header><p>{TITLE}</p>{PRICE}</header></article>",
        f"<header><h1>{TITLE}</h1>{PRICE}</header>",
    ],
)
def test_the_top_of_the_listing_itself_is_left_to_claude(page):
    left = left_to_read(Page(HERE, f"<body>{page}<p>{'Une maison claire. ' * 20}</p></body>")).text
    assert TITLE in left
    assert "250 000 €" in left


def test_a_page_that_would_be_left_without_words_is_left_whole():
    """Its home is where nobody would look for it: in a form, in a menu."""
    text = f"<body><h1>Annonce</h1><form><p>{TITLE}</p>{PRICE}{SIZE}</form></body>"
    left = left_to_read(Page(HERE, f"{text}<script>var a = 1</script>")).text
    assert "250 000 €" in left
    assert "Surface habitable : 112 m²" in left
    assert "var a" not in left
