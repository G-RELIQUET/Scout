"""Arthurimmo, on invented pages that have the bones of the real ones."""

import asyncio
from pathlib import Path

import pytest

from scout.core.errors import PageGoneError, SiteChangedError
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
from scout.search.sources.arthurimmo import Arthurimmo
from scout.search.sources.base import Page, Target
from scout.search.words import says_sold

PAGES = Path(__file__).parents[2] / "fixtures" / "arthurimmo"
LISTINGS = "https://www.arthurimmo.com/annonces"
FLAT = f"{LISTINGS}/achat/appartement/angers-49000/9900001.htm"
HOUSE = f"{LISTINGS}/achat/maison/angers-49000/9900001.htm"
PLOT = f"{LISTINGS}/achat/terrain/clisson-44190/9900003.htm"
# What marks a letter in the drawing of the classes of climate.
MARK = (
    '<g transform="translate(40, 0)"><g transform="translate(64, 34)">'
    "<text><tspan>21</tspan></text><text><tspan>kg CO₂/m².an</tspan></text></g></g>"
)


def read(url: str, name: str, *changes: tuple[str, str]) -> ListingDraft:
    """The invented page, once changed the way a site could."""
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return Arthurimmo().read_page(Page(url, text))


def row(label: str, value: str) -> str:
    """One line of the lists of a page."""
    return f'<div class="text-gray-900">{label}</div>\n<div class="text-gray-900">{value}</div>'


def instead(label: str, old: str, new: str) -> tuple[str, str]:
    """Another value beside this label."""
    return row(label, old), row(label, new)


def more(*rows: tuple[str, str]) -> tuple[str, str]:
    """Lines added to the features of the flat."""
    first = row("Etat général", "Excellent")
    return first, "</li>\n<li>".join([first, *(row(*one) for one in rows)])


# --- The list -------------------------------------------------------------------


def test_a_survey_keeps_the_homes_for_sale_the_most_recent_last():
    class Door:
        async def file(self, url: str) -> bytes:
            assert url == "https://www.arthurimmo.com/sitemap.xml"
            return (PAGES / "sitemap.xml").read_bytes()

    houses_in_saint_nazaire = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44184"})),))
    target = Target(houses_in_saint_nazaire, load_towns())
    found = asyncio.run(Arthurimmo().discover(target, Door()))
    # The second one may be a house: its address doesn't tell.
    assert [lead.external_id for lead in found.leads] == ["9900004", "9900005", "9900012"]
    assert (found.listed, found.unplaced) == (5, 0)


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "kind", "city", "postcode", "insee"),
    [
        ("maison/l-isle-adam-95290", Kind.HOUSE, "l isle adam", "95290", "95313"),
        ("appartement/paris-19-75019", Kind.APARTMENT, "paris 19", "75019", "75119"),
        ("terrain/clisson-44190", Kind.LAND, "clisson", "44190", "44043"),
        ("immeuble/angers-49000", Kind.BUILDING, "angers", "49000", "49007"),
        ("autre/angers-49000", None, "angers", "49000", "49007"),
    ],
)
def test_an_address_says_what_is_for_sale_and_where(path, kind, city, postcode, insee):
    url = f"{LISTINGS}/achat/{path}/7.htm"
    draft = Arthurimmo().read_address(url)
    known = draft.known
    assert (draft.source, draft.external_id, draft.url) == ("arthurimmo", "7", url)
    assert (known.kind, known.city, known.postcode) == (kind, city, postcode)
    assert [town.insee for town in load_towns().of(known)] == [insee]
    assert (known.transaction, known.sale_forms) == (Transaction.SALE, None)
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


def test_a_life_annuity_is_known_from_the_address():
    known = Arthurimmo().read_address(f"{LISTINGS}/viager/maison/angers-49000/7.htm").known
    assert (known.transaction, known.kind) == (Transaction.SALE, Kind.HOUSE)
    assert known.sale_forms == {SaleForm.LIFE_ANNUITY}


