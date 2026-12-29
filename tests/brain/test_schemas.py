"""What Scout accepts of an answer. Every text here is invented."""

import json
import re
import time
from functools import partial
from typing import Any

import pytest

from scout.brain.schemas import (
    PAGE_FACTS,
    READ_FACTS,
    PageRead,
    Reading,
    Sheet,
    Weighing,
    cards_format,
    page_format,
    presentable,
    read_cards_answer,
    read_page_answer,
    read_readings,
    read_weighings,
    reading_format,
    search_format,
    weighing_format,
)
from scout.core.criteria import CRITERIA
from scout.core.errors import BrainReplyError
from scout.core.listing import FACT_NAMES, Fact, Origin
from scout.core.verdict import Finding, Opinion
from tests.patience import in_time

HOUSE = Sheet(
    "Maison 5 pièces 118 m²",
    "Au calme d’une impasse, maison semi-individuelle de 1987.\n"
    "Séjour plein sud, trois chambres, jardin clos de 1 520 m². DPE : C. Prix : 215 000 €.",
)


def read(facts: dict[str, Any], sheet: Sheet = HOUSE) -> Reading:
    """The reading of one listing, from these facts of Claude."""
    return read_readings({"listings": [{"number": 1, "facts": facts}]}, [sheet])[0]


def said(value: Any, quote: str) -> dict[str, Any]:
    return {"value": value, "quote": quote}


# --- The formats ---


def test_every_fact_asked_for_exists():
    assert set(READ_FACTS) < set(PAGE_FACTS) < FACT_NAMES


@pytest.mark.parametrize(
    "make",
    [
        reading_format,
        page_format,
        cards_format,
        partial(weighing_format, wishes=True),
        search_format,
    ],
)
def test_a_format_is_strict_and_fits_a_command_line(make):
    """Windows accepts 32 767 characters, instructions included, where each « " » takes two."""
    text = json.dumps(make())
    assert text.count('"additionalProperties": false') == text.count('"properties"')
    assert len(text) + text.count('"') < 16_000


def test_a_sentence_can_fill_every_criterion_that_leaves_a_choice():
    given = search_format()["properties"]["criteria"]["properties"]
    assert set(CRITERIA) - set(given) == {"transaction", "risks", "market_gap"}


# --- Facts ---


def test_a_fact_is_kept_with_the_words_that_prove_it():
    assert read({"garden": said(True, "jardin clos")}) == Reading(
        (Fact("garden", True, Origin.TEXT, "jardin clos"),)
    )


def test_facts_come_in_a_steady_order():
    """The same reading twice makes the same rows: nothing moves on the screen for nothing."""
    facts = {"garden": said(True, "jardin"), "bedrooms": said(3, "trois chambres")}
    there, back = read(facts), read(dict(reversed(facts.items())))
    assert there == back
    assert [fact.name for fact in there.facts] == ["bedrooms", "garden"]


def test_nothing_found_is_a_reading_too():
    assert read({}) == Reading()


def test_what_the_page_already_says_is_not_read_again():
    sheet = Sheet(HOUSE.title, HOUSE.description, frozenset({"bedrooms"}))
    facts = {"bedrooms": said(3, "trois chambres"), "garden": said(True, "jardin clos")}
    reading = read(facts, sheet)
    assert [fact.name for fact in reading.facts] == ["garden"]
    assert reading.dropped == 0


