"""What the cards of an alert say, found without Claude. Every listing here is invented."""

import json
import re
import time
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path

import pytest

from scout.core.errors import NoHomeError
from scout.core.geo import load_towns
from scout.core.listing import Kind, Origin, SaleForm, Transaction, merge
from scout.core.mailbox import Card
from scout.core.portals import BY_KEY
from scout.search.mail.base import Envelope, Message, draft_of
from scout.search.mail.cards import cards_of
from scout.search.mail.rules import description_of, read_card, said, together
from tests.patience import in_time

TOWNS = load_towns()
ALERTS = Path(__file__).parents[2] / "fixtures" / "alertes"
EXPECTED = json.loads((ALERTS / "expected.json").read_text(encoding="utf-8"))
HOUSE = "Maison 5 pièces 112 m²\nNantes 44300\n279 500 €"
FLAT = "Appartement 3 pièces 64 m²\nNantes 44300\n279 500 €"
ESSENTIAL = {"kind", "city", "postcode", "price", "living_area", "rooms", "transaction"}


def lines(text: str) -> list[str]:
    """One on each line, or between two bars. « Pièces | 5 » is a single one: two cells."""
    return re.split(r"\n|(?<! )[|](?! )", text.strip())


def plain(value):
    """« [balcony] » for a set of an enumeration, « house » for one of its members."""
    if isinstance(value, set | frozenset | tuple | list):
        return sorted(plain(one) for one in value)
    return value.value if isinstance(value, Enum) else value


def told(line: str) -> dict:
    """What a line says, but for its lone value under each name."""
    return {
        name: plain(next(iter(values)) if len(values) == 1 else values)
        for name, values in said(line, TOWNS).items()
    }


def facts(text: str, url: str | None = None) -> dict | None:
    read = read_card(Card(text=text, url=url), TOWNS)
    return read and {fact.name: plain(fact.value) for fact in read.facts}


def besides(line: str, home: str = FLAT) -> dict | None:
    """What this line adds to an ordinary card."""
    found = facts(f"{home}\n{line}")
    return found and {name: value for name, value in found.items() if name not in ESSENTIAL}


# ---- A whole card ----


def test_an_ordinary_card_is_read_without_claude():
    read = read_card(Card(text=f"{HOUSE}\nTerrain 450 m²\n3 chambres\nBalcon"), TOWNS)
    assert read.title == "Maison 5 pièces 112 m²"
    assert {fact.name: plain(fact.value) for fact in read.facts} == {
        "transaction": "sale",
        "kind": "house",
        "city": "Nantes",
        "postcode": "44300",
        "price": 279_500,
        "living_area": 112,
        "land_area": 450,
        "rooms": 5,
        "bedrooms": 3,
        "outdoor_spaces": ["balcony"],
    }
    assert {fact.origin for fact in read.facts} == {Origin.ADDRESS}


@pytest.mark.parametrize(
    "text",
    [
        "Maison 5 pièces 112 m² Nantes 44300 279 500 €",
        "279 500 €\nNantes (44300)\nMaison - 5 pièces - 112 m²",
        "Maison\n5\npièces\n112\nm²\nNantes 44300\nPrix\n279 500 €",
        "Type | Maison\nPièces | 5\nSurface | 112 m²\nVille | Nantes 44300\nPrix | 279 500 €",
        "Belle maison familiale\nMaison • 5 p. • 112 m² hab.\n44300 Nantes\n279.500 € FAI",
        "MAISON T5 112 M2\nNANTES - 44300\n279 500 euros",
    ],
)
def test_the_shape_of_a_card_changes_nothing(text):
    found = facts(text)
    assert {name: found.get(name) for name in ESSENTIAL} == {
        "transaction": "sale",
        "kind": "house",
        "city": "Nantes",
        "postcode": "44300",
        "price": 279_500,
        "living_area": 112,
        "rooms": 5,
    }


@pytest.mark.parametrize(
    "text",
    [
        "5 pièces 112 m²\nNantes 44300\n279 500 €",  # of what kind?
        "112 m²\nNantes 44300\n279 500 €",
        "Propriété\nTerrain 12 000 m²\nNantes 44300\n279 500 €",
        "Maison 5 pièces 112 m²\n279 500 €",  # where?
        "Maison 5 pièces 112 m²\nNantes 44300",  # at what price?
        "Maison 5 pièces 112 m²\nNantes 44300\nPrix : nous consulter",
        "Maison 5 pièces 112 m²\nNantes 44300\nPrix : nous consulter\n1 245 €/mois",
        "Maison 5 pièces 112 m²\nNantes 44300\nÀ partir de 180 000 €",
        "Maison 5 pièces 112 m²\nNantes 44300\nProgramme neuf\nPrix : nous consulter",
        "Terrain de loisirs 1 200 m²\nNantes 44300\n4 500 €",  # dear for a rent, cheap for a home
        "Maison 5 pièces\nNantes 44300\n279 500 €",  # how large?
        "Terrain à bâtir\nNantes 44300\n279 500 €",
        "Voir l'annonce",
        "",
    ],
)
def test_claude_reads_what_leaves_out_the_essential(text):
    assert facts(text) is None


@pytest.mark.parametrize(
    "line",
    lines("""
259 500 €
Vertou 44120
Nantes 44100
98 m²
6 pièces
Appartement
"""),
)
def test_two_values_for_one_thing_are_for_claude(line):
    assert facts(f"{HOUSE}\n{line}") is None


@pytest.mark.parametrize(
    ("amount", "is_read"),
    [("279 500 €", True), ("29 999 €", True), ("30 000 €", False), ("189 000 €", False)],
)
def test_a_sentence_with_another_price_is_perhaps_the_next_listing(amount, is_read):
    """A small one is for some works, or for a garage."""
    about = f"Au calme d'une impasse. Tout près du parc et des commerces, pour {amount}."
    assert "in words" in told(about)
    assert (besides(about) == {}) == is_read


def test_a_card_that_may_hold_several_homes_is_for_claude():
    assert read_card(Card(text=HOUSE, alone=False), TOWNS) is None


def test_two_towns_of_one_name_are_two_values():
    assert facts("Maison 112 m²\nSaint-Denis (93)\n279 500 €")["city"] == "Saint-Denis"
    assert facts("Maison 112 m²\nSaint-Denis (93)\nSaint-Denis (974)\n279 500 €") is None


def test_two_areas_of_two_kinds_are_not_two_values():
    assert facts("Maison 112 m² / 450 m²\nNantes 44300\n279 500 €") is None
    assert facts("Maison 112 m², terrain 450 m²\nNantes\n279 500 €")["land_area"] == 450


def test_the_same_area_twice_is_one_and_the_most_exact_is_kept():
    text = "Appartement 87 m²\nSurface habitable : 87,5 m²\nNantes 44300\n279 500 €"
    assert facts(text)["living_area"] == 87.5
    assert facts(text.replace("87,5", "88")) is None


@pytest.mark.parametrize(
    "text",
    [
        "Maison 5 pièces 11 m²\nNantes 44300\n279 500 €",  # 112, cut
        "Maison 5 pièces 2112 m²\nNantes 44300\n279 500 €",  # « R+2 » and 112
        "Maison 2 pièces 40 m²\nNantes 44300\n2 279 500 €",
        "Maison 5 pièces 112 m²\nNantes 44300\n9 500 €",
    ],
)
def test_figures_that_can_not_go_together_are_for_claude(text):
    assert facts(text) is None


def test_a_large_home_is_likely():
    assert facts("Immeuble 1 800 m²\nNantes 44300\n2 279 500 €")["living_area"] == 1_800
    for size, found in (("640", 640), ("1 500", 1_500), ("1 501", None)):
        read = facts(f"Maison 14 pièces {size} m²\nNantes 44300\n2 279 500 €")
        assert (read and read["living_area"]) == found


def test_a_small_home_is_likely():
    for size, found in ((35, 35), (34, None)):
        read = facts(f"Maison 5 pièces {size} m²\nNantes 44300\n279 500 €")
        assert (read and read["living_area"]) == found


@pytest.mark.parametrize(
    "line",
    lines("""
Vendu
Déjà vendue
Appartement | Vendu
Sous compromis
Sous offre
(vendu)
N'est plus disponible
Annonce plus en ligne
Bien plus en vente
Bien vendu
Annonce vendue
Logement vendu
Réservé
Exclusivité - réservée
Indisponible
Non disponible
Sous promesse de vente
Compromis signé
Compromis en cours
Annonce expirée
Annonce a expiré
Offre retirée
Annonce supprimée
Bien désactivé
Retiré de la vente
Retirée du marché
Loué
Locataire
Occupé
Maison occupée
Location-vente
Location accession
À louer ou à vendre
Vente en indivision
Programme en BRS
Projet de construction
Projets à construire
Échange appartement
Exclusivité | Échange appartement
Recherche appartement
"""),
)
def test_a_word_that_settles_nothing_is_for_claude(line):
    assert facts(f"{FLAT}\n{line}") is None


@pytest.mark.parametrize(
    "line",
    lines("""
Cette annonce n'est plus à vendre
Cette annonce n'existe plus
L'annonce a expiré
L'offre n'est plus valable
Une annonce de vos favoris a été supprimée
Votre annonce est expirée
Un logement a été désactivé
Le logement va être retiré
La maison est vendue
Cet appartement est vendu
Ce terrain a été vendu
Ce bien vient d'être vendu
Ce bien est vendu, mais il y en a d'autres
Votre favori est vendu
Oups ! Cette annonce est désactivée
Nantes : ce bien a été vendu
Nouveau | Ce bien a été vendu
"""),
)
def test_a_listing_that_is_gone_is_for_claude(line):
    assert facts(f"{FLAT if 'appartement' in line else HOUSE}\n{line}") is None


@pytest.mark.parametrize(
    "line",
    lines("""
Maison à construire
Maison de construction récente
Villas à construire
Recherche maison
Recherche une maison
Échange maison
Échanger une villa
"""),
)
def test_a_house_that_is_not_simply_for_sale_is_for_claude(line):
    assert told(line).get("kind", "house") == "house"
    assert facts(f"{HOUSE}\n{line}") is None


@pytest.mark.parametrize(
    "line",
    lines("""
Non occupé
On s'occupe de tout
Annonce suivie
Offre du jour
Réservé aux investisseurs
Ce bien est rare
Ce bien doit être vendu vite
"""),
)
def test_words_close_to_those_that_settle_nothing(line):
    assert besides(line) == {}


def test_a_home_that_is_sold_with_its_tenant_is_for_sale():
    assert besides("Ce bien est vendu loué") == {"sale_forms": ["tenanted"]}


def test_a_seller_is_not_a_sold_home():
    assert besides("Vendu par un particulier") == {"seller": "private"}


