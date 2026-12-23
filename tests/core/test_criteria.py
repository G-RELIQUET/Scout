import json
from dataclasses import replace
from pathlib import Path

import pytest

from scout.core.criteria import (
    CRITERIA,
    Between,
    Commune,
    Communes,
    Criterion,
    FloorRange,
    FromFloor,
    Level,
    NoneOf,
    OneOf,
    Place,
    Present,
    Search,
    TravelMode,
    TravelTime,
    WantedOrRefused,
    Within,
    Words,
    WorstClass,
)
from scout.core.errors import CriteriaError
from scout.core.listing import LABELS, EnergyClass

DOCUMENT = Path(__file__).parents[2] / "docs" / "criteres.md"
REQUIRED, WISHED, IGNORED = Level.REQUIRED, Level.WISHED, Level.IGNORED
NANTES = Place("Nantes", 47.2184, -1.5536)

# The invented search shown at the end of docs/criteres.md.
EXAMPLE = Search(
    name="Maison près de Nantes",
    criteria=(
        Criterion("kind", REQUIRED, OneOf(frozenset({"house"}))),
        Criterion("radius", REQUIRED, Within(NANTES, 20)),
        Criterion("price", REQUIRED, Between(maximum=350_000)),
        Criterion("price_margin", REQUIRED, Between(maximum=5)),
        Criterion("bedrooms", REQUIRED, Between(minimum=3)),
        Criterion("garden", REQUIRED, Present(minimum=300)),
        Criterion("energy_class", WISHED, WorstClass(EnergyClass.D)),
        Criterion("parking", WISHED, Between(minimum=1)),
        Criterion("orientations", WISHED, OneOf(frozenset({"south"}))),
    ),
    wishes=("au calme", "pas de lotissement"),
)


def documented() -> list[tuple[str, str, str]]:
    """Section, criterion and setting of every row marked 1.0."""
    rows, section = [], ""
    for line in DOCUMENT.read_text(encoding="utf-8").splitlines():
        if line.startswith("### "):
            section = line.removeprefix("### ")
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 4 and cells[3].startswith("1.0"):
            rows.append((section, cells[0], cells[1]))
    return rows


def with_criterion(criterion: Criterion) -> Search:
    others = tuple(c for c in EXAMPLE.criteria if c.key != criterion.key)
    return replace(EXAMPLE, criteria=(*others, criterion))


def test_the_list_is_the_one_of_the_document():
    assert [(s.group, s.label) for s in CRITERIA.values()] == [row[:2] for row in documented()]
    assert len(CRITERIA) == 39


def test_every_choice_offered_is_in_the_document():
    settings = {label: setting.lower() for _, label, setting in documented()}
    for spec in CRITERIA.values():
        if spec.setting in (OneOf, NoneOf):
            assert spec.options
            for option in spec.options:
                assert LABELS[option] in settings[spec.label], (spec.key, option)


def test_the_example_can_run_and_survives_json():
    assert EXAMPLE.problems() == []
    assert Search.from_plain(json.loads(json.dumps(EXAMPLE.to_plain()))) == EXAMPLE


@pytest.mark.parametrize(
    ("key", "setting"),
    [
        ("cities", Communes((Commune("44109", "Nantes", "44000"),))),
        ("travel_time", TravelTime(NANTES, 20, TravelMode.WALK)),
        ("sale_forms", NoneOf(frozenset({"life_annuity", "auction"}))),
        ("living_area", Between(80, 140)),
        ("garden", Present()),
        ("pool", WantedOrRefused(wanted=False)),
        ("floor", FloorRange(maximum=3, not_ground_floor=True)),
        ("lift", FromFloor(2)),
        ("words", Words(forbidden=("lotissement",))),
    ],
)
def test_every_form_of_setting_survives_json(key, setting):
    search = with_criterion(Criterion(key, WISHED, setting, strict=True))
    assert search.problems() == []
    assert Search.from_plain(json.loads(json.dumps(search.to_plain()))) == search


@pytest.mark.parametrize("missing", ["kind", "radius", "price"])
def test_what_is_mandatory(missing):
    absent = replace(EXAMPLE, criteria=tuple(c for c in EXAMPLE.criteria if c.key != missing))
    assert len(absent.problems()) == 1
    wished = with_criterion(replace(EXAMPLE.get(missing), level=WISHED))
    assert len(wished.problems()) == 1


@pytest.mark.parametrize(
    ("key", "setting"),
    [
        ("price", Between(400_000, 350_000)),
        ("bedrooms", Between()),
        ("bedrooms", Between(minimum=-1)),
        ("price_margin", Between(minimum=5)),
        ("single_level", Present(minimum=3)),
        ("kind", OneOf(frozenset())),
        ("kind", OneOf(frozenset({"other"}))),
        ("kind", OneOf(frozenset({"castle"}))),
        ("cities", Communes(())),
        ("radius", Within(NANTES, 0)),
        ("travel_time", TravelTime(NANTES, 0)),
        ("floor", FloorRange()),
        ("floor", FloorRange(4, 2)),
        ("lift", FromFloor(-1)),
        ("words", Words()),
        ("pool", Present()),
    ],
)
def test_a_setting_that_makes_no_sense_is_reported_in_french(key, setting):
    problems = with_criterion(Criterion(key, REQUIRED, setting)).problems()
    assert [p for p in problems if p.startswith(f"« {CRITERIA[key].label} » : ")]


def test_an_ignored_criterion_may_stay_half_filled():
    assert with_criterion(Criterion("bedrooms", IGNORED, Between())).problems() == []


def test_the_same_criterion_twice_is_reported():
    twice = replace(EXAMPLE, criteria=EXAMPLE.criteria * 2)
    assert len(twice.problems()) == len(EXAMPLE.criteria)


@pytest.mark.parametrize(
    "broken",
    [
        None,
        [],
        {},
        {"name": "x"},
        {"name": 3, "criteria": []},
        {"name": "x", "criteria": [{"key": "castle", "level": "required", "setting": {}}]},
        {"name": "x", "criteria": [{"key": "price", "level": "required", "setting": 3}]},
        {"name": "x", "criteria": [{"key": "price", "level": "maybe", "setting": {}}]},
        {"name": "x", "criteria": [], "wishes": "calme"},
        {"name": "x", "criteria": [], "active": "oui"},
    ],
)
def test_an_unreadable_search_is_a_clear_error(broken):
    with pytest.raises(CriteriaError):
        Search.from_plain(broken)