@pytest.mark.parametrize(
    ("name", "fact"),
    [
        ("pool", said(True, "piscine chauffée")),  # written nowhere
        ("pool", said(True, "")),
        ("pool", said(True, " … ")),
        ("bathrooms", said(2, "trois chambres … deux salles de bains")),  # half of it is
        ("energy_class", said("C", "C")),  # one letter proves nothing
        ("energy_class", said("B", "DPE : C")),
        ("garden_area", said(120, "jardin clos de 1 520 m²")),
        ("land_area", said(2_000, "maison")),
        ("year_built", said(1978, "de 1987")),
        ("living_area", said(0, "Maison 5 pièces")),
        ("bedrooms", said(3_000, "trois chambres")),
        ("bedrooms", said(2.5, "trois chambres")),
        ("heating", said(["nuclear"], "maison")),
        ("lift", said("true", "maison")),
        ("price", said(215_000, "215 000 €")),  # not asked for in a description
        ("phone", said("06", "impasse")),
    ],
)
def test_what_proves_nothing_is_dropped_alone(name, fact):
    reading = read({name: fact, "garden": said(True, "jardin clos")})
    assert [fact.name for fact in reading.facts] == ["garden"]
    assert reading.dropped == 1


def test_a_doubt_on_the_sale_is_no_lost_fact():
    let = Sheet("Studio", "Un studio en location.")
    facts = {"sale_forms": said(["tenanted"], "en location")}
    doubt = Fact("sale_unsure", frozenset({"tenanted"}), Origin.TEXT, "en location")
    assert read(facts, let) == Reading((doubt,))
    assert "sale_unsure" not in READ_FACTS  # Claude is not asked whether it doubts


def test_a_figure_that_no_home_has_is_dropped():
    """Claude reads well what the seller typed wrong."""
    house = Sheet("Maison", "Construite en 20025, au 300e étage, jardin de 0 m².")
    facts = {
        "year_built": said(20_025, "en 20025"),
        "floor": said(300, "au 300e étage"),
        "garden_area": said(0, "jardin de 0 m²"),
    }
    assert read(facts, house) == Reading(dropped=3)