@pytest.mark.parametrize(
    "address",
    [
        f"{LISTINGS}/location/maison/angers-49000/9900001.htm",
        f"{LISTINGS}/location-vacances/maison/angers-49000/9900001.htm",
        f"{LISTINGS}/neuf/appartement/angers-49000/9900001.htm",  # a whole programme
        f"{LISTINGS}/achat/commerce/angers-49000/9900001.htm",
        f"{LISTINGS}/achat/parking/angers-49000/9900001.htm",
        f"{LISTINGS}/achat/bureau/angers-49000/9900001.htm",
        f"{LISTINGS}/achat/local-industriel/angers-49000/9900001.htm",
        f"{LISTINGS}/achat/maison/angers-49000/9900001/photos.htm",
        f"{LISTINGS}/achat/maison/angers-49000.htm",
        "https://www.arthurimmo.com/en/annonces/achat/maison/angers-49000/9900001.htm",
        "https://www.arthurimmo.com/immobilier/achat/immo-angers-49000/bien-maison",
        "https://angers.arthurimmo.com/annonces/achat/maison/angers-49000/9900001.htm",
    ],
)
def test_any_other_address_is_not_a_listing(address):
    assert Arthurimmo().read_address(address) is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        condition=Condition.GOOD,
        city="Angers",
        postcode="49000",
        price=215_000,
        condo_fees=1_380,
        living_area=68,
        rooms=3,
        bedrooms=2,
        bathrooms=2,
        orientations=frozenset({Orientation.SOUTH, Orientation.WEST}),
        parking_spaces=2,
        storage_rooms=frozenset({StorageRoom.CELLAR}),
        floor=4,
        top_floor=True,
        energy_class=EnergyClass.D,
        ghg_class=EnergyClass.C,
        heating=frozenset({Heating.GAS, Heating.COLLECTIVE}),
        year_built=1972,
        seller=Seller.PROFESSIONAL,
        photo_count=9,
    )
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}
    assert (draft.external_id, draft.url) == ("9900001", FLAT)
    assert draft.published_at is None  # « Mise à jour le » moves on its own


def test_a_plot_is_read_whole():
    draft = read(PLOT, "plot.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="Clisson",
        postcode="44190",
        price=98_000,
        land_area=1_640,
        seller=Seller.PROFESSIONAL,
        photo_count=2,
    )
    assert draft.title == ""
    assert draft.description == "Terrain plat inventé, hors lotissement.\nLibre de constructeur."


def test_the_title_of_the_agency_is_kept_apart_from_its_text():
    draft = read(FLAT, "flat.html")
    assert draft.title == "Dernier étage, plein sud & au calme"
    assert draft.description.splitlines() == [
        "Au quatrième et dernier étage, un appartement inventé.",
        "",
        "Deux chambres sur cour.",
        "Cave en sous-sol.",
    ]


def test_words_in_bold_inside_the_text_are_not_a_title():
    draft = read(PLOT, "plot.html", ("Terrain plat inventé", "<b>Terrain plat</b> inventé"))
    assert draft.title == ""
    assert draft.description.startswith("Terrain plat inventé, hors lotissement.\n")


@pytest.mark.parametrize(
    ("url", "name", "shown"),
    [
        (FLAT, "flat.html", ["9900001/a", "9900001/b", "9900001/c", "9900001/d", "9900001/e"]),
        (PLOT, "plot.html", ["9900003/a", "9900003/b"]),  # twice there, for a virtual tour
    ],
)
def test_the_photos_are_those_of_this_home(url, name, shown):
    """Neither the portrait of the agent, nor the photos of another listing."""
    assert read(url, name).photos == tuple(
        f"https://media.studio-net.example/biens/{photo}?width=1920&height=1440" for photo in shown
    )


def test_a_life_annuity_is_still_one_once_its_page_is_read():
    known = read(f"{LISTINGS}/viager/appartement/angers-49000/9900001.htm", "flat.html").known
    assert known.sale_forms == {SaleForm.LIFE_ANNUITY}


def test_a_home_of_no_common_type_is_read_all_the_same():
    known = read(f"{LISTINGS}/achat/autre/angers-49000/9900001.htm", "flat.html").known
    assert (known.kind, known.price, known.living_area) == (None, 215_000, 68)
    assert (known.floor, known.top_floor) == (None, None)


