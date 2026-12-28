"""Noovimo, on invented pages that have the bones of the real ones."""

import asyncio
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
    Seller,
    StorageRoom,
    Transaction,
)
from scout.core.scope import Scope, Zone
from scout.search.sources.base import Page, Target
from scout.search.sources.noovimo import Noovimo

PAGES = Path(__file__).parents[2] / "fixtures" / "noovimo"
SALES = "https://www.noovimo.fr/biens-a-vendre"
FLAT = f"{SALES}/99001-appartement-3-pieces-angers"
PLOT = f"{SALES}/99002-terrain-guerande"


def read(url: str, name: str, *changes: tuple[str, str]) -> ListingDraft:
    """The invented page, once changed the way a site could."""
    text = (PAGES / name).read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return Noovimo().read_page(Page(url, text))


def row(label: str, value: str) -> str:
    """A feature, as the page writes it."""
    return (
        f'<div class="ac_list-item"><div class="ac_list-item_txt">{label}</div>'
        f'<div class="ac_list-item_txt is_bis">{value}</div></div>'
    )


# --- The list -------------------------------------------------------------------


def test_a_survey_counts_only_the_homes_for_sale_and_ends_with_the_most_recent():
    class Door:
        async def file(self, url: str) -> bytes:
            assert url == "https://www.noovimo.fr/sitemap.xml"
            return (PAGES / "sitemap.xml").read_bytes()

    houses_in_saint_nazaire = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44184"})),))
    target = Target(houses_in_saint_nazaire, load_towns())
    found = asyncio.run(Noovimo().discover(target, Door()))
    assert [lead.external_id for lead in found.leads] == ["9904", "99004"]
    assert (found.listed, found.unplaced) == (5, 1)  # one address does not name its town


# --- The address ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "reference", "kind", "rooms", "city"),
    [
        ("9904-maisonvilla-10-pieces-le-mans", "9904", Kind.HOUSE, 10, "le mans"),
        ("99001-appartement-1-piece-angers/", "99001", Kind.APARTMENT, 1, "angers"),
        ("99002-terrain-guerande", "99002", Kind.LAND, None, "guerande"),
        ("99003-immeuble-saint-nazaire", "99003", Kind.BUILDING, None, "saint nazaire"),
        ("99004-chateau-12-pieces-segre", "99004", Kind.HOUSE, 12, "segre"),
        ("99005-maisonvilla-chateau-thebaud", "99005", Kind.HOUSE, None, "chateau thebaud"),
        ("99006-maisonvilla-4-pieces", "99006", Kind.HOUSE, 4, None),
        ("99007-inconnu-4-pieces-angers", "99007", None, 4, "angers"),  # its page may tell
    ],
)
def test_an_address_says_what_is_for_sale_and_where(path, reference, kind, rooms, city):
    url = f"{SALES}/{path}"
    draft = Noovimo().read_address(url)
    known = draft.known
    assert (draft.source, draft.external_id, draft.url) == ("noovimo", reference, url)
    assert (known.kind, known.rooms, known.city) == (kind, rooms, city)
    assert known.transaction is Transaction.SALE
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


@pytest.mark.parametrize(
    "path",
    [
        "/biens-a-vendre",
        "/biens-a-vendre/99001-boutique-angers",
        "/biens-a-vendre/99001-bureaux-angers",
        "/biens-a-vendre/99001-cave-angers",
        "/biens-a-vendre/99001-local-2-pieces-angers",
        "/biens-a-vendre/99001-parkingbox-angers",
        "/biens-a-vendre/99001-appartement-3-pieces-angers/photos",
        "/bien-a-louer/99001-appartement-3-pieces-angers",
        "/blog/exemple",
    ],
)
def test_any_other_address_is_not_a_listing(path):
    assert Noovimo().read_address(f"https://www.noovimo.fr{path}") is None


# --- The page -------------------------------------------------------------------