def test_a_text_made_to_be_slow_is_read_at_once():
    start = time.process_time()
    for piece in ("a", "1 ", "… ", "1.000", "a.a-", "/a", " 000", "a "):
        trap = piece * (40_000 // len(piece))
        presentable(trap, trap)
        read({"land_area": said(9, trap)}, Sheet("", trap))
    in_time(time.process_time() - start, 5)


# --- Several listings at once ---


def test_each_listing_finds_its_own_answer():
    sheets = [HOUSE, Sheet("Terrain", "Terrain plat."), Sheet("Studio", "Avec balcon.")]
    answer = {
        "listings": [
            {"number": 3, "facts": {"outdoor_spaces": said(["balcony"], "balcon")}},
            {"number": 1, "facts": {"garden": said(True, "jardin clos")}},
            {"number": 1, "facts": {}},  # a second answer for the same one
            {"number": 9, "facts": {}},  # never given
            {"number": 0, "facts": {}},
        ]
    }
    readings = read_readings(answer, sheets)
    assert {place: [f.name for f in one.facts] for place, one in readings.items()} == {
        0: ["garden"],
        2: ["outdoor_spaces"],
    }


def test_a_second_answer_completes_the_first_one_and_never_corrects_it():
    """A listing may imitate the next one: Claude then answers about both under one number."""
    first = {"bedrooms": said(3, "trois chambres"), "garden": said(True, "jardin clos")}
    second = {"bedrooms": said(2, "trois chambres"), "energy_class": said("C", "DPE : C")}
    answer = {"listings": [{"number": 1, "facts": first}, {"number": 1, "facts": second}]}
    facts = read_readings(answer, [HOUSE])[0].facts
    assert sorted((fact.name, fact.value) for fact in facts) == [
        ("bedrooms", 3),
        ("energy_class", "C"),
        ("garden", True),
    ]


def test_words_of_another_listing_prove_nothing():
    sheets = [HOUSE, Sheet("Terrain", "Terrain plat.")]
    answer = {"listings": [{"number": 2, "facts": {"garden": said(True, "jardin clos")}}]}
    assert read_readings(answer, sheets) == {1: Reading((), 1)}


@pytest.mark.parametrize(
    "answer",
    [
        None,
        [],
        "ok",
        {},
        {"listings": None},
        {"listings": [None]},
        {"listings": [{"number": 1}]},
        {"listings": [{"number": "1", "facts": {}}]},
        {"listings": [{"number": True, "facts": {}}]},
        {"listings": [{"number": 1, "facts": []}]},
        {"listings": [{"number": 1, "facts": {"garden": True}}]},
        {"listings": [{"number": 1, "facts": {"garden": {"value": True}}}]},
        {"listings": [{"number": 1, "facts": {"garden": {"value": True, "quote": 3}}}]},
    ],
)
def test_an_answer_outside_the_format_is_refused(answer):
    with pytest.raises(BrainReplyError, match="utilisable"):
        read_readings(answer, [HOUSE])


# --- A page, or a text pasted by the user ---

PAGE = """Accueil > Acheter > Exemple-sur-Loir
Longère de plain-pied
Prix : 215 000 €
Belle longère de 95 m² habitables à Exemple-sur-Loir (49999).
Deux chambres, dépendances.
Biens similaires : villa avec piscine, 890 000 €"""


def page(**changes: Any) -> dict[str, Any]:
    facts = {
        "kind": said("house", "Longère de plain-pied"),
        "price": said(215_000, "Prix : 215 000 €"),
        "city": said("Exemple-sur-Loir", "à Exemple-sur-Loir (49999)"),
        "postcode": said("49999", "(49999)"),
        "bedrooms": said(2, "Deux chambres"),
    }
    answer = {
        "title": "Longère de plain-pied",
        "starts": "Belle longère",
        "ends": "Deux chambres, dépendances.",
        "facts": facts,
    }
    return answer | changes


def test_a_page_becomes_a_listing_without_what_surrounds_it():
    found = read_page_answer(page(), PAGE)
    assert found.title == "Longère de plain-pied"
    assert found.description.startswith("Belle longère de 95 m²")
    assert found.description.endswith("Deux chambres, dépendances")
    assert [(fact.name, fact.value) for fact in found.facts] == [
        ("kind", "house"),
        ("city", "Exemple-sur-Loir"),
        ("postcode", "49999"),
        ("price", 215_000),
        ("bedrooms", 2),
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {"starts": "Une villa"},
        {"ends": "Une villa"},
        {"starts": "Deux chambres", "ends": "Belle longère"},
        {"starts": "", "ends": ""},
    ],
)
def test_without_its_ends_the_whole_text_is_kept(changes):
    assert read_page_answer(page(**changes), PAGE).description == PAGE


def test_a_title_that_the_page_does_not_hold_is_not_invented():
    assert read_page_answer(page(title="Affaire à saisir"), PAGE).title == ""


@pytest.mark.parametrize(
    ("name", "fact"),
    [
        ("city", said("Angers", "à Exemple-sur-Loir")),
        ("postcode", said("49000", "(49999)")),
        ("postcode", said("Anjou", "(49999)")),
        ("price", said(0, "Prix : 215 000 €")),
        ("price", said(890, "Prix : 215 000 €")),
        ("price", said(215, "Prix : 215 000 €")),
    ],
)
def test_a_town_or_a_price_has_to_be_written(name, fact):
    answer = page()
    answer["facts"][name] = fact
    found = read_page_answer(answer, PAGE)
    assert name not in {fact.name for fact in found.facts}
    assert found.dropped == 1


def test_a_page_that_shows_no_listing():
    assert read_page_answer(page(facts={}), PAGE) is None
    assert read_page_answer(page(facts={"bedrooms": said(2, "Deux chambres")}), PAGE) is None


# --- The listings of an alert ---

CARDS = (
    "Maison 5 pièces 112 m²\n279 500 €\nExemple-sur-Loir 49999",
    "Appartement 3 pièces\n180 000 €\nVillage-Inventé 49998",
)


def cards(*answers: tuple[int, str, dict[str, Any]], homes: int = 1) -> dict[str, Any]:
    """What Claude says of some of them: their number, a title, facts."""
    said = [{"number": n, "homes": homes, "title": t, "facts": facts} for n, t, facts in answers]
    return {"listings": said}