def test_the_area_of_a_plot_is_never_one_to_live_in():
    typed = row("Référence", "TEST-3"), row("Surface habitable", "90 m²")
    known = read(PLOT, "plot.html", typed).known
    assert (known.living_area, known.land_area) == (None, 1_640)


def test_the_type_of_a_home_may_hold_the_word_that_comes_before_its_town():
    known = read(PLOT, "plot.html", ("Terrain\n", "Terrain à bâtir\n")).known
    assert (known.city, known.postcode) == ("Clisson", "44190")


@pytest.mark.parametrize(
    ("said", "detached"),
    [("Maison de village", None), ("Maison mitoyenne", False), ("Maison individuelle", True)],
)
def test_the_type_of_a_house_may_say_whether_it_shares_a_wall(said, detached):
    known = read(HOUSE, "flat.html", (" Appartement\n", f" {said}\n")).known
    assert known.detached is detached


@pytest.mark.parametrize(
    ("label", "floors", "expected"),
    [
        ("Rez-de-chaussée", "4", (0, False)),
        ("1er", "4", (1, False)),
        ("4ème", "2", (4, None)),  # one of the two is wrong
        ("4ème", "", (4, None)),
        ("Plain-pied", "4", (None, None)),
    ],
)
def test_the_top_floor_needs_the_number_of_floors(label, floors, expected):
    building = instead("Nombre d&#039;étages", "4", floors)
    known = read(FLAT, "flat.html", instead("Etage", "4ème", label), building).known
    assert (known.floor, known.top_floor) == expected


@pytest.mark.parametrize(
    ("label", "single_level"),
    [("Plain-pied", True), ("Rez-de-chaussée", None), ("4ème", None)],
)
def test_a_house_is_on_no_floor(label, single_level):
    known = read(HOUSE, "flat.html", instead("Etage", "4ème", label)).known
    assert (known.floor, known.top_floor) == (None, None)
    assert known.single_level is single_level


@pytest.mark.parametrize(
    ("label", "condition"),
    [
        ("Neuf", Condition.GOOD),  # also said of an old building
        ("Bon", Condition.GOOD),
        ("A rafraîchir", Condition.TO_REFRESH),
        ("A rénover", Condition.MAJOR_WORKS),
        ("Un mot jamais vu", None),
    ],
)
def test_the_condition_is_one_word(label, condition):
    known = read(FLAT, "flat.html", instead("Etat général", "Excellent", label)).known
    assert (known.condition, known.newness) == (condition, None)


@pytest.mark.parametrize(
    ("label", "heating"),
    [
        ("individuel pompe radiateur", {Heating.HEAT_PUMP}),
        ("individuel pompe à chaleur sol", {Heating.HEAT_PUMP}),
        ("individuel electrique climatisation", {Heating.ELECTRIC}),
        ("individuel radiateur", None),
    ],
)
def test_a_pump_that_heats_is_a_heat_pump(label, heating):
    known = read(FLAT, "flat.html", instead("Chauffage", "collectif gaz radiateur", label)).known
    assert known.heating == heating


def test_what_stands_beside_the_price_is_no_part_of_it():
    buttons = '<div class="flex space-x-3">'
    known = read(FLAT, "flat.html", (buttons, f"{buttons}soit 990 € / mois")).known
    assert known.price == 215_000


@pytest.mark.parametrize(
    ("label", "a_year"),
    [
        ("1 210,40 € / an", 1_210),
        ("300,00 € / trimestre", 1_200),
        ("115,00 €", None),  # a month, or a year?
        ("900,00 € / an", None),  # the property tax, typed in both boxes
    ],
)
def test_condo_fees_are_those_of_a_year(label, a_year):
    fees = instead("Charges de copropriété", "115,00 € / mois", label)
    assert read(FLAT, "flat.html", fees).known.condo_fees == a_year


def test_a_feature_is_read_whether_it_is_ticked_or_counted():
    """Only « Piscine » and « Sous-sol » have been met. The others should look like them."""
    known = read(
        FLAT,
        "flat.html",
        more(("Piscine", "Oui"), ("Jardin", "Oui"), ("Ascenseur", "Oui")),
        more(("Balcon", "Oui"), ("Terrasse", "2"), ("Loggia", "1")),
        more(("Sous-sol", "1"), ("Grenier", "Oui"), ("Nb parking", "1")),
    ).known
    assert (known.pool, known.garden, known.lift) == (True, True, True)
    assert known.outdoor_spaces == set(OutdoorSpace)
    assert known.storage_rooms == set(StorageRoom)
    assert known.parking_spaces == 3  # with the two garages


