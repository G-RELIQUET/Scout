"""French words for the facts of a listing, its title and its town."""

from dataclasses import replace
from time import process_time

import pytest

from scout.core.listing import FACT_NAMES, Fact, Origin
from scout.dashboard.api import wording
from tests.fakes import a_listing

NBSP = "\u202f"
EXAMPLES = {
    "price": (349_000, f"349{NBSP}000{NBSP}€"),
    "condo_fees": (1200, f"1{NBSP}200{NBSP}€ par an"),
    "living_area": (92.5, f"92,5{NBSP}m²"),
    "land_area": (1450, f"1{NBSP}450{NBSP}m²"),
    "rooms": (3, "3"),
    "bedrooms": (0, "0"),
    "bathrooms": (2, "2"),
    "single_level": (True, "oui"),
    "floor": (3, "3"),
    "top_floor": (False, "non"),
    "lift": (True, "oui"),
    "energy_class": ("D", "D"),
    "ghg_class": ("B", "B"),
    "heating": ({"wood", "gas"}, "gaz, bois"),
    "garden": (False, "non"),
    "garden_area": (300, f"300{NBSP}m²"),
    "outdoor_spaces": ({"terrace", "balcony"}, "balcon, terrasse"),
    "pool": (True, "oui"),
    "orientations": ({"west", "south"}, "sud, ouest"),
    "views": ({"not_overlooked", "open"}, "dégagée, sans vis-à-vis"),
    "parking_spaces": (1, "1"),
    "storage_rooms": ({"attic", "cellar"}, "cave, grenier"),
    "kind": ("house", "maison"),
    "detached": (True, "oui"),
    "sale_forms": ({"tenanted"}, "bien loué"),
    "condition": ("to_refresh", "à rafraîchir"),
    "year_built": (1987, "1987"),
    "newness": ("existing", "ancien"),
    "seller": ("private", "particulier"),
    "photo_count": (12, "12"),
}
"""One of each fact, in the order of the page, and how a buyer reads it."""


def read(**fields) -> dict[str, str]:
    """The text of each fact of a listing that says only this."""
    nothing = {"kind": None, "city": None, "postcode": None, "insee": None}
    return {line.name: line.text for line in wording.facts(a_listing(**nothing | fields))}


def test_no_fact_is_forgotten():
    elsewhere = {"city", "postcode"}  # at the top of the page
    hidden = {"transaction", "insee", "latitude", "longitude"}  # sales only, and not an address
    hidden.add("sale_unsure")  # not a fact, a doubt
    assert FACT_NAMES - wording.FACTS.keys() == elsewhere | hidden
    assert wording.FACTS.keys() == EXAMPLES.keys()


def test_every_fact_is_written_for_a_buyer_in_the_order_of_their_questions():
    listing = {name: value for name, (value, _) in reversed(EXAMPLES.items())}
    texts = {name: text for name, (_, text) in EXAMPLES.items()}
    assert list(read(**listing, latitude=47.2, longitude=-1.5).items()) == list(texts.items())


def test_each_line_has_its_own_name():
    labels = [label for label, _ in wording.FACTS.values()]
    assert len(set(labels)) == len(labels)


@pytest.mark.parametrize(
    ("fact", "value", "text"),
    [
        ("floor", 0, "rez-de-chaussée"),
        ("sale_forms", set(), "classique"),
        ("orientations", set(), "non"),
        ("heating", {"other"}, "autre"),
        ("kind", "other", "autre"),
    ],
)
def test_unusual_values_read_well_too(fact, value, text):
    assert read(**{fact: value}) == {fact: text}


def test_what_is_not_stated_has_no_line():
    assert read() == {}


@pytest.mark.parametrize(
    ("origin", "text"),
    [
        (Origin.FIELD, "champ de l'annonce"),
        (Origin.TEXT, "lu dans le texte"),
        (Origin.WORDS, "lu dans le texte"),
        (Origin.ADDRESS, "adresse de la page"),
        (Origin.PUBLIC, "données publiques"),
    ],
)
def test_each_fact_says_where_it_comes_from(origin, text):
    fact = Fact("land_area", 320, origin, quote="un terrain de 320 m²")
    line = next(line for line in wording.facts(a_listing(fact)) if line.name == "land_area")
    assert (line.label, line.origin, line.quote) == ("Surface du terrain", text, fact.quote)


