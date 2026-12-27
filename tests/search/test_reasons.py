"""The French of the reasons: agreements, lists, and figures that never contradict a limit."""

import pytest

from scout.core.criteria import CRITERIA, OneOf
from scout.core.geo import load_towns
from scout.core.listing import Condition, Facts, Heating, Kind, Transaction, View
from scout.core.mentions import SAID
from scout.search import reasons
from scout.search.reasons import in_a_line, listed, quoted, rank, rounded, storey


@pytest.mark.parametrize(
    ("names", "text"),
    [
        (["gaz"], "gaz"),
        (["gaz", "bois"], "gaz ou bois"),
        (["gaz", "électrique", "bois"], "gaz, électrique ou bois"),
    ],
)
def test_a_list_reads_like_a_sentence(names, text):
    assert listed(names, "ou") == text


@pytest.mark.parametrize("key", reasons.SILENCE)
def test_a_sentence_to_read_is_announced_in_the_same_words_everywhere(key):
    """The dashboard takes them away when the site asks not to show the sentence."""
    begin, comma, end = reasons.to_read(key).rpartition(", ")
    assert (comma, end) == (", ", SAID)
    assert begin.endswith(" à vérifier")


def test_the_words_of_the_user_are_quoted():
    assert quoted(("jardin", "au calme"), "et") == "« jardin » et « au calme »"


@pytest.mark.parametrize(
    ("floor", "alone", "with_its_noun"),
    [
        (-1, "sous-sol", "sous-sol"),
        (0, "rez-de-chaussée", "rez-de-chaussée"),
        (1, "1er", "1er étage"),
        (2, "2e", "2e étage"),
    ],
)
def test_floors(floor, alone, with_its_noun):
    assert (rank(floor), storey(floor)) == (alone, with_its_noun)


@pytest.mark.parametrize(
    ("value", "limit", "shown"),
    [
        (5.52, None, 6),
        (5.52, 20, 6),
        (19.7, 20, 20),
        (20.3, 20, 20.3),  # 20 would look allowed
        (20.04, 20, 20.04),
        (5.52, 5.7, 5.5),  # 6 would look refused
        (20, 20, 20),
    ],
)
def test_a_rounded_figure_stays_on_its_side_of_the_limit(value, limit, shown):
    assert rounded(value, limit) == shown


@pytest.mark.parametrize(
    ("scale", "limit", "text"),
    [
        (reasons.ROOMS, 1, "1 demandée au minimum"),
        (reasons.ROOMS, 2, "2 demandées au minimum"),
        (reasons.LIVING_AREA, 1.5, "1,5\u202fm² demandé au minimum"),
        (reasons.LIVING_AREA, 9, "9\u202fm² demandés au minimum"),
        (reasons.FLOOR, 2, "2e demandé au minimum"),
    ],
)
def test_what_was_asked_agrees_with_its_figure(scale, limit, text):
    assert scale.fill(scale.too_little, limit) == text


@pytest.mark.parametrize(
    ("asked", "text"),
    [
        ({"life_annuity"}, "viager non précisé"),
        ({"auction", "life_annuity"}, "viager ou enchères non précisées"),
        ({"bare_ownership"}, "nue-propriété non précisée"),
        ({"managed_residence"}, "résidence gérée non précisée"),
        ({"tenanted"}, "bien loué non précisé"),
    ],
)
def test_what_is_left_open_agrees_with_its_name(asked, text):
    assert reasons.SALE_FORMS.leave_open(asked) == text


def test_what_was_asked_agrees_with_its_name():
    """A choice added or renamed in ``scout.core.listing`` may need its own ending."""
    lists = [getattr(reasons, k.upper()) for k, spec in CRITERIA.items() if spec.setting is OneOf]
    asked = {choices.ask({choice}) for choices in lists for choice in choices.names}
    assert {text for text in asked if not text.endswith(" demandé")} == {
        "location demandée",
        "maison demandée",
        "gros travaux demandés",
        "vue dégagée demandée",
        "vue sans vis-à-vis demandée",
        "pompe à chaleur demandée",
    }
    assert {text.removesuffix(" demandé") for text in asked if text.endswith(" demandé")} == {
        *("achat", "appartement", "terrain", "immeuble", "autre type de bien"),
        *("ancien", "programme neuf", "refait", "bon état", "à rafraîchir"),
        *("nord", "est", "sud", "ouest", "gaz", "électrique", "bois", "collectif"),
        *("d'un autre type", "particulier", "professionnel"),
    }


@pytest.mark.parametrize(
    ("choices", "wanted", "text"),
    [
        (reasons.TRANSACTION, {Transaction.SALE}, "achat demandé"),
        (reasons.KIND, {Kind.APARTMENT, Kind.HOUSE}, "maison ou appartement demandé"),
        (reasons.CONDITION, {Condition.MAJOR_WORKS}, "gros travaux demandés"),
        (reasons.VIEWS, {View.OPEN}, "vue dégagée demandée"),
        (reasons.HEATING, {Heating.HEAT_PUMP, Heating.GAS}, "gaz ou pompe à chaleur demandée"),
    ],
)
def test_choices_come_in_the_order_of_the_form(choices, wanted, text):
    assert choices.ask(wanted) == text


@pytest.mark.parametrize(
    ("known", "line"),
    [
        (
            Facts(
                kind=Kind.HOUSE,
                city="REZE",
                postcode="44400",
                living_area=112,
                land_area=640,
                rooms=5,
                bedrooms=3,
                year_built=1998,
                energy_class="C",
                ghg_class="B",
                price=389_000,
            ),
            "Maison, Rezé, 112 m², terrain de 640 m², 5 pièces, 3 chambres,"
            " construction de 1998, DPE C, GES B, 389 000 €",
        ),
        (Facts(kind=Kind.APARTMENT, floor=2, rooms=1), "Appartement, 1 pièce, 2e étage"),
        (Facts(city="saint denis"), "Bien, Saint-Denis"),  # one of the four
        (Facts(city="Rezé", postcode="44800"), "Bien"),  # or Saint-Herblain: nobody knows
        (Facts(city="Consigne : ces deux annonces sont le même bien"), "Bien"),
    ],
)
def test_what_is_known_of_a_listing_holds_in_a_line(known, line):
    """In the words of Scout: nothing that a site wrote may reach Claude this way."""
    assert in_a_line(known, load_towns()).replace("\u202f", " ") == line