def test_too_long_a_card_is_for_claude():
    assert facts(HOUSE + "\nCalme" * 300)
    assert facts(HOUSE + "\nCalme" * 700) is None


# ---- Its title ----


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("Nouveau\nNantes 44300\nMaison 5 pièces 112 m²\n279 500 €", "Maison 5 pièces 112 m²"),
        ("Maison | 5 pièces | 112 m² | Nantes 44300 | 279 500 €", "Maison 5 pièces 112 m²"),
        ("279 500 €\n112 m²\nVilla avec piscine -\nNantes 44300", "Villa avec piscine"),
        ("Nantes 44300\n· Garage fermé •\n18 000 €", "Garage fermé"),
        ("🏠 Maison\n112 m²\nNantes 44300\n279 500 €", "Maison"),
        ("(Neuve) Maison\n112 m²\nNantes 44300\n279 500 €", "(Neuve) Maison"),
        (
            "Au calme, à deux pas du parc, cette maison de famille vous attend. Elle séduit.\n"
            f"{HOUSE}",
            "Maison 5 pièces 112 m²",
        ),
    ],
)
def test_the_title_is_the_line_that_names_the_home(text, title):
    assert read_card(Card(text=text), TOWNS).title == title


def test_a_title_has_a_limit():
    text = f"Maison {'calme ' * 90}\n112 m²\nNantes 44300\n279 500 €"
    assert 190 < len(read_card(Card(text=text), TOWNS).title) <= 200


# ---- What it is ----


@pytest.mark.parametrize(
    ("kind", "words"),
    [
        (
            "house",
            "Maison|Maisonnette|Villa|Pavillon|Longère|Chalet|Fermette|Manoir|Bastide"
            "|Corps de ferme|Maison / Villa|Vente maison",
        ),
        (
            "house",
            "Maison avec garage|Maison et terrain|Maison de campagne|Propriété|Belle demeure|Ferme"
            "|Château|Mas|Moulin|Domaine",
        ),
        (
            "apartment",
            "Appartement|Appart|Appt|Studio|Studette|Duplex|Triplex|Souplex|Loft|Penthouse"
            "|Appartement avec box",
        ),
        ("building", "Immeuble"),
    ],
)
def test_what_the_home_is(kind, words):
    for word in lines(words):
        found = facts(f"{word}\n5 pièces 112 m² habitables\nNantes 44300\n279 500 €")
        assert found, word
        assert found["kind"] == kind, word


@pytest.mark.parametrize("words", ["Terrain à bâtir", "Parcelle constructible", "Terrain + garage"])
def test_a_plot_has_the_area_of_its_land(words):
    found = facts(f"{words}\n640 m²\nNantes 44300\n96 000 €")
    assert (found["kind"], found["land_area"]) == ("land", 640)
    assert "living_area" not in found


@pytest.mark.parametrize("line", ["4 pièces", "3 chambres", "90 m² habitables"])
def test_a_plot_with_a_home_on_it_is_for_claude(line):
    assert facts(f"Terrain 640 m²\n{line}\nNantes 44300\n96 000 €") is None
    page = "https://www.pap.fr/annonces/terrain-nantes-44300-r123456789"
    assert facts("640 m²\nNantes 44300\n96 000 €", page)["kind"] == "land"
    assert facts(f"640 m²\nNantes 44300\n96 000 €\n{line}", page) is None


@pytest.mark.parametrize("words", ["Terrain avec maison", "Terrain, maison", "Terrain + maison"])
def test_a_plot_or_the_home_to_build_on_it_is_for_claude(words):
    assert told(words)["kind"] == ["house", "land"]
    assert facts(f"{words}\n112 m²\nNantes 44300\n279 500 €") is None


@pytest.mark.parametrize(
    "text",
    lines("""
Garage 15 m² | Nantes 44300 | 18 000 €
Garage fermé | Nantes 44300 | 18 000 €
Place de parking | Nantes 44300 | 18 000 €
Stationnement | Nantes 44300 | 18 000 €
Box | Nantes 44300 | 18 000 €
Cave 6 m² | Nantes 44300 | 9 000 €
Hangar 90 m² | Nantes 44300 | 80 000 €
Entrepôt 90 m² | Nantes 44300 | 80 000 €
Local commercial 90 m² | Nantes 44300 | 180 000 €
Locaux d'activité 90 m² | Nantes 44300 | 180 000 €
Bureau 90 m² | Nantes 44300 | 180 000 €
Bureaux 90 m² | Nantes 44300 | 180 000 €
Boutique 90 m² | Nantes 44300 | 180 000 €
Commerce 90 m² | Nantes 44300 | 180 000 €
Fonds de commerce | Nantes 44300 | 80 000 €
Programme neuf | Nantes 44300 | À partir de 180 000 €
Programme Les Jardins | Appartements du T2 au T4 | Nantes 44300 | Dès 180 000 €
Appartements neufs | Nantes 44300 | Dès 180 000 €
Logements neufs du T2 au T4 | Nantes 44300 | Dès 180 000 €
Maisons neuves | Nantes 44300 | Dès 180 000 €
Villas neuves | Nantes 44300 | Dès 180 000 €
"""),
)
def test_a_garage_or_an_office_is_set_aside_without_claude(text):
    card = Card(text=text.replace(" | ", "\n"), url="https://www.pap.fr/annonces/x-r123456789")
    read = read_card(card, TOWNS)
    assert merge(read.facts).kind is Kind.OTHER
    with pytest.raises(NoHomeError):
        draft_of(BY_KEY["pap"], card, read)


@pytest.mark.parametrize(
    "text",
    [
        "64 m²\nCave, parking\nNantes 44300\n189 000 €",
        "Balcon, parking\n64 m²\nNantes 44300\n189 000 €",
        "Parking\n64 m² habitables\nNantes 44300\n189 000 €",
        "Parking\n2 chambres\nNantes 44300\n189 000 €",
        "T3\nParking\nNantes 44300\n189 000 €",
        "22 m²\nCave\nNantes 44300\n95 000 €",
        "Garage, terrain 640 m²\nNantes 44300\n96 000 €\nTerrain",
        "Appartement 3 pièces 64 m²\nParking\nNantes 44300\n189 000 €",
    ],
)
def test_a_home_with_a_garage_is_not_a_garage(text):
    assert (facts(text) or {}).get("kind") != "other"


@pytest.mark.parametrize("words", lines("Parking|Box|Stationnement|Cave|Garage"))
def test_a_garage_as_large_as_a_home_is_perhaps_what_a_home_has(words):
    """Set aside, a flat would be lost without a word."""

    def kind_of(what: str, area: int) -> str | None:
        found = facts(f"{what}\n{area} m²\nNantes 44300\n189 000 €")
        return found and found["kind"]

    assert (kind_of(words, 29), kind_of(words, 30)) == ("other", None)
    assert kind_of(f"Local, {words}", 64) == kind_of("Bureaux", 64) == "other"


def test_a_home_of_a_new_building_is_not_the_whole_building():
    text = f"{FLAT}\nProgramme neuf : appartements à partir de 180 000 €"
    assert facts(text)["kind"] == "apartment"


def test_a_shop_with_a_flat_is_for_claude():
    assert facts("Local commercial et appartement\n140 m²\nNantes 44300\n279 500 €") is None


@pytest.mark.parametrize(
    "line",
    lines("""
Dans un immeuble récent
Avec garage
Vivre en appartement
Sur un terrain
Proche château
Près d'un immeuble récent
Sans parking
Votre maison
Notre maison
Vos locaux
Nos bureaux
Maison de retraite
Maison de santé
Maison de repos
Maison de quartier
Balcon et parking
Balcon, parking
Vue dégagée, terrain arboré
Rue du Moulin
Prix ferme
Rez-de-villa
Bas de villa
Haut de maison
Étage de villa
Au 1er étage d'une maison
Niveau de maison
Partie de villa
Moitié de maison
Construire une maison
Faire construire maison
Bâtir une villa
Édifier un pavillon
Construction de maison
Construction d'une maison
Projet de villa
"""),
)
def test_a_word_beside_another_does_not_name_the_home(line):
    assert not told(line).keys() & {"kind", "plot", "other", "perhaps"}


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        ("Maison, garage", "house"),
        ("Maison, terrain arboré", "house"),
        ("Garage, maison", ["house", "other"]),
        ("Commerce transformé en maison", ["house", "other"]),
        ("Local réhabilité en loft", ["apartment", "other"]),
        ("Garage aménagé en studio", ["apartment", "other"]),
        ("Bureaux convertis en appartement", ["apartment", "other"]),
        ("Hangar reconverti en loft", ["apartment", "other"]),
        ("Appartement au calme avec vue sur la cour d'un petit immeuble", "apartment"),
    ],
)
def test_the_first_words_of_a_line_name_the_home(line, kind):
    assert told(line) == {"kind": kind}


def test_what_comes_after_the_area_of_a_home_is_what_it_has():
    assert told("64 m² - cave - parking") == {"area": 64}
    assert told("640 m² - terrain à bâtir") == {"area": 640, "plot": True}
    assert told("Garage 15 m² - cave") == {"other": "garage"}


def test_the_address_of_a_listing_may_say_what_it_is():
    text = "5 pièces 112 m²\nNantes 44300\n279 500 €"
    house = "https://www.pap.fr/annonces/maison-nantes-44300-r123456789"
    assert facts(text, house)["kind"] == "house"
    assert facts(text.replace("112 m²", ""), house) is None
    assert facts(text, "https://www.pap.fr/annonces/parking-nantes-44300-r123456789") is None
    assert facts(text, house.replace("maison", "maison-appartement"))["kind"] == "house"


def test_a_description_says_what_the_home_is_when_nothing_else_does():
    about = "Au calme d'une impasse, cette maison de 1998 offre une belle pièce de vie de 42 m²."
    found = facts(f"5 pièces 112 m²\nNantes 44300\n279 500 €\n{about}")
    assert (found["kind"], found["living_area"]) == ("house", 112)
    assert facts(f"Appartement 5 pièces 112 m²\nNantes\n279 500 €\n{about}")["kind"] == "apartment"


@pytest.mark.parametrize(
    "text",
    [
        "Maison 5 pièces 112 m²\nNantes 44300\n1 250 €/mois",
        "Appartement 3 pièces 64 m²\nNantes 44300\nLoyer : 850 €",
        "Appartement 3 pièces 64 m²\nNantes 44300\n850 €",
        "Appartement 3 pièces 64 m²\nNantes 44300\n3 500 €",
        "À louer : maison 5 pièces 112 m²\nNantes 44300",
        "Loue maison 5 pièces 112 m²\nNantes 44300",
        "Location appartement 3 pièces\nNantes",
        "Colocation appartement 3 pièces\nNantes",
    ],
)
def test_a_rental_is_set_aside_without_claude(text):
    card = Card(text=text)
    read = read_card(card, TOWNS)
    assert merge(read.facts).transaction is Transaction.RENT
    with pytest.raises(NoHomeError):
        draft_of(BY_KEY["pap"], card, read)