def test_a_flat_is_read_whole():
    draft = read(FLAT, "flat.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.APARTMENT,
        city="Angers",
        postcode="49000",
        price=218_500,
        condo_fees=1_390,
        living_area=68.4,
        rooms=3,
        bedrooms=2,
        bathrooms=2,
        outdoor_spaces=frozenset({OutdoorSpace.BALCONY, OutdoorSpace.TERRACE}),
        orientations=frozenset({Orientation.SOUTH, Orientation.WEST}),
        parking_spaces=3,
        storage_rooms=frozenset({StorageRoom.CELLAR}),
        floor=2,
        top_floor=False,
        lift=True,
        energy_class=EnergyClass.C,
        ghg_class=EnergyClass.B,
        heating=frozenset({Heating.GAS, Heating.COLLECTIVE}),
        year_built=1972,
        seller=Seller.PROFESSIONAL,
    )
    assert {fact.origin for fact in draft.facts} == {Origin.FIELD}
    assert (draft.external_id, draft.url) == ("99001", FLAT)
    assert draft.title == "T3 traversant, balcon & garage"
    assert f"{draft.published_at:%Y-%m-%d %H:%M}" == "2026-11-05 09:30"
    assert draft.photos == tuple(
        f"https://photos.noovimo.example/99001/{name}.webp" for name in "abc"
    )


def test_the_description_is_the_text_of_the_agent():
    """The structured data only have a sentence made by the site."""
    assert read(FLAT, "flat.html").description.splitlines() == [
        "Au deuxième étage, cet appartement inventé s'ouvre sur une cour plantée.",
        "",
        "Séjour de 24 m², deux chambres.",
        "Camille Exemple, 06 39 98 12 34, camille@noovimo.example",
        "- Annonce inventée pour un essai -",
    ]


def test_a_plot_has_land_and_nothing_to_live_in():
    draft = read(PLOT, "plot.html")
    assert draft.known == Facts(
        transaction=Transaction.SALE,
        kind=Kind.LAND,
        city="Guérande",
        postcode="44350",
        price=118_000,
        land_area=640,
        seller=Seller.PROFESSIONAL,
    )
    without_its_row = read(PLOT, "plot.html", (row("Surface terrain", "640 m²"), ""))
    assert without_its_row.known == draft.known


def test_the_land_of_a_house_is_not_its_living_area():
    known = read(
        f"{SALES}/99004-maisonvilla-10-pieces-angers",
        "flat.html",
        ("3 pièce(s)", "10 pièce(s)"),
        (row("Étage", "2"), row("Surface terrain", "1 430 m²")),
        (row("Cave", "Oui"), row("Piscine", "Oui")),
    ).known
    assert (known.rooms, known.living_area, known.land_area) == (10, 68.4, 1_430)
    assert (known.pool, known.storage_rooms) == (True, None)


@pytest.mark.parametrize(
    ("word", "said", "kind"),
    [
        ("inconnu", "maison/villa", Kind.HOUSE),
        ("inconnu", "château", Kind.HOUSE),
        ("inconnu", "local", Kind.OTHER),
        ("inconnu", "inconnu", None),
        ("maisonvilla", "immeuble", Kind.BUILDING),  # put right since by the agent
        ("maisonvilla", "inconnu", Kind.HOUSE),
    ],
)
def test_the_page_has_the_last_word_on_the_kind(word, said, kind):
    url = f"{SALES}/99001-{word}-3-pieces-angers"
    known = read(url, "flat.html", ("appartement à vendre", f"{said} à vendre")).known
    assert known.kind is kind


def test_a_zero_is_what_nobody_filled_in():
    counted = {
        "Nb de salle de bains": "1",
        "Nb de salle d'eau": "1",
        "Nb de balcons": "1",
        "Nb de parkings": "1",
        "Nb de boxes": "2",
        "Année de construction": "1972",
    }
    known = read(
        FLAT,
        "flat.html",
        *((row(label, value), row(label, "0")) for label, value in counted.items()),
        ("3 pièce(s)", "0 pièce(s)"),
        ('"numberOfBedrooms": "2"', '"numberOfBedrooms": "0"'),
    ).known
    names = ("rooms", "bedrooms", "bathrooms", "parking_spaces", "year_built")
    assert [getattr(known, name) for name in names] == [None] * 5
    assert known.outdoor_spaces == {OutdoorSpace.TERRACE}