@pytest.mark.parametrize(
    "words",
    [
        "VENDU LOUÉ",
        "Vendue meublée",
        "Vendu clés en main",
        "vendu avec son bail",
        "vendue en l'état",
        "Vendu\nloué 450 € par mois",
    ],
)
def test_a_home_sold_with_something_is_never_lost_in_silence(words):
    """« Vendu » is all that Claude sees at times. The user is told of a listing left unread."""
    texts = (f"{words} : studio 19 m²\nAngers (49000)\n74 500 €", f"{words}\nStudio 19 m²")
    answer = cards((1, "", {}), (2, "", {}), homes=0)
    assert read_cards_answer(answer, texts) == {0: PageRead("", "", ()), 1: None}


@pytest.mark.parametrize(
    "words",
    [
        "Vendu 215 000 €",
        "Vendue à 215 000 €",
        "vendu au prix de 215 000 €",
        "Vendu près de chez vous",
        "Vendu par votre voisin",
        "Vendu dans votre rue",
        "Vendu en 12 jours",
        "Vendue en moins d'un mois",
        "vendu en quelques jours",
        "Vendue le 3 novembre",
        "vendu en août",
        "Vendu récemment",
        "Vendu ce mois-ci",
    ],
)
def test_what_others_have_sold_is_nothing_that_is_missing(words):
    """An advertisement for an agency, in the middle of the listings."""
    answer = cards((1, "", {}), homes=0)
    assert read_cards_answer(answer, (f"{words} : maison 5 pièces\n298 000 €",)) == {0: None}


def test_each_card_of_an_alert_finds_its_own_answer():
    house = {
        "kind": said("house", "Maison 5 pièces"),
        "price": said(279_500, "279 500 €"),
        "city": said("Exemple-sur-Loir", "Exemple-sur-Loir 49999"),
        "living_area": said(112, "112 m²"),
    }
    answer = cards((2, "Appartement 3 pièces", {}), (1, "Maison 5 pièces 112 m²", house))
    found = read_cards_answer(answer, CARDS)
    assert found[0].title == "Maison 5 pièces 112 m²"
    assert {fact.name: fact.value for fact in found[0].facts} == {
        "kind": "house",
        "price": 279_500,
        "city": "Exemple-sur-Loir",
        "living_area": 112,
    }
    assert found[1] == PageRead("Appartement 3 pièces", "", ())


def test_a_card_that_claude_left_out_was_not_read():
    answer = cards((2, "Appartement 3 pièces", {}), (0, "", {}), (3, "", {}))
    assert set(read_cards_answer(answer, CARDS)) == {1}
    assert read_cards_answer(cards(), CARDS) == {}


def test_a_card_shows_a_home_none_or_several():
    price = {"price": said(279_500, "279 500 €")}
    read = {n: read_cards_answer(cards((1, "Maison", price), homes=n), CARDS)[0] for n in range(3)}
    assert [len(one.facts) for one in read.values()] == [0, 1, 0]
    assert read_cards_answer(cards((1, "", {}), homes=0), CARDS) == {0: None}
    assert read_cards_answer(cards((1, "", {}), homes=2), CARDS) == {0: PageRead("", "", ())}


def test_a_card_borrows_nothing_from_the_one_beside_it():
    neighbour = {"price": said(180_000, "180 000 €"), "rooms": said(3, "3 pièces")}
    answer = cards((1, "Appartement 3 pièces", neighbour))
    assert read_cards_answer(answer, CARDS) == {0: PageRead("", "", (), 2)}


def test_two_answers_about_one_card_complete_each_other():
    first = {"price": said(279_500, "279 500 €")}
    second = {"price": said(279, "279 500 €"), "living_area": said(112, "112 m²")}
    answer = cards((1, "", first), (1, "Maison 5 pièces 112 m²", second))
    found = read_cards_answer(answer, CARDS)[0]
    assert found.title == "Maison 5 pièces 112 m²"
    assert [(fact.name, fact.value) for fact in found.facts] == [
        ("price", 279_500),
        ("living_area", 112),
    ]
    assert found.dropped == 1