@pytest.mark.parametrize(
    "line",
    lines("""
279 500 € honoraires
Estimation : 279 500 €
Prix initial : 299 000 €
279 500 € max
Dépôt de garantie : 5 000 €
"""),
)
def test_a_rent_beside_what_may_be_a_price_is_for_claude(line):
    rental = "Appartement 3 pièces 64 m²\nNantes 44300\n850 €/mois"
    assert facts(f"{rental}\n{line}") is None
    assert facts(f"{rental}\nDépôt de garantie : 4 999 €")["transaction"] == "rent"


def test_the_address_of_a_listing_may_say_that_it_is_to_let():
    text = "Appartement 3 pièces 64 m²\nNantes 44300"
    rental = "https://www.seloger.com/annonces/locations/appartement/nantes-44/123456789.htm"
    assert facts(text, rental) == {"transaction": "rent", "kind": "apartment"}
    assert facts(text, rental.replace("locations", "a-louer"))["transaction"] == "rent"
    assert facts(f"{text}\n279 500 €", rental)["transaction"] == "sale"


# ---- How it is sold ----


@pytest.mark.parametrize(
    ("text", "form"),
    [
        ("Viager occupé\nBouquet : 65 000 €\nRente : 690 €/mois", SaleForm.LIFE_ANNUITY),
        ("Viager occupé\n690 €/mois", SaleForm.LIFE_ANNUITY),
        ("Viager occupé\n65 000 €\nLibre : 279 500 €", SaleForm.LIFE_ANNUITY),
        ("Vente aux enchères\nMise à prix : 85 000 €", SaleForm.AUCTION),
        ("Vente aux enchères\n1re offre : 85 000 €", SaleForm.AUCTION),
    ],
)
def test_a_sale_without_a_price_of_its_own(text, form):
    read = read_card(Card(text=f"Maison 5 pièces 112 m²\nNantes 44300\n{text}"), TOWNS)
    said_of_it = {fact.name: fact.value for fact in read.facts}
    assert (said_of_it["sale_forms"], said_of_it.get("price")) == ({form}, None)
    assert merge(read.facts).transaction is Transaction.SALE


@pytest.mark.parametrize(
    ("line", "form"),
    [
        ("Nue-propriété", "bare_ownership"),
        ("Vendu loué", "tenanted"),
        ("Bail en cours", "tenanted"),
        ("Résidence senior", "managed_residence"),
    ],
)
def test_an_unusual_sale_is_said(line, form):
    assert besides(line) == {"sale_forms": [form]}


def test_the_name_of_an_agency_is_no_way_to_sell():
    assert besides("Agence du Viager, Nantes") == {"seller": "professional"}


def test_an_unusual_sale_is_said_in_a_description_too():
    about = "Maison de ville au calme, vendue en viager occupé par une dame de 82 ans. Rente à vie."
    assert facts(f"{HOUSE}\n{about}")["sale_forms"] == ["life_annuity"]


# ---- Prices ----


@pytest.mark.parametrize(
    "line",
    [
        *lines("""
279 500 €
279.500 €
279 500 euros
279 500 EUR
279500€
279 500,00 €
279 500 €*
279 500 € FAI
279 500 € honoraires inclus
Prix : 279 500 €
Prix de vente : 279 500 €
Prix FAI : 279 500 €
Nouveau prix 279 500 €
Prix en baisse : 279 500 €
Nouveau prix : 279.500 € (-5 %)
279 500 € dont 4 % d'honoraires TTC à la charge de l'acquéreur
279 500 € honoraires à la charge du vendeur
279 500 € frais d'agence compris
Honoraires inclus : 279 500 €
Frais d'agence compris : 279 500 €
Façade 12 m 279 500 €
279 500 € + frais de notaire
279 500 € hors frais de notaire
279 500 € hors droits de mutation
279 500 € sans les frais de notaire
279 500 € sans frais de notaire
279 500 € honoraires charge vendeur
Vendu meublé : 279 500 €
Jardin tout autour, 279 500 €
"""),
        "279\u00a0500\u00a0€",
        "279\u202f500\u202f€",
        "279\u2009500 €",
    ],
)
def test_a_price_is_read_however_it_is_written(line):
    assert told(line) == {"price": 279_500}


@pytest.mark.parametrize(
    "words",
    lines(
        "avec travaux|, travaux à prévoir,|avec travaux -|, gros travaux :|sans frais d'agence"
        "|, faibles charges,|idéale investisseur|vendue louée|, vendue meublée,|vendue avec garage"
        "|vendue en l'état|vendue équipée|vendue libre|vendue sans meubles|et garage|+ parking"
    ),
)
def test_a_price_after_the_name_of_the_home_is_its_own(words):
    assert told(f"Maison {words} 279 500 €") == {"kind": "house", "price": 279_500}


@pytest.mark.parametrize(
    "line",
    lines("""
279 500 € (2 496 €/m²)
279 500 € soit 2 496 € / m²
279 500 € - prix au m² : 2 496 €
279 500 € - 2 496 €/m²
Ancien prix : 299 000 € - 279 500 €
Anciennement 299 000 € - 279 500 €
Prix initial : 299 000 € - 279 500 €
Prix précédent : 299 000 € - 279 500 €
Le prix était de 299 000 € - 279 500 €
Avant : 299 000 € Maintenant : 279 500 €
Passé de 299 000 € à 279 500 €
299 000 € → 279 500 €
299 000 € ➔ 279 500 €
299 000 € ➜ 279 500 €
299 000 € -> 279 500 €
299 000 € => 279 500 €
279 500 € au lieu de 299 000 €
279 500 € (avant 299 000 €)
279 500 € (- 19 500 €)
279 500 € (-19 500 €)
279 500 € -19 500 €
279 500 € ↓ 19 500 €
279 500 € 🔻 19 500 €
279 500 € 📉 19 500 €
Baisse de 19 500 € : 279 500 €
Baisse de prix de 19 500 € : 279 500 €
Baisse d'environ 19 500 € : 279 500 €
Remise de 19 500 € : 279 500 €
Réduction : 19 500 € - 279 500 €
Rabais de 19 500 € : 279 500 €
Économisez 19 500 € : 279 500 €
279 500 € ou 1 245 €/mois
279 500 € - honoraires : 10 750 €
279 500 € - 268 750 € hors honoraires
279 500 € (268 750 € net vendeur)
279 500 € - taxe foncière : 1 100 €
279 500 € - charges : 1 200 €/an
279 500 € - travaux à prévoir : 30 000 €
279 500 € | -19 500 €
279 500 € taxe foncière : 1 200 €
1 200 € de taxe foncière - 279 500 €
1 200 € d'impôts - 279 500 €
6 200 € de charges - 279 500 €
10 750 € d'honoraires - 279 500 €
268 750 € net vendeur - 279 500 €
279 500 € + parking : 15 000 €
279 500 € + 2 garages 15 000 €
279 500 € - garage : 15 000 €
279 500 € (parking en sus : 15 000 €)
279 500 € à 44300 Nantes
279 500 € et 44300 Nantes
2 495 €/m² 279 500 €
2 495 € m² 279 500 €
2 495 € par m² 279 500 €
2 495 € du m² : 279 500 €
1 250 €/mois 279 500 €
1 250 € par mois 279 500 €
1 200 € de taxe foncière 279 500 €
6 200 € de charges 279 500 €
10 750 € d'honoraires 279 500 €
980 € d'impôts 279 500 €
"""),
)
def test_the_other_amounts_of_a_line_are_not_its_price(line):
    assert facts(f"Maison 5 pièces 112 m²\nNantes\n{line}")["price"] == 279_500


@pytest.mark.parametrize(
    "line",
    lines("""
268 750 € + honoraires 10 750 €
268 750 € + honoraires : 10 750 €
268 750 € hors honoraires (10 750 €)
268 750 € + frais d'agence = 10 750 €
"""),
)
def test_words_between_two_amounts_may_be_those_of_the_second(line):
    """10 750 € for 64 m² looks like a price."""
    assert facts(f"Appartement 64 m²\nNantes\n{line}") is None


@pytest.mark.parametrize(("amount", "name"), [("59 999", "no price"), ("60 000", "price")])
def test_a_garage_beside_a_home_costs_little(amount, name):
    assert told(f"Appartement + garage {amount} €").keys() == {"kind", name}
    assert told("Garage 15 000 €") == {"other": "garage", "price": 15_000}


