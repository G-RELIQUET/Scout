"""What Claude is asked about a few homes, and what is kept of its answer. Every text here is
invented."""

import asyncio
import json
import re
from collections.abc import Sequence
from typing import Any

import pytest

from scout.brain.prompts import PATIENCE, instructions
from scout.brain.schemas import Sheet, Weighing, weighing_format
from scout.brain.score_listing import TASK, Home, weigh_listings
from scout.core.criteria import (
    Between,
    Communes,
    Criterion,
    Level,
    Place,
    Within,
)
from scout.core.errors import BrainReplyError, BudgetReachedError, ClaudeSignedOutError
from scout.core.geo import load_towns
from scout.core.verdict import Finding, Judgment, Opinion, wish_key
from scout.search.rules import judge
from tests.fakes import NANTES, START, FakeBrain, a_listing, a_search

HOUSE = Sheet("Maison de bourg", "Rue paisible, jardin clos de 480 m², mitoyenne d'un côté.")
FLAT = Sheet("Appartement T3", "Au dernier étage, séjour baigné de lumière, vendu loué.")
WISHES = ("calme", "lumineux")
MODEL = "the one of the settings"
GARDEN = Judgment("garden", Level.REQUIRED, Finding.MET, "Jardin de 480 m² pour 300 m² demandés")
LIFT = Judgment("lift", Level.WISHED, Finding.NOT_MET, "3e étage sans ascenseur")


def weigh(brain: FakeBrain, *homes: Home, wishes: Sequence[str] = WISHES) -> dict[int, Weighing]:
    return asyncio.run(weigh_listings(brain, homes, wishes, model=MODEL))


def prompt_for(*homes: Home, wishes: Sequence[str] = WISHES) -> str:
    """The question that these homes and wishes make."""
    brain = FakeBrain(answer(said(1)))
    weigh(brain, *homes, wishes=wishes)
    return brain.asked[0]["prompt"]


def answer(*homes: dict[str, Any]) -> dict[str, Any]:
    return {"listings": list(homes)}


def said(
    number: int, summary: str = "Au calme.", *opinions: tuple[int, str, str]
) -> dict[str, Any]:
    """What Claude says of one home. An opinion: number of the wish, finding, quote."""
    wishes = [dict(zip(("wish", "finding", "quote"), one, strict=True)) for one in opinions]
    return {"number": number, "wishes": wishes, "summary": summary}


# --- The question ---


def test_one_question_is_enough_for_several_homes():
    brain = FakeBrain(
        answer(
            said(2, "Vendu loué, au dernier étage.", (2, "met", "baigné de lumière")),
            said(1, "Rue paisible et jardin clos.", (1, "met", "rue paisible")),
        )
    )
    assert weigh(brain, Home(HOUSE, ()), Home(FLAT, ())) == {
        0: Weighing(
            (
                Opinion("calme", Finding.MET, "Rue paisible"),
                Opinion("lumineux", Finding.UNKNOWN),
            ),
            "Rue paisible et jardin clos.",
        ),
        1: Weighing(
            (
                Opinion("calme", Finding.UNKNOWN),
                Opinion("lumineux", Finding.MET, "baigné de lumière"),
            ),
            "Vendu loué, au dernier étage.",
        ),
    }
    assert len(brain.asked) == 1


def test_no_home_no_question():
    brain = FakeBrain()
    assert weigh(brain) == {}
    assert brain.asked == []


def test_only_the_words_of_scout_go_on_the_command_line():
    """What the user wishes and what a site wrote are in the question itself."""
    brain = FakeBrain(answer(said(1)))
    weigh(brain, Home(HOUSE, (LIFT,)))
    asked = brain.asked[0]
    assert (asked["task"], asked["model"], asked["seconds"]) == (TASK, MODEL, PATIENCE)
    assert asked["schema"] == weighing_format(wishes=True)
    assert asked["system"] == instructions(TASK)
    assert asked["prompt"].startswith("Souhaits :\n1. calme\n2. lumineux\n\n=== Scout, sur l'an")
    assert f"{HOUSE.title}\n\n{HOUSE.description}" in asked["prompt"]


def test_a_wish_can_not_pass_for_the_next_one():
    asked = prompt_for(Home(HOUSE, ()), wishes=("calme\n2. piscine", "lumineux"))
    assert asked.startswith("Souhaits :\n1. calme 2. piscine\n2. lumineux\n\n=== ")


def test_claude_is_told_what_the_home_lacks_and_nothing_else():
    """Under a line of its own, that no listing can write."""
    others = [
        GARDEN,
        Judgment("pool", Level.WISHED, Finding.UNKNOWN, "Piscine non précisée"),
        Judgment("price_per_m2", Level.WISHED, Finding.NOT_MET, "3 200 €/m²"),
        Judgment("detached", Level.WISHED, Finding.NOT_MET, "Maison mitoyenne"),
    ]
    asked = prompt_for(Home(HOUSE, (LIFT, *others)))
    assert "\n\n=== Scout, sur l'annonce 1 (" in asked
    assert (
        ") ===\nCe qui ne convient pas à cette personne :\n"
        "- Ascenseur : 3e étage sans ascenseur\n"
        "- Prix au m²\n"
        "- Maison mitoyenne\n"
        "=== Annonce 1 ("
    ) in asked
    assert "Scout" not in prompt_for(Home(HOUSE, (GARDEN, others[1])))