def test_of_two_origins_only_the_most_trusted_shows():
    texts = (
        Fact("rooms", 6, Origin.ADDRESS),
        Fact("rooms", 5, Origin.TEXT, quote="cinq pièces"),
        Fact("lift", True, Origin.TEXT, quote="avec ascenseur"),
        Fact("lift", False, Origin.PUBLIC),
    )
    lines = {line.name: line for line in wording.facts(a_listing(*texts, rooms=4))}
    assert (lines["rooms"].text, lines["rooms"].quote) == ("4", None)
    assert (lines["lift"].text, lines["lift"].quote) == ("oui", "avec ascenseur")
    assert len(wording.facts(a_listing(*texts, rooms=4))) == len(lines)


@pytest.mark.parametrize(
    ("site", "kind", "title"),
    [
        (" Maison de ville avec jardin ", "house", "Maison de ville avec jardin"),
        ("  ", "house", "Maison"),
        ("", "land", "Terrain"),
        ("", "other", "Bien"),
        ("", None, "Bien"),
    ],
)
def test_a_title_is_never_empty(site, kind, title):
    assert wording.title(a_listing(kind=kind, options={"title": site})) == title


@pytest.mark.parametrize(
    ("site", "title"),
    [
        ("Maison à vendre 5 pièces 120 m² Nantes (44000)", "Maison"),
        ("Maison Nantes (44000) 120 m² T5", "Maison"),
        ("À vendre Maison 5 pièces 120 m² - Nantes 44000", "Maison"),
        ("MAISON 5 PIECES 120m2 NANTES", "Maison"),
        ("Maison de ville à Nantes (44000)", "Maison de ville"),
        ("maison d'architecte 4 chambres - Nantes", "Maison d'architecte 4 chambres"),
        ("Maison 5 pièces 120 m² terrain 1 250 m²", "Maison 5 pièces 120 m² terrain 1 250 m²"),
        ("Maison 5 pièces 120 m² 1 250 m²", "Maison"),
        ("À vendre : maison à Nantes", "Maison"),
        ("A VENDRE - MAISON 5 PIECES", "Maison"),
        ("- Villa 120 m²", "Villa"),
        ("Maison, 5 pièces, 120 m², Nantes", "Maison"),
        ("Maison, à vendre", "Maison"),
        ("Maison de ville, Nantes (44000)", "Maison de ville"),
        ("Maison de ville : Nantes", "Maison de ville"),
        # What the page does not write below stays, and so does a sentence.
        ("Maison 6 pièces 120 m² Nantes", "Maison 6 pièces 120 m² Nantes"),
        ("Maison 5 pièces 120 m² Rezé", "Maison 5 pièces 120 m² Rezé"),
        ("Maison proche de Nantes", "Maison proche de Nantes"),
        ("Maison 5 pièces, secteur recherché", "Maison 5 pièces, secteur recherché"),
        ("Belle affaire Nantes", "Belle affaire Nantes"),
        ("Nantes", "Nantes"),
        ("À vendre", "À vendre"),
        ("À vendre - Nantes", "À vendre - Nantes"),
        ("- Maison semi plain-pied - secteur prisé -", "Maison semi plain-pied - secteur prisé"),
        ("- , -", "Maison"),
    ],
)
def test_a_title_does_not_repeat_what_the_page_writes_below(site, title):
    known = {"city": "Nantes", "postcode": "44000", "living_area": 120, "land_area": 1250}
    home = a_listing(kind="house", rooms=5, bedrooms=4, options={"title": site}, **known)
    assert wording.title(home) == title


@pytest.mark.parametrize("again", ["120 m² ", "120m2 ", "a ", "à vendre ", "bord a ", "- "])
@pytest.mark.parametrize("start", ["Maison ", "Près du port "])
def test_a_title_made_to_be_slow_is_read_at_once(start, again):
    """Anybody writes a title. Tried in every way, this one would hold the page for ever."""
    site = f"{start}{again * 5_000}vue sur mer"
    home = a_listing(kind="house", city="Bord a", living_area=120, options={"title": site})
    started = process_time()
    assert wording.title(home) == site
    assert wording.title(replace(home, title=f"{start}{again * 5_000}"))
    assert process_time() - started < 5


@pytest.mark.parametrize(
    ("town", "of"),
    [
        ("Nantes", "de Nantes"),
        ("Angers", "d'Angers"),
        ("Évreux", "d'Évreux"),
        ("Le Mans", "du Mans"),
        ("Les Sables-d'Olonne", "des Sables-d'Olonne"),
        ("La Rochelle", "de La Rochelle"),
        ("L'Haÿ-les-Roses", "de L'Haÿ-les-Roses"),
        ("Lens", "de Lens"),
    ],
)
def test_the_article_of_a_town_is_contracted(town, of):
    assert wording.of(town) == of