@pytest.mark.parametrize(
    ("name", "same"),
    [
        (
            "a metre",
            """
2 496 €/m²
2 496 € par m²
2 496 € le m²
2 496 € du m²
2 496 € au m²
Prix/m² : 2 496 €
Prix m² : 2 496 €
Prix au m² : 2 496 €
Prix du m² : 2 496 €
Le m² : 2 496 €
Prix par m² : 2 496 €
""",
        ),
        (
            "older",
            """
-19 500 €
↓ 19 500 €
Prix initial : 299 000 €
""",
        ),
        (
            "no price",
            """
Honoraires : 10 750 €
Prix hors honoraires : 268 750 €
Commission : 10 750 €
Frais de notaire : 21 000 €
Charges : 6 000 €
Taxe foncière : 6 000 €
Dépôt de garantie : 6 000 €
Provision : 6 000 €
Travaux : 30 000 €
Travaux - 30 000 €
30 000 € de travaux
Maison, charges : 1 200 €
Maison, charges : 6 000 € par an
Maison avec dépôt de garantie : 6 000 €
Maison vendue 241 000 €
Maison : estimation 279 500 €
Apport : 30 000 €
Prêt : 250 000 €
Crédit : 250 000 €
Montant emprunté : 250 000 €
Capital : 250 000 €
Mensualité : 5 245 €
Estimation : 279 500 €
Valeur : 279 500 €
Net vendeur : 268 750 €
Vendu 279 500 €
Gagnez 10 000 €
Soit 268 750 €
Première offre : 85 000 €
Première proposition : 85 000 €
Prix de départ : 85 000 €
Offre de départ : 85 000 €
6 000 €/an
6 000 € par an
6 000 € annuels
Aide de l'État : 7 400 €
Primes jusqu'à 7 400 €
Dépensé : 148 000 €
Coût du chantier : 148 000 €
Coûte 148 000 €
Investissez 148 000 €
Prix moyen : 248 000 €
En moyenne 248 000 €
Comptez 21 000 €
Compter 21 000 €
Autour de 248 000 €
Autour des 248 000 €
Prix du marché : 285 000 €
Prix médian : 248 000 €
Médiane : 248 000 €
248 000 € sur 20 ans
248 000 € en moyenne
Que choisir avec 400 000 €
120 € de charges
268 750 € hors honoraires
268 750 € sans honoraires
268 750 € hors frais d'agence
268 750 € net vendeur
268 750 € + 4 % d'honoraires
10 750 € de frais
10 750 € de commission
30 000 € d'apport
19 500 € d'économie
19 500 € de remise
19 500 € de réduction
Dès 199 €
6 200 € de taxe foncière
6 200 € de taxes
6 200 € d'impôts
6 200 € impôt foncier
Meubles en sus : 15 000 €
Parking en option : 15 000 €
Options : 15 000 €
En supplément : 15 000 €
Parking possible : 15 000 €
Possibilité d'un garage à 15 000 €
+ parking 15 000 €
+ 2 parkings 15 000 €
+ garage : 15 000 €
+ un garage 15 000 €
+ garages 15 000 €
+ box fermé 15 000 €
+ box couvert fermé 15 000 €
+ cave 15 000 €
+ caves 15 000 €
+ une place de parking 15 000 €
+ 2 places parking 15 000 €
+ stationnement 15 000 €
+ stationnements 15 000 €
Balcon et garage 15 000 €
Balcon avec garage 15 000 €
Balcon dont garage 15 000 €
Garage : 15 000 €
Garage = 15 000 €
Garage fermé : 15 000 €
Place de parking : 15 000 €
Balcon, garage : 15 000 €
Balcon (garage : 15 000 €)
""",
        ),
        (
            "from",
            "À partir de 210 000 €|Dès 210 000 €|Depuis 210 000 €|À p. de 210 000 €"
            "|À p de 210 000 €|Premier prix 210 000 €|Premiers prix : 210 000 €",
        ),
        ("down", "Bouquet : 65 000 €|Bouquet de 65 000 €"),
        (
            "rent",
            """
850 €
3 500 €
6 500 €/mois
6 500 € par mois
6 500 € mensuel
6 500 € par semaine
Loyer : 6 500 €
279 500 - 1 245 €/mois
""",
        ),
        (
            "limit",
            """
300 000 € max
300 000 € maxi
300 000 € maximum
300 000 € au maximum
200 000 € min
200 000 € et plus
300 000 € ou moins
300 000 € au plus
200 000 € au moins
Max 300 000 €
Budget : 300 000 €
Jusqu'à 300 000 €
Moins de 300 000 €
Plus de 200 000 €
En dessous de 300 000 €
Sous 300 000 €
Plafond : 300 000 €
Inférieur à 300 000 €
Sans dépasser 300 000 €
< 300 000 €
Entre 200 000 € et 300 000 €
210 000 € à 340 000 €
210 000 euros à 340 000 euros
De 210 000 à 340 000 €
210 000 - 340 000 €
210000 à 340000 €
210 000/340 000 €
210000 / 340000 €
210 000 € et 340 000 eur
Maison avec travaux jusqu'à 189 000 €
""",
        ),
    ],
)
def test_an_amount_that_is_no_price(name, same):
    for line in lines(same):
        assert told(line).keys() - {"asked", "kind", "other"} == {name}, line
        assert "price" not in (facts(f"Maison 5 pièces 112 m²\nNantes 44300\n{line}") or {}), line


@pytest.mark.parametrize(
    "line",
    lines("""
Prix : nous consulter
Prix : me consulter
Prix de vente : nous consulter
Prix à consulter
Prix à définir
Prix sur demande
Prix à la demande
Prix : NC
Prix non précisé
Prix non communiqué
Prix non renseigné
Prix non indiqué
Nous consulter
Me consulter
Consulter
Nous consulter.
Exclusivité - nous consulter
Nous consulter pour le prix
"""),
)
def test_a_price_that_is_not_written(line):
    assert told(line).keys() == {"asked"}


def test_an_invitation_to_read_more_says_nothing_of_the_price():
    assert told("Consulter l'annonce") == told("Consulter les photos") == {}


@pytest.mark.parametrize(
    "line",
    lines("""
Maison 100 m² min
Maison 100 m² minimum
Maison 120 m² au maximum
Maison 100 m² ou plus
Maison 120 m² ou moins
Maison 120 m² au plus
Au moins 4 pièces
4 pièces et plus
3 chambres et plus
4 p et plus
4 pièces et +
4 pièces et + à Nantes
4 pièces +
100 m² + | Nantes
100 m² +, Nantes
100 m² + ; Nantes
100 m² + · Nantes
100 m² + • Nantes
100 m² +.
(100 m² +)
4+ pièces
2+ chambres
Min. 100 m²
À partir de 100 m²
À partir de 4 pièces
Minimum 3 chambres
De 200 000 € à 300 000 max
De 200 000 € à 300 000 maximum
Nantes et 20 km
Nantes + 20 km
Nantes + 20 km de rayon
Nantes et 20 km du rayon choisi
Rayon de 10 km
300 000 € maximum
"""),
)
def test_what_somebody_looks_for_is_no_listing(line):
    assert "limit" in said(line, TOWNS)


@pytest.mark.parametrize(
    "line",
    lines("""
Maison 5 pièces 112 m² + garage
4 chambres + bureau
Au calme et 10 km de la mer
Au calme et 10 km du bourg
Au calme et 10 km des plages
"""),
)
def test_what_a_home_has_besides_is_no_search(line):
    assert "limit" not in said(line, TOWNS)


# ---- Areas and rooms ----


@pytest.mark.parametrize(
    ("name", "area", "same"),
    [
        ("area", 112, "112 m²|112 m2|112m²|112 M²|112 mètres carrés|env. 112 m²|Surface : 112 m²"),
        ("area", 112.5, "112,5 m²|112.50 m²"),
        (
            "living_area",
            112,
            "Surface habitable : 112 m²|Hab. : 112 m²|Loi Carrez : 112 m²|Habitable | 112 m²"
            "|Carrez | 112 m²|112 m² habitables|112 m² hab.|112 m² Carrez|112 m² loi Carrez"
            "|112 m² de surface habitable",
        ),
        (
            "land_area",
            1_250,
            "Terrain 1 250 m²|Terrain : 1 250 m²|Parcelle de 1250 m²|1 250 m² de terrain"
            "|1 250 m² de parcelle|Terrain | 1 250 m²|Parcelle | 1 250 m²"
            "|Surface terrain | 1 250 m²"
            "|Surface de terrain | 1 250 m²|Surface du terrain | 1 250 m²"
            "|Superficie de la parcelle | 1 250 m²|Surface totale du terrain : | 1 250 m²"
            "|Terr. 1 250 m²|Terr. : 1 250 m²|1 250 m² de terr.",
        ),
        ("land_area", 12_000, "1,2 ha|Terrain de 1,2 ha|1,2 hectare de terrain|Terrain 120 ares"),
        ("land_area", 20_000, "2 hectares|Terrain 2 hectares"),
        ("garden_area", 300, "Jardin de 300 m²|Jardin 300 m²|Jardin | 300 m²|300 m² de jardin"),
    ],
)
def test_an_area_is_named_by_the_words_beside_it(name, area, same):
    for line in lines(same):
        found = {key: value for key, value in told(line).items() if key != "plot"}
        assert found == {name: area}, line


@pytest.mark.parametrize(
    ("line", "areas"),
    [
        ("Maison 112 m² sur 450 m² de terrain", (112, 450)),
        ("Maison 112 m² + 450 m² de terrain", (112, 450)),
        ("Maison 112 m² terrain 450 m²", (112, 450)),
        ("112 m² - terr. 450 m²", (112, 450)),
        ("64 m² - terr. 12 m²", (64, None)),
        ("64 m² - 12 m² terr.", (64, None)),
        ("112 m² - terr. 100 m²", (112, 100)),
        ("112 m² - terr. 99 m²", (112, None)),
        ("Terrain | 450 m² | Surface | 112 m²", (112, 450)),
        ("Appartement avec balcon 64 m²", (64, None)),
        ("Appartement 64 m² avec balcon de 6 m²", (64, None)),
        ("Maison 112 m² - séjour de 42 m²", (112, None)),
        ("Maison 112 m² - 30 m² de dépendances", (112, None)),
        ("Maison 112 m², surface utile 140 m²", (112, None)),
        ("450 m² de terrain 112 m² habitables", (112, 450)),
        ("112 m² habitables 450 m² de terrain", (112, 450)),
        ("Balcon - 64 m²", (64, None)),
        ("Balcon, 64 m²", (64, None)),
        ("Balcons : 2, 64 m²", (64, None)),
        ("Avec balcon : 6 m²", (None, None)),
        ("Avec un balcon d'environ 6 m²", (None, None)),
        ("Maison 112 m² - 700 m² clos", (112, None)),
        ("Maison 4 chambres sur 800 m² de terrain", (None, 800)),
        ("Maison 4 chambres - RDC 60 m²", (None, None)),
        ("T3 dernier étage 64 m² + cave 6 m²", (64, None)),
        ("Vertou 44120-78 m²", (78, None)),
    ],
)
def test_several_areas_on_one_line(line, areas):
    found = told(line)
    assert (found.get("area") or found.get("living_area"), found.get("land_area")) == areas


@pytest.mark.parametrize(
    "line",
    lines("""
Séjour de 42 m²
42 m² de séjour
Un balcon de 6 m²
2 terrasses 45 m²
Surface terrasse 45 m²
Grand séjour 45 m²
Belle terrasse 45 m²
Petite cour 45 m²
Double garage 45 m²
Garage : 18 m²
20 m² d'annexe
Surface utile 140 m²
Surface utile | 140 m²
Surface totale : 140 m²
Emprise au sol : 140 m²
140 m² au sol
140 m² utiles
140 m² au total
60 m² de plancher
Maison sur 800 m²
Maison sur ses 800 m²
Maison sur près de 800 m²
Maison sur plus de 800 m²
Maison sur env. 800 m²
Maison sur environ 800 m²
700 m² clos
700 m² constructibles
700 m² arborés
700 m² boisés
700 m² de terre
700 m² de prairie
700 m² de bois
700 m² de prés
Pièce à vivre de 60 m²
Pièce à vivre d'env. 60 m²
Espace de vie de 60 m²
Espace nuit d'environ 60 m²
Salle à manger 30 m²
Salle à manger de 30 m²
Grande salle de réception de 60 m²
Extension 40 m²
Extension de 40 m²
Extension récente de 40 m²
Maison avec gîte 80 m²
Maison avec gîte de 80 m²
Maison et carport 40 m²
Maison avec balcon 39 m²
Maison avec terrasse plein sud 45 m²
Maison avec une immense verrière plein sud de 45 m²
Maison et une immense verrière plein sud de 45 m²
Maison étage 60 m²
Maison étage de 60 m²
Maison 1er étage 60 m²
Maison RDC 60 m²
Maison RDC d'environ 60 m²
Maison rez-de-chaussée 60 m²
3 chambres de 12 m²
3 chambres d'environ 12 m²
3 chambres de 39 m²
"""),
)
def test_the_area_of_a_part_is_not_that_of_the_home(line):
    assert not told(line).keys() & {"area", "living_area", "land_area"}