@pytest.mark.parametrize(
    ("floor", "levels", "expected"),
    [
        ("0", "3", (0, False)),
        ("2", "4", (2, False)),
        ("2", "3", (2, None)),  # the last one, or the next to last without the ground floor
        ("2", "2", (2, None)),
        ("2", "0", (2, None)),
        ("", "5", (None, None)),
    ],
)
def test_the_number_of_levels_only_tells_of_the_floors_above(floor, levels, expected):
    changes = (
        (row("Étage", "2"), row("Étage", floor)),
        (row("Nombre de niveaux", "5"), row("Nombre de niveaux", levels)),
    )
    known = read(FLAT, "flat.html", *changes).known
    assert (known.floor, known.top_floor) == expected


@pytest.mark.parametrize(
    ("charges", "fees"),
    [("115 €/mois", 1_380), ("115 €", None), ("À préciser €/mois", None)],
)
def test_charges_told_by_the_month_are_counted_for_a_year(charges, fees):
    known = read(
        FLAT,
        "flat.html",
        (row("Charges annuelles copropriété", "1 390 €/an"), ""),
        ("115 €/mois", charges),
    ).known
    assert known.condo_fees == fees


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        (
            "Maison de ville au calme, jardin clos, garage et six caves",
            "Maison de ville au calme, jardin clos, garage et six caves",
        ),
        (
            "Maison de ville au calme   jardin clos   garage et grand ate",
            "Maison de ville au calme jardin clos garage et grand ate…",
        ),
        (  # the sixtieth character was a space
            "Maison de ville au calme, jardin clos, garage, à vendre sur",
            "Maison de ville au calme, jardin clos, garage, à vendre sur…",
        ),
    ],
)
def test_a_title_that_the_site_cuts_says_so(written, shown):
    assert read(FLAT, "flat.html", ("T3 traversant, balcon &amp; garage", written)).title == shown


def test_a_town_keeps_its_apostrophe():
    known = read(PLOT, "plot.html", ("Guérande", "Saint-Barthélemy-d&#x27;Anjou")).known
    assert known.city == "Saint-Barthélemy-d'Anjou"


# --- What may go wrong ----------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        ("Exclusivité", "Vendu"),
        ("Exclusivité", "SOUS COMPROMIS"),
        ('"listingStatus": "active"', '"listingStatus": "sold"'),
    ],
)
def test_a_home_that_can_no_longer_be_bought_is_gone(change):
    with pytest.raises(SoldError):
        read(FLAT, "flat.html", change)


@pytest.mark.parametrize("badge", ["Coup de cœur", "Vendu loué"])
def test_any_other_badge_leaves_it_for_sale(badge):
    assert read(FLAT, "flat.html", ("Exclusivité", badge)).known.price == 218_500


def test_a_listing_taken_down_leads_elsewhere():
    with pytest.raises(PageGoneError):
        read(SALES, "flat.html")


def test_a_page_without_its_data_is_a_change_of_the_site():
    with pytest.raises(SiteChangedError):
        read(FLAT, "flat.html", ("RealEstateListing", "Thing"))


@pytest.mark.parametrize("lost", ['class="ac_list-item"', 'class="ac_description"'])
def test_the_essential_is_read_without_the_rest_of_the_page(lost, caplog):
    known = read(FLAT, "flat.html", (lost, 'class="new"')).known
    assert (known.price, known.living_area, known.rooms, known.city) == (218_500, 68.4, 3, "Angers")
    assert "says less than usual" in caplog.text


@pytest.mark.parametrize(
    "change",
    [
        ('"floorSize": {', '"floorSize": [], "x": {'),
        ('"address": {\n', '"address": null, "x": {\n'),
        ('"numberOfBedrooms": "2"', '"numberOfBedrooms": ["2"]'),
        ('"description": "appartement', '"description": 7, "x": "appartement'),
        ('"datePosted": "2026', '"datePosted": {}, "x": "2026'),
        ('"listingStatus": "active"', '"listingStatus": ["active"]'),
        ('<div class="ac_list-item_txt is_bis">2</div>', ""),
        ("<h1", "<h3"),
    ],
)
def test_data_of_another_shape_is_left_out(change):
    known = read(FLAT, "flat.html", change).known
    assert (known.kind, known.price) == (Kind.APARTMENT, 218_500)
