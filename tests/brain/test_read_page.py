"""Pages and pasted texts read by Claude. All are invented, and nobody asks Claude."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from scout.brain.prompts import instructions
from scout.brain.read_page import LONGEST, TASK, read_page
from scout.brain.schemas import PageRead, Reading, page_format
from scout.core.errors import BrainReplyError, BudgetReachedError, ClaudeSignedOutError
from tests.eval.cases import Tally, compare, load
from tests.fakes import FakeBrain

EXAMPLES = Path(__file__).parents[1] / "fixtures" / "read_page"

PAGE = """Accueil > Acheter
Longère de plain-pied
215 000 €
Belle longère de 95 m² habitables, avec deux chambres et un jardin arboré.
Biens similaires : villa avec piscine, 890 000 €"""
FOUND = {
    "title": "Longère de plain-pied",
    "starts": "Belle longère de 95 m²",
    "ends": "deux chambres et un jardin arboré.",
    "facts": {
        "kind": {"value": "house", "quote": "Longère"},
        "price": {"value": 215_000, "quote": "215 000 €"},
    },
}
NOTHING = {"title": "", "starts": "", "ends": "", "facts": {}}


def read(brain: FakeBrain, text: str) -> PageRead | None:
    return asyncio.run(read_page(brain, text, model="opus"))


def values(found: PageRead) -> dict[str, Any]:
    return {fact.name: fact.value for fact in found.facts}


def test_a_page_becomes_a_listing():
    brain = FakeBrain(FOUND)
    found = read(brain, f"\n \n{PAGE}\n")
    assert found.title == "Longère de plain-pied"
    assert found.description == PAGE.splitlines()[3].rstrip(".")
    assert values(found) == {"kind": "house", "price": 215_000}
    (asked,) = brain.asked
    assert (asked["task"], asked["model"], asked["effort"]) == (TASK, "opus", "low")
    # Nothing of the page in the instructions: they go on the command line.
    assert (asked["system"], asked["schema"]) == (instructions("read_page"), page_format())


def test_the_page_can_not_step_out_of_its_part():
    brain = FakeBrain(FOUND)
    read(brain, PAGE)
    first, *shown, last = brain.asked[0]["prompt"].splitlines()
    assert shown == PAGE.splitlines()
    assert first.startswith("=== Annonce 1 (")
    assert last == first.replace("Annonce", "Fin")


def test_claude_does_not_see_how_to_reach_the_seller():
    brain = FakeBrain(FOUND)
    found = read(brain, PAGE.replace("arboré.", "arboré. Jeanne, 06 00 00 00 00, j@exemple.test"))
    assert "Jeanne, " in brain.asked[0]["prompt"]
    for kept in (brain.asked[0]["prompt"], found.description):
        assert "06 00" not in kept and "exemple.test" not in kept


@pytest.mark.parametrize("text", ["", " \n\t ", "\N{NO-BREAK SPACE}\n"])
def test_without_a_text_claude_is_not_asked(text):
    brain = FakeBrain()
    assert read(brain, text) is None
    assert brain.asked == []


def test_a_page_that_shows_no_listing_or_several():
    brain = FakeBrain(NOTHING)
    assert read(brain, PAGE) is None
    assert len(brain.asked) == 1


def test_a_long_page_is_cut_for_claude_and_for_what_is_kept_of_it():
    beyond = {"pool": {"value": True, "quote": "villa voisine avec piscine"}}
    brain = FakeBrain(NOTHING | {"facts": FOUND["facts"] | beyond})
    found = read(brain, PAGE.ljust(LONGEST, ".") + " villa voisine avec piscine")
    assert "voisine" not in brain.asked[0]["prompt"]
    assert found.description == PAGE.ljust(LONGEST, ".")
    assert set(values(found)) == {"kind", "price"}
    assert found.dropped == 1


@pytest.mark.parametrize(
    "wrong", [None, "Une longère.", {}, FOUND | {"facts": None}, FOUND | {"title": None}]
)
def test_an_answer_outside_the_format_is_refused(wrong):
    with pytest.raises(BrainReplyError, match="utilisable"):
        read(FakeBrain(wrong, strict=False), PAGE)


@pytest.mark.parametrize("kind", [BudgetReachedError, ClaudeSignedOutError, BrainReplyError])
def test_what_keeps_claude_from_answering_is_for_the_caller(kind):
    trouble = kind("Claude ne répond pas.")
    with pytest.raises(kind) as raised:
        read(FakeBrain(trouble), PAGE)
    assert raised.value is trouble


def test_what_claude_really_answered_is_accepted():
    """Eight invented pages, and what Haiku said of them on 24 December 2026."""
    cases = {case.id: case for case in load(EXAMPLES)}
    recorded = (EXAMPLES / "answers" / "haiku.json").read_text(encoding="utf-8")
    marks, without, unproven = [], set(), {}
    for question in json.loads(recorded):
        (name,) = question["cases"]
        case = cases.pop(name)
        found = read(FakeBrain(question["answer"]), case.description)
        if found is None:
            without.add(name)
            continue
        assert found.title == case.title
        if found.dropped:
            unproven[name] = found.dropped
        assert found.description != case.description, "kept with its menus"
        marks += compare(case, Reading(found.facts))
    assert not cases, "an example without its answer"
    assert without == {"annonce-retiree", "article-de-magazine", "liste-de-resultats"}
    # Of a flat, that it is no detached house: nobody asks, and its words don't say so. Of the
    # other one, its rent: that is not what a home is sold for.
    assert unproven == {"appartement-dont-le-prix-a-baisse": 1, "appartement-a-louer": 1}
    assert Tally.of(marks).right > 0.95
    assert Tally.of(marks).found > 0.95


def test_a_fact_means_the_same_as_in_a_listing():
    """Two files explain it: one is soon forgotten when the other changes."""
    explained = instructions("read_listing")
    shared = explained[explained.index("Chaque fait a sa citation") :].splitlines()
    here = instructions("read_page").splitlines()
    assert len(shared) > 20
    assert [line for line in shared if line not in here] == []