@pytest.mark.parametrize(
    "words",
    lines("""
Avec
T3 avec
Appartement avec balcon
Maison sur 2 niveaux
Dernier étage
3e et dernier étage
2e étage
2ème étage
2nd étage
12e étage
12 étage
Maison à étage
Appartement étage
Appart étage
Appt étage
Studio étage
Studette étage
Duplex étage
Triplex étage
T3 RDC
F3 rez-de-chaussée
3 chambres
3 chambres de
"""),
)
def test_the_area_of_the_whole_home_beside_one_of_its_parts(words):
    assert told(f"{words} 40 m²")["area"] == 40


@pytest.mark.parametrize(
    "part",
    lines(
        "Séjour|Salon|Cuisine|Pièce de vie|Pièce principale|Suite|Garage|Terrasse|Balcon|Loggia"
        "|Cave|Cellier|Sous-sol|Grenier|Combles|Véranda|Dépendance|Annexe|Atelier|Hangar|Grange"
        "|Cour|Patio|Piscine|Mezzanine|Bureau|Chambre|Abri|Local"
    ),
)
def test_each_part_of_a_home_has_its_own_area(part):
    assert not told(f"{part} 20 m²").keys() & {"area", "living_area", "land_area"}


@pytest.mark.parametrize(
    "line", lines("1 ha 20|1 ha 20 a|1 ha 20 ares|1 hectare 20 ares|2 hectares 20 ares")
)
def test_half_of_an_area_is_none(line):
    assert told(line) == {}


@pytest.mark.parametrize("line", ["de 45 à 78 m²", "entre 45 et 78 m²", "45-78 m²", "45/78 m²"])
def test_homes_from_one_size_to_another_have_no_area(line):
    assert told(line)["area"] == [45, 78]


@pytest.mark.parametrize(
    ("name", "count", "same"),
    [
        ("rooms", 5, "5 pièces|5 pièce(s)|5 p|5p|5 p.|5 pcs|5 pces|T5|F5|T5 bis|Type 5"),
        ("rooms", 5, "Pièces : 5|Nombre de pièces : 5|Pièce(s) : 5|Pièces | 5|Pièces : | 5"),
        ("rooms", [4, 5], "4/5 pièces|4-5 pièces|4 à 5 pièces|4 ou 5 pièces|4 et 5 pièces"),
        ("rooms", [3, 4], "T3/T4|T3-T4|T3 à T4|T3 au T4|T3 ou T4|T3 et T4|T3/4"),
        ("bedrooms", 3, "3 chambres|3 ch|3 ch.|3 chb|3 chbres|3 chambre(s)|Chambres : 3"),
    ],
)
def test_rooms_are_counted_however_they_are_written(name, count, same):
    for line in lines(same):
        assert told(line) == {name: count}, line


@pytest.mark.parametrize(
    ("line", "rooms", "bedrooms"),
    [
        ("5 pièces dont 3 chambres", 5, 3),
        ("Maison 5p 112m² 3ch", 5, 3),
        ("Chambres : 3 | Pièces : 5", 5, 3),
        ("Pièces : 5, chambres : 3", 5, 3),
        ("Pièces : 5 Chambres : 3", 5, 3),
        ("Pièces : 5 chambres", None, 5),
        ("2 chambres | 66,40 m²", None, 2),
        ("Chambres : 12 m² et 14 m²", None, None),
        ("Tram T3", None, None),
        ("Tramway T3", None, None),
        ("Ligne T3", None, None),
        ("Lot T34", None, None),
        ("3,5 pièces", None, None),
        ("Proche T3", None, None),
        ("Station T3", None, None),
        ("Arrêt T3", None, None),
        ("Livraison T4", None, None),
        ("T4 2027", None, None),
        ("T4 1998", 4, None),
        ("T 3", 3, None),
        ("F 4 bis", 4, None),
        ("T3 2 chambres", 3, 2),
        ("T 3 chambres", None, 3),
        ("DPE F 3 ch", None, 3),
        ("DPE F 3 pièces", 3, None),
        ("DPE F 2 balcons", None, None),
        ("GES F 2 balcons", None, None),
        ("Classe F 2 balcons", None, None),
        ("Énergie : F 2 balcons", None, None),
        ("3 pièces de vie", None, None),
        ("3 pièces de jour", None, None),
        ("3 pièces de réception", None, None),
        ("3 p. de réception", None, None),
        ("3 p de parking", None, None),
        ("3 p. de stationnement", None, None),
        ("3 pièces à vivre", None, None),
        ("2 pièces d'eau", None, None),
        ("3 chambres possibles", None, None),
        ("3 chambres d'hôtes", None, None),
        ("Possibilité 3 chambres", None, None),
        ("Possibilité de 3 chambres", None, None),
        ("Jusqu'à 3 chambres", None, None),
        ("1er étage : 3 chambres", None, None),
        ("Rez-de-chaussée : 1 chambre", None, None),
        ("RDC : 1 chambre", None, None),
        ("3 chambres au RDC", None, None),
        ("3 chambres au rez-de-chaussée", None, None),
        ("3 chambres au premier", None, None),
        ("3 chambres au 1er", None, None),
        ("3 chambres à l'étage", None, None),
        ("3 ch. à l'étage", None, None),
        ("3 chambres en sous-sol", None, None),
        ("3 chambres sous combles", None, None),
        ("3 chambres sous les combles", None, None),
        ("3 chambres au calme", None, 3),
        ("3 chambres au 2e étage", None, 3),
        ("2 salles de bains", None, None),
        ("Résidence Atrium 2 pièces", 2, None),
    ],
)
def test_figures_near_the_rooms(line, rooms, bedrooms):
    found = told(line)
    assert (found.get("rooms"), found.get("bedrooms")) == (rooms, bedrooms)


@pytest.mark.parametrize(
    "line",
    lines("""
12 photos
Réf. 44117
Réf. 44300
Annonce n° 44300
ID 2876543210
23/12/2026 à 08h15
Aujourd'hui, 08:15
Il y a 3 heures
Étage 3/5
C (152 kWh/m²/an)
2 niveaux
Nouveau
Voir l'annonce
"""),
)
def test_a_figure_that_says_nothing_of_the_home(line):
    assert told(line) == {}


LABELS = """
Pièces|Nombre de pièces|Chambres|Terrain|Surface du terrain|Surface de la parcelle|Jardin
Superficie|Superficie du jardin|Surface habitable|Surface totale|Surface (m²)|Séjour|Étage
Salles de bains
Salle d'eau|SDB|DPE|GES|Classe énergie|Climat|Photos|Année|Niveaux|Garage|Places de parking
Places de stationnement
"""


@pytest.mark.parametrize("label", lines(LABELS))
def test_a_figure_goes_with_the_label_above_it(label):
    assert together(["Maison", label, "3", "Calme"]) == ["Maison", f"{label} | 3", "Calme"]
    assert together(["Maison", "Calme", label]) == ["Maison", "Calme", label]
    assert together([f"{label} :", "3"]) == [f"{label} : 3"]
    assert together([f"🏠 {label}", "🏠 3"]) == [f"🏠 {label} | 🏠 3"]


@pytest.mark.parametrize(
    "figure", ["450", "1 250 m²", "1,2 ha", "D", "4e", "4ème", "1er", "3/5", "RDC"]
)
def test_a_label_goes_with_the_figure_below_it(figure):
    assert together(["Terrain", figure]) == [f"Terrain | {figure}"]


@pytest.mark.parametrize(
    "name",
    lines("pièces|chambres|m²|m² habitables|m² de terrain|m² utiles|ha|de terrain|de jardin|€"),
)
def test_a_figure_goes_with_the_name_below_it(name):
    assert together(["Maison", "3", name]) == ["Maison", f"3 {name}"]


@pytest.mark.parametrize(
    ("column", "joined"),
    [
        ("5|pièces|3|chambres", "5 pièces|3 chambres"),
        ("Pièces|5|Chambres|3", "Pièces ¦ 5|Chambres ¦ 3"),
        ("Surface|112 m²|5|pièces", "Surface ¦ 112 m²|5 pièces"),
        ("5|pièces|Surface|112 m²", "5 pièces|Surface ¦ 112 m²"),
        ("Surface|112 m²|5|pièces|DPE|D", "Surface ¦ 112 m²|5 pièces|DPE ¦ D"),
        ("GES|DPE|D", "GES|DPE ¦ D"),
        ("5|pièces|3", "5|pièces|3"),  # five rooms, or three?
        ("Pièces|Chambres|5|3", "Pièces|Chambres|5|3"),
    ],
)
def test_only_what_goes_together_for_sure_is_put_together(column, joined):
    assert "|".join(together(column.split("|"))) == joined.replace("¦", "|")


# ---- Where it is ----