@pytest.mark.parametrize("nothing", ["Non", "0", ""])
def test_a_no_may_be_a_box_that_nobody_filled_in(nothing):
    known = read(
        FLAT,
        "flat.html",
        more(("Piscine", nothing), ("Ascenseur", nothing), ("Balcon", nothing)),
        instead("Cave", "1", nothing),
        instead("Garage", "Oui", nothing),
        instead("Nb garage", "2", nothing),
    ).known
    assert (known.pool, known.lift, known.outdoor_spaces) == (None, None, None)
    assert (known.storage_rooms, known.parking_spaces) == (None, None)


@pytest.mark.parametrize(
    "changes",
    [[instead("Nb garage", "2", "")], [more(("Parking", "Oui"))]],
    ids=["garage", "parking"],
)
def test_a_place_that_nobody_counted_may_be_a_double_one(changes):
    known = read(FLAT, "flat.html", *changes).known
    assert (known.parking_spaces, known.parking) == (None, True)


# --- What may go wrong ----------------------------------------------------------


def test_a_listing_taken_down_leads_to_a_list():
    with pytest.raises(PageGoneError):
        read("https://www.arthurimmo.com/immobilier/achat/immo-angers-49000", "flat.html")


@pytest.mark.parametrize(
    "change",
    [
        ("h1", "h3"),
        ("à Angers", "Angers"),
        ('<div class="flex-shrink-0 mt-2">', "<section>"),  # which holds the price
        ('x-ref="content"', 'x-ref="text"'),
        ("<li", "<p"),
    ],
)
def test_a_page_of_another_shape_is_a_change_of_the_site(change):
    with pytest.raises(SiteChangedError):
        read(FLAT, "flat.html", change)


def test_a_price_on_request_is_left_out():
    known = read(FLAT, "flat.html", ("215 000 €", "Nous consulter")).known
    assert (known.price, known.living_area) == (None, 68)


def test_a_value_of_another_kind_is_left_out():
    known = read(
        FLAT,
        "flat.html",
        instead("Surface habitable", "68 m²", "60 à 70 m²"),
        instead("Nombre de pièces", "3", "trois"),
        instead("Nombre de salles de bain", "1", "1 ou 2"),
        instead("Etage", "4ème", "dernier"),
        instead("Orientation", "ouest,sud", "Oui"),
        instead("Année de construction", "1972", "N/C"),
        instead("Charges de copropriété", "115,00 € / mois", "N/C / mois"),
    ).known
    assert (known.living_area, known.rooms, known.floor, known.top_floor) == (None,) * 4
    assert (known.orientations, known.year_built, known.condo_fees) == (None,) * 3
    assert (known.price, known.bedrooms, known.bathrooms) == (215_000, 2, 1)  # one shower room


@pytest.mark.parametrize(
    ("change", "energy_class", "ghg_class"),
    [
        (("&amp;letter=D", "&amp;letter="), None, "C"),
        (("&amp;letter=D", ""), None, "C"),
        (("/badge/dpe?", "/badge/energie?"), None, "C"),
        (('id="GES"', 'id="climat"'), "D", None),
        ((MARK, ""), "D", None),
        (('<path fill="#A1DEFB"/>', "<g></g>"), "D", None),  # every letter looks marked
    ],
)
def test_the_classes_are_read_apart_from_each_other(change, energy_class, ghg_class):
    known = read(FLAT, "flat.html", change).known
    assert (known.energy_class, known.ghg_class) == (energy_class, ghg_class)


def test_only_the_agency_may_say_that_a_home_is_sold():
    """No mark of the site has been met: ``says_sold`` looks at the title, then at the text."""
    title = "Dernier étage, plein sud &amp; au calme"
    for said, is_sold in ((title, False), ("VENDU", True), ("Sous compromis - T3", True)):
        draft = read(FLAT, "flat.html", (title, said))
        assert says_sold(draft, Arthurimmo.info.label) is is_sold
