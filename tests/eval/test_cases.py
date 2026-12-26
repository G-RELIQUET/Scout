"""The way Claude is marked has to be right before its mark means anything."""

import json

import pytest

from scout.brain.schemas import Reading
from scout.core.listing import Condition, Fact, Heating, Origin
from tests.eval.cases import Answer, Case, Mark, Tally, by_fact, compare, load, read_case, save

CASE = Case(
    id="exemple-1",
    title="Maison inventée",
    description="Maison refaite de 95,6 m², chauffage au gaz et poêle à bois, 3 chambres.",
    fields={"rooms": 5, "land_area": 400.0},
    says={
        "living_area": 95.6,
        "bedrooms": 3,
        "condition": Condition.RENOVATED,
        "heating": frozenset({Heating.GAS, Heating.WOOD}),
    },
    open=frozenset({"views"}),
    checked=True,
)


def read(**facts):
    return Reading(tuple(Fact(name, value, Origin.TEXT, "…") for name, value in facts.items()))


def marks(reading):
    return {answer.fact: answer.mark for answer in compare(CASE, reading)}


def test_each_fact_gets_one_mark():
    reading = read(living_area=95, bedrooms=4, heating=["gas", "wood"], pool=True)
    assert marks(reading) == {
        "living_area": Mark.RIGHT,  # without its decimals
        "bedrooms": Mark.WRONG,
        "condition": Mark.MISSED,
        "heating": Mark.RIGHT,
        "pool": Mark.INVENTED,
    }


def test_half_of_a_list_is_wrong():
    assert marks(read(heating=["gas"]))["heating"] is Mark.WRONG


def test_what_nobody_can_settle_is_not_counted():
    assert "views" not in marks(read(views=["open"]))


def test_what_the_page_already_gives_is_not_counted():
    assert "rooms" not in marks(read(rooms=6))


def test_a_mistake_can_be_looked_at():
    (wrong,) = [one for one in compare(CASE, read(bedrooms=4)) if one.mark is Mark.WRONG]
    assert wrong == Answer("exemple-1", "bedrooms", Mark.WRONG, 3, 4, "…")


def test_claude_is_shown_the_case_as_the_loop_does():
    assert CASE.sheet.known == {"rooms", "land_area"}


def tally(**counts):
    return Tally({Mark(name): count for name, count in counts.items()})


def test_what_is_left_out_is_no_mistake():
    counted = tally(right=19, wrong=1, missed=20)
    assert counted.right == 0.95
    assert counted.found == 19 / 40


def test_what_is_invented_is_one():
    assert tally(right=19, invented=1).right == 0.95


def test_a_few_facts_prove_little():
    few, many = tally(right=19, wrong=1), tally(right=190, wrong=10)
    assert few.right == many.right
    assert few.at_least == pytest.approx(0.764, abs=0.001)  # worked out by hand
    assert many.at_least == pytest.approx(0.910, abs=0.001)


def test_nothing_given_has_no_mark():
    nothing = tally(missed=3)
    assert (nothing.right, nothing.at_least, nothing.found) == (None, None, 0)
    assert Tally.of([]).found is None


def test_the_worst_facts_come_first():
    answers = compare(CASE, read(living_area=95, bedrooms=4, pool=True))
    names = list(by_fact(answers))
    assert names[:2] == ["bedrooms", "pool"]
    assert set(names) == {"bedrooms", "pool", "living_area", "condition", "heating"}


def test_a_case_comes_back_from_its_file_as_it_was(tmp_path):
    save(CASE, tmp_path)
    assert load(tmp_path) == [CASE]
    assert [file.name for file in tmp_path.iterdir()] == ["exemple-1.json"]


def test_a_case_without_a_set_is_no_trouble(tmp_path):
    assert load(tmp_path / "nowhere") == []


def test_a_case_never_leaves_its_folder(tmp_path):
    with pytest.raises(ValueError, match="not the name of a file"):
        save(Case(id="../ailleurs", title="", description=""), tmp_path)


@pytest.mark.parametrize(
    "change",
    [
        {"says": {"bedrooms": "trois"}},
        {"says": {"chambres": 3}},
        {"fields": {"heating": ["charbon"]}},
        {"checked": "oui"},
        {"autre": 1},
    ],
)
def test_a_wrong_value_is_refused(tmp_path, change):
    save(CASE, tmp_path)
    data = json.loads((tmp_path / "exemple-1.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        read_case(data | change)