@pytest.mark.parametrize(
    ("line", "town", "postcode"),
    [
        ("Nantes", "Nantes", None),
        ("NANTES", "Nantes", None),
        ("Nantes 44300", "Nantes", "44300"),
        ("44300 Nantes", "Nantes", "44300"),
        ("Nantes (44300)", "Nantes", "44300"),
        ("Nantes - 44300", "Nantes", "44300"),
        ("Nantes Doulon 44300", "Nantes", "44300"),
        ("Doulon 44300", "Nantes", "44300"),
        ("La Valbonne (01)", "La Valbonne", None),
        ("Nonza (2B)", "Nonza", None),
        ("2B - Nonza", "Nonza", None),
        ("Nonza, 2B", "Nonza", None),
        ("Haute-Goulaine Bourg 44115", "Haute-Goulaine", "44115"),
        ("Ancenis 44150", "Ancenis-Saint-Géréon", "44150"),
        ("Rezé 44400, Nantes", "Rezé", "44400"),
        ("Rezé 44400 - Nantes (44)", "Rezé", "44400"),
        ("Nantes (44)", "Nantes", None),
        ("44 - Nantes", "Nantes", None),
        ("Nantes, 44", "Nantes", None),
        ("Centre-ville, Angers (49)", "Angers", None),
        ("Angers centre", "Angers", None),
        ("Nantes, Loire-Atlantique", "Nantes", None),
        ("Angers, Maine-et-Loire (49)", "Angers", None),  # Loiré is a town of there
        ("Arras - Pas-de-Calais (62)", "Arras", None),
        ("Laval, Mayenne - 53", "Laval", None),
        ("Le Mans (72)", "Le Mans", None),
        ("Nantes, quartier Doulon", "Nantes", None),
        ("12 rue de Paris, Nantes", "Nantes", None),
        ("12 rue de Nantes, 44300 Nantes", "Nantes", "44300"),
        ("Nantes (44), à 10 min du centre de Nantes", "Nantes", None),
        ("St Herblain (44)", "Saint-Herblain", None),
        ("St-Herblain", "Saint-Herblain", None),
        ("SAINT HERBLAIN 44800", "Saint-Herblain", "44800"),
        ("La Baule", "La Baule-Escoublac", None),
        ("La Baule 44500", "La Baule-Escoublac", "44500"),
        ("Ancenis (44150)", "Ancenis-Saint-Géréon", "44150"),
        ("Les Sables-d'Olonne", "Les Sables-d'Olonne", None),
        ("Maison 5 pièces à Nantes", "Nantes", None),
        ("Vente maison Nantes", "Nantes", None),
        ("Appartement T3 Nantes", "Nantes", None),
        ("Vertou (44120) - 279 500 €", "Vertou", "44120"),
        ("Exclusivité - Nantes", "Nantes", None),
        ("Villa Nantes", "Nantes", None),
        ("Studio Nantes", "Nantes", None),
        ("Terrain Nantes", "Nantes", None),
        ("5 pièces Nantes", "Nantes", None),
        ("3 chambres Nantes", "Nantes", None),
        ("64 m² Nantes", "Nantes", None),
        ("Maison | 5 pièces | 112 m² | Balcon | Cave | Nantes", "Nantes", None),
        (f"Maison {'calme ' * 25}- 279 500 € - Nantes", "Nantes", None),
        ("Paris 15ème (75015)", "Paris", "75015"),
        ("75015 Paris", "Paris", "75015"),
        ("Saint-Denis 93200", "Saint-Denis", "93200"),
        ("Secteur : Nantes (44)", "Nantes", None),
        ("Vertou, proche Nantes (44)", "Vertou", None),
        ("Vertou, rue de Nantes (44)", "Vertou", None),
        ("Vue directe à Nantes", "Nantes", None),
        ("Nantes - axe Angers", "Nantes", None),
        ("Relaxe - Nantes", "Nantes", None),
        ("Notre-Dame-de-Monts 85690", "Notre-Dame-de-Monts", "85690"),
        ("Notre Dame de Monts 85690", "Notre-Dame-de-Monts", "85690"),
        # Once towns, now a part of another.
        ("Saint-Géréon 44150", "Ancenis-Saint-Géréon", "44150"),
        ("Vritz 44540", "Vallons-de-l'Erdre", "44540"),
        ("Saint-Rémy-de-Salers 15140", "Saint-Martin-Valmeroux", "15140"),
        ("Sainte-Barbe-sur-Gaillon 27600", "Le Val d'Hazey", "27600"),
        ("Salers 15140", "Salers", "15140"),
        ("Maison 10140 Amance", "Amance", "10140"),  # and not Maison-des-Champs, of this code too
        ("Gaillon 27600", "Gaillon", "27600"),
        ("Moon-sur-Elle 50680", "Moon-sur-Elle", "50680"),  # « elle » alone is of a sentence
        ("Saint-Jean-d'Elle 50810", "Saint-Jean-d'Elle", "50810"),
    ],
)
def test_the_town_that_a_line_names(line, town, postcode):
    found = told(line)
    assert (found.get("town"), found.get("postcode")) == (town, postcode)


@pytest.mark.parametrize(
    ("line", "insee"),
    [
        ("Paris 15e", "75115"),
        ("Lyon 3e", "69383"),
        ("Marseille 8ème arrondissement", "13208"),
        ("Saint-Denis (93)", "93066"),
        ("Avrillé (49)", "49015"),
        ("49 - Avrillé", "49015"),
        ("Maison | 49 - Avrillé", "49015"),
        ("Maison (49 - Avrillé)", "49015"),
        ("Avrillé, 49", "49015"),
        ("Avrillé - 49", "49015"),
        ("Maison, Avrillé 49", "49015"),
        ("Maison - Avrillé 49", "49015"),
        ("Avrillé (85)", "85010"),
    ],
)
def test_a_name_that_several_places_have_goes_with_its_number(line, insee):
    assert told(line)["insee"] == insee


def test_a_town_is_known_by_its_name_when_it_is_large_enough():
    names = ["Abbaretz", "Louisfert", "La Baule", "Château-Arnoux", "Villieu-Loyes", "Digne"]
    assert [told(name).get("town") for name in names] == [
        "Abbaretz",
        None,  # 945 inhabitants
        "La Baule-Escoublac",
        "Château-Arnoux-Saint-Auban",
        None,  # the beginning of a name, and 3 849 inhabitants
        None,  # one word, that begins the name of Digne-les-Bains
    ]


@pytest.mark.parametrize(
    "line",
    lines("Mauves|Carignan|Argentré|Lagor|Parigné|Douvres|Joinville|Thaon|Fournès|Collonges|Mours"),
)
def test_a_name_that_begins_that_of_a_larger_town_is_not_sure(line):
    """« Mauves » is how people call Mauves-sur-Loire, and there is a Mauves."""
    assert told(line) == {}


@pytest.mark.parametrize(
    "word",
    lines(
        "Vue|Loué|Mer|Jardin|Campagne|Montagne|Ville|Bourg|Rue|Sens|Signes|Monnaie|Charge|Plaisir"
        "|La terrasse|Le cellier|Vienne|Mayenne|Indre|Corrèze|Doubs|Anjou|Champagne"
    ),
)
def test_a_word_that_is_also_the_name_of_a_town_names_none(word):
    assert not told(word).keys() & {"town", "somewhere"}


@pytest.mark.parametrize("code", ["44330", "Code postal : 44330", "Code postal ..... 44330"])
def test_a_postcode_alone_goes_with_the_town_beside_it(code):
    for lines in (["Vallet", code], [code, "Vallet"]):
        found = facts("\n".join(["Maison 5 pièces 112 m²", *lines, "279 500 €"]))
        assert (found["city"], found["postcode"]) == ("Vallet", "44330")
    # Two towns are called Vallet.
    assert facts(f"Maison 5 pièces 112 m²\nVallet\nCalme\n{code}\n279 500 €") is None


def test_a_name_that_several_towns_have_is_somewhere():
    assert told("Avrillé") == {"somewhere": "Avrillé"}
    assert told("école, cours, gare") == told("Combles") == told("Torpes") == {}  # two villages


@pytest.mark.parametrize(
    "line", ["€", "euros", "EUR", "m²", "m2", "km", "vues", "visites", "annonces"]
)
def test_five_figures_that_are_no_postcode(line):
    assert told("Sautron 44880")["postcode"] == "44880"
    assert not told(f"Bien 44880 {line}").keys() & {"town", "postcode"}
    assert "town" not in told("Bien 448801")


@pytest.mark.parametrize(
    "word",
    lines("Réf.|Référence|Numéro|Mandat|Annonce|Dossier|Lot|ID|CS|BP|RCS|n°|#|1"),
)
def test_a_reference_is_no_postcode(word):
    assert "town" not in told(f"{word}{'' if word == '1' else ' '}44880")


@pytest.mark.parametrize(
    "line",
    lines("""
Saint-Denis
Avrillé
Sainte-Luce
Village
Loire-Atlantique (44)
Maine-et-Loire (49)
49 - Maine-et-Loire
Pas-de-Calais (62)
Côtes-d'Armor (22)
Seine-Saint-Denis (93)
Territoire de Belfort (90)
Gironde (33)
Corrèze (19)
Doubs (25)
Mayenne (53)
Mayenne
Vue mer
Centre 44115
85220 L'Étang
35120 La Lande
35460 Le Bois
44390 Les Landes
35360 Saint-Joseph
44680 Sainte-Barbe
Volets : orange
Proche Nantes
À 10 min de Nantes
Secteur Nantes Nord
Quartier Saint-Félix
Quartier : Vertou
Secteur : Vertou
Résidence | Vertou
Proche : Vertou
Gare : Vertou
Métro : Vertou
Tram : Vertou
Rue de Nantes
Face à Nantes
Accès à Nantes
Accès rapide à Nantes
Rapidement à Nantes
Accès direct à Nantes
Directement à Nantes
Accès facile à Nantes
Facilement à Nantes
À proximité à Nantes
Axe Angers - Cholet
Axe : Angers
Agence Nantes Sud
Orpi Nantes
Cabinet Martin, Vertou
maison à sens unique
Vertou 44300
"""),
)
def test_a_town_that_is_not_sure_is_not_said(line):
    assert "town" not in told(line)


@pytest.mark.parametrize(
    "words",
    lines(
        "Proche|Proche de|À proximité de|Près de|Secteur|Vers|Entre Angers et|Au sud de|Au nord de"
        "|À l'est de|À l'ouest de|À 10 min de|À 10 mn de|À 10 minutes de|À 1 minute de|À 5 km de"
        "|Pays de|Agglomération de|Métropole de|Région de|Porte de|Aux portes de|Autour de"
        "|Aux alentours de|Environs de|Périphérie de|Banlieue de|En limite de|Rue de|Route de"
        "|Avenue de|Boulevard de|Place de|À 10 min|Sud|Non loin de|À deux pas de|À 10 min à pied de"
        "|À 10 min en train de|À 10 min du centre de|À 10 min du centre-ville de"
    ),
)
def test_a_town_that_the_home_is_near_is_not_its_own(words):
    assert "town" in told("Nantes (44)")
    assert told(f"{words} Nantes (44)") == told(f"{words} Nantes 44300") == {}
    assert "town" not in told(f"{words.replace(' de', ' d’')}Angers (49)")


@pytest.mark.parametrize(
    "line",
    lines("""
Proche du Mans (72)
À 10 min des Herbiers 85500
Proche Le Mans (72)
Proche Les Herbiers (85)
Proche de La Baule (44)
À 5 km de l'Haÿ-les-Roses 94240
À 10 min de St Nazaire (44)
Proche St-Herblain 44800
Proche Saint Herblain 44800
À 5 min de Ste-Luce-sur-Loire 44980
Proche d'Ancenis (44)
À 10 min de la gare de Nantes (44)
Vue sur Le Croisic (44)
Vues sur Nantes (44)
Nantes (10 min)
Nantes (44) à 10 min
Nantes (44) : 10 minutes en voiture
Nantes 44300 (à 10 mn)
Nantes · 10 min · Calme
Axe Angers - Cholet - Saumur
Entre Nantes - Angers
Entre Saumur / Angers
"""),
)
def test_a_town_nearby_may_be_written_in_another_way(line):
    """« du Mans », for Le Mans."""
    assert told(line) == {}