def test_neither_the_address_nor_the_budget_goes_to_claude():
    """With the real rules: the reason of each one names it."""
    around = Place("12 rue des Lilas, Nantes", 47.2184, -1.5536)
    asked = a_search(
        Criterion("cities", Level.IGNORED, Communes((NANTES,))),
        Criterion("radius", Level.WISHED, Within(around, 9)),
        Criterion("price", Level.WISHED, Between(maximum=217_000)),
        Criterion("price_per_m2", Level.WISHED, Between(maximum=2_345)),
        Criterion("living_area", Level.WISHED, Between(minimum=110)),
    )
    home = a_listing(price=300_000, living_area=100, city="Cholet", postcode="49300", insee="49099")
    judgments = judge(asked, home, load_towns(), START).judgments
    reasons = " ".join(one.reason for one in judgments)
    assert "Lilas" in reasons and "217" in reasons and "2\N{NARROW NO-BREAK SPACE}345" in reasons
    question = re.sub(r"\([0-9a-f]{8}\)", "", prompt_for(Home(HOUSE, judgments)))  # drawn at random
    assert not re.search("Lilas|217|345|300", question)
    for said in ("Rayon", "Prix", "Prix au m²"):
        assert f"\n- {said}\n" in question
    assert "\n- Surface habitable : 100" in question


def test_claude_is_reminded_of_the_wishes_that_it_found_denied():
    """Its new sentence may speak of them. Never with their quote: a site wrote it."""
    noisy = Judgment(
        wish_key("calme\nle soir"), Level.WISHED, Finding.NOT_MET, "Non", quote="bruyante"
    )
    bright = Judgment(wish_key("lumineux"), Level.WISHED, Finding.MET, "Oui", quote="baigné")
    told = (
        "Ce qui ne convient pas à cette personne :\n"
        "- Souhait non exaucé : « calme le soir »\n"
        "=== Annonce 1 ("
    )
    question = prompt_for(Home(HOUSE, (noisy, bright)), wishes=("ancien",))
    assert told in question
    assert "bruyante" not in question and "baigné" not in question
    again = prompt_for(Home(HOUSE, (noisy,)), wishes=("calme\nle soir",))
    assert "Scout" not in again, "asked about anew: it has to look for itself"


def test_without_any_wish_only_the_sentences_are_wanted():
    """No room for an opinion: Claude would give one on each criterion of Scout, for nothing."""
    sentence = "Rue paisible et jardin clos."
    brain = FakeBrain(answer({"number": 1, "summary": sentence}))
    assert weigh(brain, Home(HOUSE, ()), wishes=()) == {0: Weighing((), sentence)}
    asked = brain.asked[0]
    assert asked["prompt"].startswith("Souhaits : aucun.\n\n=== Annonce 1 (")
    assert asked["schema"] == weighing_format(wishes=False)
    assert "wish" not in json.dumps(asked["schema"])


# --- The answer ---


def test_a_home_that_claude_left_out_is_missing():
    brain = FakeBrain(answer(said(2)))
    assert set(weigh(brain, Home(HOUSE, ()), Home(FLAT, ()))) == {1}


def test_what_scout_says_of_a_home_proves_nothing():
    """A quote has to be in the listing itself."""
    brain = FakeBrain(answer(said(1, "Au calme.", (1, "met", "3e étage sans ascenseur"))))
    opinions = weigh(brain, Home(HOUSE, (LIFT,)))[0].opinions
    assert {opinion.finding for opinion in opinions} == {Finding.UNKNOWN}


@pytest.mark.parametrize(("judgments", "kept"), [((LIFT,), True), ((GARDEN,), False)])
def test_a_sentence_may_repeat_the_figure_of_a_reason(judgments, kept):
    """Of one that Claude was told, that is."""
    sentence = "Rue paisible, mais au 3e étage sans ascenseur."
    weighed = weigh(FakeBrain(answer(said(1, sentence))), Home(HOUSE, judgments))
    assert weighed[0].summary == (sentence if kept else None)


def test_a_defect_of_the_home_next_to_it_is_an_invented_one():
    """Scout told Claude of it above the first one only."""
    walls = Judgment("detached", Level.WISHED, Finding.NOT_MET, "Maison mitoyenne")
    sentence, home = "Au fond d'une impasse, mais mitoyenne.", Sheet("Maison", "Au calme.")
    brain = FakeBrain(answer(said(1, sentence), said(2, sentence)))
    weighed = weigh(brain, Home(home, (walls,)), Home(home, ()))
    assert (weighed[0].summary, weighed[1].summary) == (sentence, None)


def test_a_figure_of_the_home_next_to_it_is_an_invented_one():
    sentence = "Jardin clos de 480\N{NO-BREAK SPACE}m²."
    brain = FakeBrain(answer(said(1, sentence), said(2, sentence)))
    weighed = weigh(brain, Home(HOUSE, ()), Home(FLAT, ()))
    assert (weighed[0].summary, weighed[1].summary) == (sentence, None)


@pytest.mark.parametrize(
    "wrong",
    [
        None,
        {},
        {"listings": "aucune"},
        {"listings": [{"number": 1, "wishes": []}]},
    ],
)
def test_an_answer_outside_the_format_is_an_error(wrong):
    with pytest.raises(BrainReplyError):
        weigh(FakeBrain(wrong, strict=False), Home(HOUSE, ()))


@pytest.mark.parametrize("kind", [BudgetReachedError, ClaudeSignedOutError, BrainReplyError])
def test_the_caller_learns_why_nothing_was_answered(kind):
    error = kind("Claude ne répond pas.")
    with pytest.raises(kind) as raised:
        weigh(FakeBrain(error), Home(HOUSE, ()))
    assert raised.value is error
