"""French words for the facts of a listing, its title and its town."""

from dataclasses import replace
from time import process_time

import pytest

from scout.core.listing import FACT_NAMES, Channel, Fact, Listing, Origin
from scout.core.pairs import Judge
from scout.dashboard.api import wording
from scout.dashboard.schemas import FactLine
from scout.store.homes import Joined
from tests.fakes import START, a_listing
from tests.patience import in_time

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
    "parking": (True, "oui"),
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


def alone(*texts, **fields) -> list[FactLine]:
    """What the page says of a home that a single listing sells."""
    return wording.facts([a_listing(*texts, **fields)], {1: "Orpi"}, lambda quote: True)


def read(**fields) -> dict[str, str]:
    """The text of each fact of a listing that says only this."""
    nothing = {"kind": None, "city": None, "postcode": None, "insee": None}
    return {line.name: line.text for line in alone(**nothing | fields)}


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
        (Origin.ADDRESS, "liste du site"),
        (Origin.PUBLIC, "données publiques"),
    ],
)
def test_each_fact_says_where_it_comes_from(origin, text):
    fact = Fact("land_area", 320, origin, quote="un terrain de 320 m²")
    line = next(line for line in alone(fact) if line.name == "land_area")
    assert (line.label, line.origin, line.quote) == ("Surface du terrain", text, fact.quote)
    assert line.others == []


@pytest.mark.parametrize(
    ("judge", "reasons", "sentence"),
    [
        (Judge.RULES, ("même terrain de 812 m²", "même DPE (D)"),
         "Même terrain de 812 m², même DPE (D)."),
        (Judge.CLAUDE, ("même véranda",), "D'après Claude : même véranda."),
        (Judge.CLAUDE, (), "D'après Claude, c'est le même bien."),
        (Judge.USER, (), "Vous l'avez remise avec ce bien."),
        (Judge.RULES, (), None),
    ],
)  # fmt: skip
def test_why_a_listing_is_with_another_one(judge, reasons, sentence):
    assert wording.together(Joined(judge, reasons)) == sentence
    assert wording.together(None) is None


def test_of_two_origins_only_the_most_trusted_shows():
    texts = (
        Fact("rooms", 6, Origin.ADDRESS),
        Fact("rooms", 5, Origin.TEXT, quote="cinq pièces"),
        Fact("lift", True, Origin.TEXT, quote="avec ascenseur"),
        Fact("lift", False, Origin.PUBLIC),
    )
    lines = {line.name: line for line in alone(*texts, rooms=4)}
    assert (lines["rooms"].text, lines["rooms"].quote) == ("4", None)
    assert (lines["lift"].text, lines["lift"].quote) == ("oui", "avec ascenseur")
    assert len(alone(*texts, rooms=4)) == len(lines)


# --- Several listings of one home -----------------------------------------------


def together(*listings: Listing) -> dict[str, FactLine]:
    """The lines of a home that these agencies sell: Orpi first, that speaks for it."""
    names = {1: "Orpi", 2: "IAD n°\u00a01", 3: "IAD n°\u00a02"}
    listings = [replace(one, id=rank) for rank, one in enumerate(listings, start=1)]
    lines = wording.facts(listings, names, lambda quote: True)
    assert len({line.name for line in lines}) == len(lines), "one line for each fact"
    return {line.name: line for line in lines}


def test_what_all_the_listings_say_is_written_once():
    said = {"living_area": 95, "rooms": 5, "heating": {"gas", "wood"}}
    lines = together(*[a_listing(**said) for _ in range(3)])
    assert lines["living_area"].text == f"95{NBSP}m²"
    assert {line.origin for line in lines.values()} == {"champ de l'annonce"}
    assert [line.others for line in lines.values()] == [[]] * len(lines)


def test_where_one_says_something_else_both_are_there():
    lines = together(
        a_listing(living_area=95, rooms=5),
        a_listing(living_area=92.5, rooms=5),
        a_listing(living_area=97, rooms=6),
    )
    assert lines["living_area"].text == f"95{NBSP}m²", "the first one speaks for the home"
    assert lines["living_area"].others == [
        f"IAD n°\u00a01 : 92,5{NBSP}m²",
        f"IAD n°\u00a02 : 97{NBSP}m²",
    ]
    assert lines["rooms"].others == ["IAD n°\u00a02 : 6"]


@pytest.mark.parametrize(
    ("origin", "withdrawn_at", "text"),
    [
        (Origin.FIELD, None, "annonce sur IAD n°\u00a01"),
        (Origin.TEXT, None, "lu dans le texte, annonce sur IAD n°\u00a01"),
        (Origin.FIELD, START, "annonce sur IAD n°\u00a01, plus en ligne"),
        (Origin.TEXT, START, "lu dans le texte, annonce sur IAD n°\u00a01, plus en ligne"),
    ],
)
def test_what_only_another_listing_says_is_said_to_be_its_own(origin, withdrawn_at, text):
    quote = "un terrain de 480 m²" if origin is Origin.TEXT else None
    other = a_listing(
        Fact("land_area", 480, origin, quote=quote), options={"withdrawn_at": withdrawn_at}
    )
    line = together(a_listing(), other)["land_area"]
    assert (line.text, line.origin, line.quote) == (f"480{NBSP}m²", text, quote)


def test_what_an_alert_says_is_not_said_to_come_from_the_list_of_its_site():
    fact = Fact("land_area", 480, Origin.ADDRESS)
    seen = {"source": "leboncoin", "channel": Channel.MAIL}
    (line,) = [line for line in alone(fact, options=seen) if line.name == "land_area"]
    assert line.origin == "alerte du site"
    beside = together(a_listing(), a_listing(fact, options=seen))["land_area"].origin
    assert beside == "alerte du site, annonce sur IAD n°\u00a01"


def test_a_listing_no_longer_online_contradicts_no_one():
    """Its agency may have corrected it since, somewhere that Scout does not look."""
    gone = a_listing(living_area=80, options={"withdrawn_at": START})
    assert together(a_listing(living_area=95), gone)["living_area"].others == []


def test_what_belongs_to_a_listing_is_not_a_difference():
    """Each has its price, its photos and its seller: the page shows the prices elsewhere."""
    own = {"price": 300_000, "photo_count": 4, "seller": "professional"}
    lines = together(
        a_listing(**own), a_listing(**{"price": 310_000, "photo_count": 9, "seller": "private"})
    )
    assert [lines[name].others for name in own] == [[]] * 3
    assert lines["price"].text == f"300{NBSP}000{NBSP}€"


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
    in_time(process_time() - started, 5)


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