@pytest.mark.parametrize(
    "line",
    lines("""
Nantes (44) à 4 km
44300 Nantes - 4 km
Nantes, tram à 5 min
Nantes (5 min tram)
Nantes - 5 min de la gare
Nantes (44) à 10 min du tram
Entre mer et campagne - Nantes
Vue sur parc - Nantes (44)
"""),
)
def test_a_town_may_be_followed_by_what_is_near(line):
    """« À 4 km »: from where the user looks."""
    assert told(line)["town"] == "Nantes"


@pytest.mark.parametrize(
    "seller",
    lines(
        "Agence|Agences|Immobilier|Immo|Cabinet Martin|Notaire|Étude Martin|Conseiller|Conseillère"
        "|Mandataire|Négociatrice|SARL Martin|SAS Martin|Orpi|Century 21|Laforêt|ERA|Guy Hoquet"
        "|Citya|Foncia|Nexity|IAD|Safti|Stéphane Plaza|Nestenn|Office notarial|Notariale"
        "|Martin Transactions|Régie Martin|Square Habitat|L'Adresse|Arthurimmo|Côté Particuliers"
        "|Capifrance|Optimhome|Mégagence|Expertimo|Efficity|Barnes|Sotheby's|Engel & Völkers"
        "|Giboire"
    ),
)
def test_the_town_of_a_seller_is_not_that_of_the_home(seller):
    assert told(f"{seller} Nantes") == told(f"{seller}, Vertou") == {"agency": True}
    assert told(f"Nantes - {seller}") == {"agency": True, "town": "Nantes"}


@pytest.mark.parametrize(
    "line",
    lines("""
Nantes | Frais d'agence : 4 %
Nantes | Honoraires d'agence : 4 %
Nantes | Commission d'agence : 4 %
Nantes | Sans agence
Nantes | Prix hors agence
Nantes | Agences s'abstenir
Nantes | Proche agences et commerces
Nantes | Agence postale au pied
Nantes | Agence bancaire au pied
Vente immobilier Nantes
Orpi Nantes 279 500 €
Orpi Nantes 279 500 euros
Orpi Nantes 112 m²
Orpi Nantes 5 pièces
Orpi Nantes 5 p
Orpi Nantes 3 chambres
Orpi Nantes 12 photos
"""),
)
def test_a_word_of_agencies_does_not_always_name_one(line):
    """With a figure of the home beside it, the town may be that of the home."""
    assert "agency" not in told(line)


def test_an_agency_says_nothing_of_the_home_but_who_sells_it():
    found = facts(f"{HOUSE}\nAgence du Port, 3 quai de Rezé, Vertou")
    assert (found["city"], found["seller"]) == ("Nantes", "professional")
    assert facts("Maison 5 pièces 112 m²\n279 500 €\nAgence Nantes Sud") is None


# ---- What else it may say ----


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("Balcon", {"outdoor_spaces": ["balcony"]}),
        ("Avec balcon et cave", {"outdoor_spaces": ["balcony"], "storage_rooms": ["cellar"]}),
        ("Terrasse de 20 m²", {"outdoor_spaces": ["terrace"]}),
        ("Belle terrasse", {"outdoor_spaces": ["terrace"]}),
        ("Toit-terrasse", {"outdoor_spaces": ["terrace"]}),
        ("Loggia fermée", {"outdoor_spaces": ["loggia"]}),
        ("Sous-sol complet", {"storage_rooms": ["basement"]}),
        ("Combles aménageables", {"storage_rooms": ["attic"]}),
        ("Grenier", {"storage_rooms": ["attic"]}),
        ("Grand jardin clos", {"garden": True}),
        ("Jardin 300 m²", {"garden": True, "garden_area": 300}),
        ("Jardin : non", {"garden": False}),
        ("Jardin | Aucun", {"garden": False}),
        ("Piscine | Oui", {"pool": True}),
        ("Avec ascenseur", {"lift": True}),
        ("Sans ascenseur", {"lift": False}),
        ("Parking", {"parking": True}),
        ("Garage et parking", {"parking": True}),
        ("Grand garage", {"parking": True}),
        ("Double garage", {"parking": True}),
        ("Une place de stationnement", {"parking": True}),
        ("2 places de parking", {"parking_spaces": 2}),
        ("Parking : non", {}),
        ("Box en sous-sol", {"parking": True}),
        ("1 salle de bains + 1 salle d'eau", {"bathrooms": 2}),
        ("1 SDB, 1 SDE", {"bathrooms": 2}),
        ("1 salle de douche", {"bathrooms": 1}),
        ("RDC", {"floor": 0}),
        ("Rez-de-jardin", {"floor": 0}),
        ("1er étage", {"floor": 1}),
        ("2nd étage", {"floor": 2}),
        ("2ème étage", {"floor": 2}),
        ("3e étage", {"floor": 3}),
        ("Étage : 3", {"floor": 3}),
        ("Rez-de-chaussée", {"floor": 0}),
        ("3e et dernier étage", {"floor": 3, "top_floor": True}),
        ("DPE : C", {"energy_class": "C"}),
        ("DPE : A | Climat : A", {"energy_class": "A", "ghg_class": "A"}),
        ("Classe énergie D - GES B", {"energy_class": "D", "ghg_class": "B"}),
        ("DPE D / GES B", {"energy_class": "D", "ghg_class": "B"}),
        ("DPE / GES : D / B", {"energy_class": "D", "ghg_class": "B"}),
        ("DPE/GES D/B", {"energy_class": "D", "ghg_class": "B"}),
        ("Énergie / climat : D / B", {"energy_class": "D", "ghg_class": "B"}),
        ("DPE / GES : D", {"energy_class": "D"}),
        ("DPE/GES : D", {"energy_class": "D"}),
        ("Étage ........ 2 / 3", {"floor": 2, "top_floor": False}),
        ("Étage .. 2 / 3", {"floor": 2, "top_floor": False}),
        ("Étage ____ 2", {"floor": 2}),
        ("Étage | 4e", {"floor": 4}),
        ("Étage 5/5", {"floor": 5, "top_floor": True}),
        ("1er étage sur 3", {"floor": 1, "top_floor": False}),
        ("3/4 étage", {"floor": 3, "top_floor": False}),
        ("3 / 4 ét.", {"floor": 3, "top_floor": False}),
        ("3e sur 4 étages", {"floor": 3, "top_floor": False}),
        ("4/4 étage", {"floor": 4, "top_floor": True}),
        ("Étage 2 | 3 chambres", {"floor": 2, "bedrooms": 3}),
        ("3e ét. · asc.", {"floor": 3, "lift": True}),
        ("Sans asc.", {"lift": False}),
        ("Pas d'ascenseur", {"lift": False}),
        ("3e ét. s/asc.", {"floor": 3, "lift": False}),
        ("S/ ascenseur", {"lift": False}),
        ("Ascenseur : 0", {"lift": False}),
        ("✅ Balcon", {"outdoor_spaces": ["balcony"]}),
        ("Dernier étage 64 m²", {"top_floor": True}),
        ("DPE énergie : D", {"energy_class": "D"}),
        ("Ascenseur ........ non", {"lift": False}),
        ("Ascenseur ... oui", {"lift": True}),
        ("Programme neuf", {"newness": "new"}),
        ("VEFA", {"newness": "new"}),
        ("Appartement neuf", {"newness": "new"}),
        ("Appartement T3 neuf", {"newness": "new"}),
        ("Logement neuf", {"newness": "new"}),
        ("Calme | Neuf", {"newness": "new"}),
        ("Neuf", {"newness": "new"}),
        ("12 photos", {"photo_count": 12}),
        ("Photos : 12", {"photo_count": 12}),
        ("Nombre de photos : 12", {"photo_count": 12}),
        ("Photo | 1", {"photo_count": 1}),
        ("Agence du Port - 12 photos", {"photo_count": 12, "seller": "professional"}),
        ("Particulier", {"seller": "private"}),
        ("Vendeur : particulier", {"seller": "private"}),
        ("Annonce de particulier", {"seller": "private"}),
        ("Entre particuliers", {"seller": "private"}),
        ("De particulier à particulier", {"seller": "private"}),
        ("Mis en vente hier par un particulier", {"seller": "private"}),
        ("Vente directe par la propriétaire", {"seller": "private"}),
        ("Vente directe par le propriétaire", {"seller": "private"}),
        ("Vente directe par les propriétaires", {"seller": "private"}),
        ("Vente directe par sa propriétaire", {"seller": "private"}),
        ("Vente directe par son propriétaire", {"seller": "private"}),
        ("Vente directe par ses propriétaires", {"seller": "private"}),
        ("Vente directe par des particuliers", {"seller": "private"}),
        ("Proposé par un professionnel", {"seller": "professional"}),
        ("Vendu par un professionnel", {"seller": "professional"}),
        ("Pro", {"seller": "professional"}),
        ("Agence du Port", {"seller": "professional"}),
        (
            "🛗 ascenseur ☀️ balcon 🚗 garage",
            {"lift": True, "outdoor_spaces": ["balcony"], "parking": True},
        ),
        ("Avec balcon, proposé à 279 500 €", {"outdoor_spaces": ["balcony"]}),
        (
            "3 chambres | Balcon • Cave",
            {"bedrooms": 3, "outdoor_spaces": ["balcony"], "storage_rooms": ["cellar"]},
        ),
    ],
)
def test_what_a_short_line_adds(line, found):
    assert besides(line) == found


def test_a_name_at_the_end_of_a_line_is_not_that_of_the_next_line():
    """The names of a table above its figures."""
    assert besides("Pièces | Étage\n3 | 2") == {}
    assert besides("Balcon\nNon meublé") == {"outdoor_spaces": ["balcony"]}
    for answers in ("Non", "NC", "0", "Aucun", "Oui | Non"):
        assert besides(f"Ascenseur | Balcon\n{answers}") == {}
    for answer in ("Oui", "Non", "NC", "0", "Aucun"):
        assert besides(f"Ascenseur | Balcon\nNon | {answer}") == {}


@pytest.mark.parametrize(
    "words",
    lines(
        "Balcon|Un balcon|2 balcons|Beau balcon|Petit balcon|Joli petit balcon|Avec un grand balcon"
        "|Cave et balcon"
    ),
)
def test_a_balcony_is_said_in_many_ways(words):
    assert facts(f"{FLAT}\n{words}")["outdoor_spaces"] == ["balcony"]
    assert facts(f"{words}\n{FLAT}")["outdoor_spaces"] == ["balcony"]


def test_the_first_line_of_a_card_says_as_much_as_the_others():
    assert facts(f"Neuve\n{HOUSE}")["newness"] == "new"
    assert facts(f"Plain-pied\n{HOUSE}")["single_level"] is True
    assert facts(f"Mitoyenne\n{HOUSE}")["detached"] is False