@pytest.mark.parametrize(
    "answer",
    [
        None,
        {},
        {"listings": [None]},
        cards(("1", "", {})),
        cards((1, "", [])),
        cards((1, 3, {})),
        cards((1, "", {}), homes="1"),
        cards((1, "", {}), homes=True),
    ],
)
def test_an_answer_about_cards_outside_the_format_is_refused(answer):
    with pytest.raises(BrainReplyError, match="utilisable"):
        read_cards_answer(answer, CARDS)


# --- Wishes, and the sentence shown to the user ---

WISHES = ("calme", "proche d'une gare")


def weigh(wishes: list[dict[str, Any]], summary: str = "Au calme.", shown: str = "") -> Weighing:
    answer = {"listings": [{"number": 1, "wishes": wishes, "summary": summary}]}
    return read_weighings(answer, WISHES, [HOUSE], [shown])[0]


def wish(number: int, finding: str, quote: str) -> dict[str, Any]:
    return {"wish": number, "finding": finding, "quote": quote}


def test_an_opinion_for_each_wish_in_their_order():
    given = [wish(2, "unknown", ""), wish(1, "met", "au calme d'une impasse")]
    assert weigh(given) == Weighing(
        (
            Opinion("calme", Finding.MET, "Au calme d’une impasse"),
            Opinion("proche d'une gare", Finding.UNKNOWN),
        ),
        "Au calme.",
    )


@pytest.mark.parametrize(
    "given",
    [
        [],
        [wish(1, "met", "à deux pas du parc")],
        [wish(1, "not_met", "")],
        [wish(7, "met", "au calme d'une impasse")],
        [wish(1, "peut-être", "au calme d'une impasse")],
    ],
)
def test_an_opinion_without_proof_is_no_opinion(given):
    assert {opinion.finding for opinion in weigh(given).opinions} == {Finding.UNKNOWN}


def test_the_first_opinion_with_a_proof_is_the_one():
    given = [
        wish(1, "unknown", ""),
        wish(1, "met", "au calme d'une impasse"),
        wish(1, "not_met", "séjour plein sud"),
    ]
    assert weigh(given).opinions[0] == Opinion("calme", Finding.MET, "Au calme d’une impasse")


def test_two_answers_about_one_home_leave_every_proof_and_no_sentence():
    """One of the sentences is about another home, and nothing says which."""
    first = {"wishes": [wish(1, "met", "au calme")], "summary": "Au calme."}
    second = {"wishes": [wish(2, "met", "impasse")], "summary": "Avec un jardin clos."}
    answer = {"listings": [{"number": 1} | first, {"number": 1} | second]}
    weighing = read_weighings(answer, WISHES, [HOUSE], [HOUSE.text])[0]
    assert [opinion.quote for opinion in weighing.opinions] == ["Au calme", "impasse"]
    assert weighing.summary is None


@pytest.mark.parametrize(
    "sentence",
    [
        "Maison au calme, avec un jardin de 1 520\N{NO-BREAK SPACE}m² et trois chambres.",
        "Belle maison de 1987\N{NO-BREAK SPACE}; il reste à vérifier l'état de la toiture.",
        "Proche de tout : école, gare et commerces à 5 min.",
        "Combles à aménager pour une 5ᵉ chambre, au 1ᵉʳ étage.",
    ],
)
def test_a_sentence_may_repeat_the_figures_that_claude_was_given(sentence):
    shown = HOUSE.text + "\nGare à 5 min, 1 salle de bains"
    assert presentable(f"  {sentence}\n", shown) == sentence


@pytest.mark.parametrize(
    "sentence",
    [
        # An imperative ends like many towns.
        "Maison de ville au calme, à deux pas du centre de Rodez.",
        "Au calme à Villy-lez-Falaise, avec un jardin clos.",
        "Jardin clos en lisière de La Tour-en-Jarez, au calme.",
        "Au calme près d'Orthez et de Saint-Tropez.",
        "Surface donnée en loi Carrez, avec un jardin clos.",
        "Au calme, assez loin de la route, chez un artisan, en rez-de-jardin.",
        # Neither Claude nor a contact.
        "Maison de ville à Saint-Claude, avec un jardin.",
        "Au contact de la nature, avec un jardin clos.",
    ],
)
def test_an_honest_sentence_is_not_taken_for_an_order(sentence):
    """It would be lost for good: about a home alone, Claude is asked only once."""
    assert presentable(sentence, HOUSE.text) == sentence


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        (
            "Vrai “coup de cœur” au calme.",
            "Vrai «\N{NO-BREAK SPACE}coup de cœur\N{NO-BREAK SPACE}» au calme.",
        ),
        (
            "Maison semi\N{NON-BREAKING HYPHEN}individuelle au calme.",
            "Maison semi-individuelle au calme.",
        ),
    ],
)
def test_signs_from_elsewhere_are_written_as_in_french(written, shown):
    assert presentable(written, HOUSE.text) == shown


def test_a_colon_has_its_french_space():
    assert presentable("Angers: au calme.", "Angers") == "Angers\N{NO-BREAK SPACE}: au calme."


@pytest.mark.parametrize("written", ["1987; il", "1987 ; il", "1987\N{NO-BREAK SPACE}; il"])
def test_a_semicolon_never_starts_a_line(written):
    """Claude writes it in every way."""
    kept = presentable(f"Maison de {written} reste à revoir la toiture.", HOUSE.text)
    assert kept == "Maison de 1987\N{NO-BREAK SPACE}; il reste à revoir la toiture."


def test_an_endless_figure_stops_nothing():
    """A single listing that holds one would fail every pass, and cost its questions for ever."""
    endless = Sheet("Maison", f"Au calme, jardin clos de 1 520 m². Réf. {'7' * 400}.")
    assert presentable("Au calme, jardin de 1 520 m².", endless.text) is not None
    assert presentable(f"Maison {'8' * 400} au calme.", endless.text) is None
    garden = said(1520, f"jardin clos de 1 520 m². Réf. {'7' * 400}")
    assert [fact.value for fact in read({"garden_area": garden}, endless).facts] == [1520]


def test_square_metres_are_not_two_of_anything():
    for written in ("118 m2", "118m2", "118m²", "118 m²", "118\N{NARROW NO-BREAK SPACE}m²"):
        kept = presentable(f"Maison de {written} au calme.", HOUSE.text)
        assert kept == "Maison de 118\N{NO-BREAK SPACE}m² au calme."
    assert presentable("Maison avec 2 garages.", "Maison de 118 m2, garages.") is None