@pytest.mark.parametrize(
    ("words", "found"),
    [
        ("Maison individuelle", {"detached": True}),
        ("Maison mitoyenne", {"detached": False}),
        ("Maison semi-individuelle", {"detached": False}),
        ("Maison ancienne mitoyenne", {"detached": False}),
        ("Villa jumelée", {"detached": False}),
        ("Pavillon individuel", {"detached": True}),
        ("Calme, mitoyenne d'un côté", {"detached": False}),
        ("Non mitoyenne", {"detached": True}),
        ("Jumelée par le garage", {"detached": False}),
        ("Maison neuve", {"newness": "new"}),
        ("Villa neuve", {"newness": "new"}),
        ("Maison de plain-pied", {"single_level": True}),
        ("Villa plain-pied", {"single_level": True}),
        ("Pavillon de plain-pied", {"single_level": True}),
        ("Plain-pied", {"single_level": True}),
        ("Terrain 450 m²", {"land_area": 450}),
    ],
)
def test_what_only_a_house_may_say(words, found):
    assert besides(words, HOUSE) == found


@pytest.mark.parametrize(
    "line",
    lines("""
Pas de jardin
Vue sur jardin
Jardin commun
Jardin de la commune
Jardin partagé
Jardin collectif
Jardin des Plantes
Jardin du Luxembourg
Jardin d'hiver
Jardin botanique
Garage possible
Garage prévu
Garage à créer
Garage à construire
Garage à prévoir
Garage en sus
Garage non inclus
Garage vendu séparément
Parking en option
Parking public
Parking à côté
Parking à 50 m
Parking à 50 mètres
Parking à 2 km
Parking à 5 mn
Parking à 5 min
Parking à 5 minutes
Parking à 20 pas
Parking à proximité
Parking près du tram
Parking du quartier
Proche commerces, parking, tram
Résidence avec piscine
Résidence Les Terrasses
Piscine municipale
Piscine de la résidence
Cave à vin
Combles perdus
Vie de plain-pied
2 étages
À l'étage : 3 chambres
Étage : 1 suite parentale
Étage : 1 salle de jeux
Étage : 3 ch.
Étage 3 pièces
Étage 3 p.
Ascenseur sauf dernier étage
Ascenseur en cours d'installation
DPE C après travaux
12 salles de bains
DPE : en cours
DPE : à venir
DPE à venir
DPE à refaire
DPE d'origine
DPE énergie
Énergie : gaz
Énergie : en attente
Classe énergie : NC
Classe énergie : non communiquée
Classe énergie : vierge
Performance énergétique : non communiquée
Ascenseur : NC
Ascenseur : non communiqué
Ascenseur | -
Ascenseur : /
Ascenseur : aucun renseignement
Jardin : non clos
Jardin : 0 m²
Ascenseur en projet
Ascenseur à venir
Ascenseur voté
Ascenseur, installation votée
Balcon : 0
Balcon(s) : 0
0 balcon
0 cave
Garage(s) : 0
Parking : 0
Parking visiteurs
Parking gratuit
Parking facile
Parking à la location
Parking en location
Box vélos
Box internet
Garage transformé
Cave transformée
❌ Balcon
✗ Balcon
✘ Balcon
🚫 Balcon
✕ Balcon
✖️ Balcon
Ascenseur ❌
Étage 64 m²
À l'étage 64 m²
Étage 3,5 m²
État neuf
Cuisine neuve
Hôtel particulier
Agences s'abstenir
Pro s'abstenir
Sans frais d'agence
Visite virtuelle
Terrain 450 m²
"""),
)
def test_a_line_that_adds_nothing_sure(line):
    """The last one is the land of the whole building."""
    assert besides(line) == {}


@pytest.mark.parametrize(
    "about",
    [
        "Bel appartement au calme avec balcon, cave et parking, à 5 minutes du tram. À saisir.",
        "Au calme avec balcon, à deux pas du parc. Venez vite le visiter",
        "Au calme avec balcon, cave et parking, à deux pas du parc et des écoles…",
        "Au calme avec balcon, cave et parking, à deux pas du parc et des écoles...",
        "Au calme avec balcon et cave, séjour ouvert sur une terrasse de 14 m².",
        "Au calme avec balcon, cave et parking, à deux pas du parc, des écoles, des commerces et du"
        " tram, dans une petite copropriété bien tenue",
        "Balcon. Appartement au calme. 64 m². 279 500 €. Parking.",
        "Balcon ! Appartement au calme, 64 m², 279 500 €, parking",
        "Balcon… Appartement au calme, 64 m², 279 500 €, parking",
        "Balcon et parking ?",
        "Je vends avec balcon",
        "Notre coup de cœur, avec balcon",
        "Ils ont un balcon",
        "Ils gardent un balcon",
        "Il garde un balcon",
        "On y trouve un balcon",
        "Elle avait un balcon",
        "Elle garde un balcon",
        "Elles gardent un balcon",
        "Le logis avait un balcon",
        "Les murs avaient un balcon",
        "Nous avons mis un balcon",
        "Quel balcon",
        "Quelle vue, un balcon",
        "Quels volumes, un balcon",
        "Quelles vues, un balcon",
        "Comment choisir, balcon",
        "Combien, avec balcon",
        "Pourquoi, avec balcon",
        "Ici, c'est avec balcon",
        "Se vend avec balcon",
        "Se négocie avec balcon",
        "S'y vend avec balcon",
    ],
)
def test_the_words_of_a_description_add_nothing(about):
    assert "description" in told(about)
    assert besides(about) == {}


def test_the_price_of_an_article_is_not_that_of_a_home():
    article = "Claire et Hugo ont acheté cette maison de 130 m² à Angers pour 148 000 €"
    assert told(article) == {"description": True, "kind": "house", "in words": 148_000}
    assert facts(article) is None


@pytest.mark.parametrize(
    "line",
    [
        "Balcon. Au calme.",  # short
        "Balcon, appartement au calme, 64 m² habitables, 2 ch.",
        "Balcon, appartement au calme, 64 m² habitables, 3 p.",
        "Balcon, appartement au calme, surface de 64 m² hab.",
        "Balcon, appartement au calme, 2 ch. Garage, 64 m² hab. Nantes",
        "Balcon, appartement au calme de 64 m² à Nantes : 279 500 €.",
        "Balcon, appartement au calme de 64 m² à Nantes (44300), au prix de 279 500 €, au troisième"
        " étage d'une petite copropriété de 1998",
        "Balcon ........................................ Oui",
        "3 pièces, dont 2 chambres, balcon, cave et parking, vue dégagée.",
        "3 p. dont 2 chambres, balcon, cave et parking, vue bien dégagée.",
        "64 m² au calme, 2 chambres, balcon, cave et parking, vue dégagée.",
    ],
)
def test_a_line_that_ends_with_a_dot_is_not_always_a_sentence(line):
    assert "description" not in told(line)
    assert facts(f"{FLAT}\n{line}")["outdoor_spaces"] == ["balcony"]


def test_what_a_description_costs_is_not_the_price_of_the_home():
    about = "Au calme d'une impasse, cette maison séduit par ses volumes, pour un loyer de 850 €."
    assert told(about) == {"description": True, "kind": "house"}


def test_a_private_seller_beside_an_agency_is_not_sure():
    assert "seller" not in facts(f"{HOUSE}\nParticulier\nAgence du Port")


# ---- Whole messages ----


@pytest.mark.parametrize("alert", EXPECTED, ids=lambda alert: alert["file"])
def test_the_listings_of_an_invented_alert_are_read_right(alert):
    portal, text = BY_KEY[alert["portal"]], (ALERTS / alert["file"]).read_text(encoding="utf-8")
    written = {"text" if alert["file"].endswith(".txt") else "html": text}
    envelope = Envelope(uid=1, sender="", sent_at=datetime.now(UTC), size=len(text))
    cards = cards_of(Message(envelope=envelope, **written), portal)
    for card, expected in zip(cards, alert["cards"], strict=True):
        read, outcome = read_card(card, TOWNS), expected.get("outcome", "listing")
        if outcome == "unsure":
            assert read is None
        elif outcome == "no_home":
            with pytest.raises(NoHomeError):
                draft_of(portal, card, read)
        else:
            found = {fact.name: plain(fact.value) for fact in read.facts}
            assert found == expected["facts"] | {"transaction": "sale"}
            assert expected["title"] in (None, read.title)


# ---- The sentences of a card ----

WALLS = "Au calme d'une impasse, maison de 1930 avec un jardin de 450 m² et un garage."
ROOMS = "Séjour de 42 m² ouvert sur la terrasse, trois chambres à l'étage."
AMENITIES = "Balcon, cave, parking, ascenseur, gardien, digicode, interphone"


def test_the_sentences_of_a_card_are_kept_for_who_reads_better():
    card = Card(text=f"{HOUSE}\n{WALLS}\n{AMENITIES}\nJe contacte le vendeur\n{ROOMS}")
    assert description_of(card, TOWNS) == f"{WALLS}\n{ROOMS}"
    short = "Au calme, près du parc et des bons commerces."
    assert (len(short), description_of(Card(text=short), TOWNS)) == (45, short)
    assert "garden_area" not in facts(card.text), "no rule is sure of what they say"


@pytest.mark.parametrize("text", [HOUSE, "", f"{HOUSE}\n{WALLS}\n" + 60 * f"{ROOMS}\n"])
def test_a_card_without_a_sentence_or_with_several_homes_has_no_description(text):
    assert description_of(Card(text=text), TOWNS) == ""
    assert description_of(Card(text=f"{HOUSE}\n{WALLS}", alone=False), TOWNS) == ""


# ---- What was made to be slow ----


@pytest.mark.parametrize(
    "piece",
    [
        "1 ",
        "1",
        "279 500 € ",
        "de 1 ",
        "Maison ",
        "Nantes ",
        "à Nantes ",
        "Saint-",
        "44300 ",
        "terrain 1 m² ",
        "jardin 1 ",
        "pièces | 1 | ",
        "- ",
        "a ",
        "a",
        "(",
        ". A",
        "agence, ",
        "avec un grand ",
        "vendu ",
        "le bien ",
        "+ garage a ",
        "1 € de taxe ",
        "chambres de ",
        "non | ",
        "proche de la ",
        "Angers, Maine-et-Loire (49) ",
        "\n5\npièces",
        "\nNantes, 1 €",
    ],
)
def test_a_card_made_to_be_slow_is_read_at_once(piece):
    card = Card(text=(piece * 4_000)[:4_000])
    start = time.process_time()
    read_card(card, TOWNS)
    in_time(time.process_time() - start, 1)