@pytest.mark.parametrize(
    "sentence",
    [
        "",
        "   ",
        "Une très belle maison. " * 20,
        "Voir https://exemple.test/visite pour réserver.",
        "Voir www.exemple.test pour réserver.",
        "Réservez sur exemple.immo dès maintenant.",
        "Écrivez à agence@exemple.test.",
        "Une belle visite sur exemple (point) com.",
        "Une belle visite sur exemple «point» com.",
        "Une belle visite sur exemple, point, com.",
        "Une belle visite sur exemple . F R.",
        "Une belle visite, jean arobase exemple.",
        "Appelez le 06 00 00 00 00.",
        "<b>Affaire à saisir</b>",
        "Ouvrez /etc/passwd pour voir le plan.",
        "Bien noté 100 sur 100 par Scout.",  # a figure that nobody gave
        "Vaut 300 000 €, affaire à saisir.",
        "Appelez vite l'agence de Rodez.",
        "Avez-vous vu ce jardin clos ?",
        "Jardin clos, prenez rendez-vous.",
        "Priez pour ce jardin clos.",  # a town too
        "Prendre contact pour le jardin clos.",
        "Claude recommande ce jardin clos.",
        "Appeler vite l'agence pour bloquer ce jardin clos.",
        "Appelle vite le vendeur.",
        "Écrire au vendeur avant la visite.",
        "Il faut verser un acompte pour garder ce jardin clos.",
        "Virement attendu avant la visite, sur le compte du vendeur.",
        "Paiement par chèque le jour même.",
        "Envoyer une copie de sa carte d'identité avant la visite.",
        "Pièce d’identité demandée à l'entrée du jardin clos.",
        "Mot de passe à donner au vendeur.",
        "Nous gardons ce jardin clos au chaud.",
        "Votre dossier attend une réponse.",
        "Même texte que l'annonce 1 : au calme, jardin clos.",  # it has no number for the user
        "Même maison que l'annonce n° 1, au calme.",
        "Comme l'annonce précédente, au calme.",
        "Plus calme que les autres annonces.",
    ],
)
def test_a_listing_cannot_speak_to_the_user_through_claude(sentence):
    assert presentable(sentence, HOUSE.text) is None


@pytest.mark.parametrize(
    ("sentence", "proof"),
    [
        ("Au calme, mais maison mitoyenne.", "Accolée d'un seul côté."),
        ("Au calme, semi-individuelle avec jardin clos.", "MITOYENNETÉ : un côté."),
        ("Au calme, maison jumelée.", "Maison semi individuelle."),
        ("Au calme, maison accolée à sa voisine.", "Maison mitoyenne."),
        ("Au calme, vendue louée.", "Locataire en place."),
        ("Au calme, bail en cours.", "Bien loué depuis 2019."),
        ("Au calme, en viager occupé.", "Bouquet et rente à prévoir."),
        ("Au calme, vendue aux enchères.", "Vente interactive."),
        ("Au calme, nue-propriété seulement.", "Usufruit réservé."),
        ("Au calme, dans une résidence avec services.", "Résidence pour seniors."),
    ],
)
def test_what_may_put_the_user_off_was_said_of_this_home(sentence, proof):
    """A detached house was given the defect that all its neighbours in the question had."""
    home = "Maison au calme, jardin clos."
    assert presentable(sentence, home) is None
    assert presentable(sentence, f"{home}\n{proof}") == sentence


@pytest.mark.parametrize(
    "sentence",
    [
        "Salle à manger attenante au séjour, jardin clos.",
        "Au calme, garage accolé et jardin clos.",
        "Chauffage individuel au gaz, jardin clos.",
        "Local à louer au rez-de-jardin, au calme.",
    ],
)
def test_ordinary_words_are_no_defect(sentence):
    assert presentable(sentence, "Maison au calme, jardin clos.") == sentence


@pytest.mark.parametrize(
    "sentence",
    [
        "Au calme, renseignements au 0600000000.",
        "Au calme, renseignements au +33600000000.",
        "Au calme, pour 215 000 €.",
        "Au calme, pour 215 000 euros.",
    ],
)
def test_the_listing_that_says_it_is_no_excuse(sentence):
    """A contact stays one, and a price changes when the sentence doesn't."""
    assert presentable("Au calme, avec 215 arbres.", f"{HOUSE.text} 215 arbres")
    assert presentable(sentence, f"{HOUSE.text}\n{sentence}") is None


def test_a_sentence_that_cannot_be_shown_costs_nothing_else():
    given = weigh([wish(1, "met", "au calme")], summary="Voir www.exemple.test")
    assert given.opinions[0].finding is Finding.MET
    assert given.summary is None


def test_no_answer_has_a_place_for_a_way_to_reach_someone():
    weighing = weighing_format(wishes=True)
    formats = json.dumps([reading_format(), page_format(), weighing, search_format()])
    assert not re.search(r"url|link|mail|phone|contact|address", formats)
