import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

import pytest

from scout.core.codec import from_plain, to_plain


class Colour(StrEnum):
    RED = "red"
    BLUE = "blue"


@dataclass(frozen=True)
class Leaf:
    size: int
    colours: frozenset[Colour] | None = None


@dataclass(frozen=True)
class Tree:
    leaves: tuple[Leaf, ...]
    by_name: Mapping[str, Leaf]
    height: float = 1.5
    grown_at: datetime | None = None


def test_everything_survives_a_trip_through_json():
    tree = Tree(
        leaves=(Leaf(1, frozenset({Colour.RED, Colour.BLUE})), Leaf(2)),
        by_name={"first": Leaf(3, frozenset())},
        grown_at=datetime(2026, 12, 23, 9, 15, tzinfo=UTC),
    )
    text = json.dumps(to_plain(tree))
    assert '"colours": ["blue", "red"]' in text
    assert from_plain(Tree, json.loads(text)) == tree


def test_a_whole_number_written_with_a_decimal_point_is_still_whole():
    value = from_plain(int, 350000.0)
    assert (value, type(value)) == (350000, int)


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        (int, True),
        (int, 2.5),
        (int, "3"),
        (float, True),
        (float, "3"),
        (float, float("nan")),
        (bool, 1),
        (bool, "true"),
        (str, 3),
        (str, None),
        (Colour, "green"),
        (datetime, "2026-12-23T09:15:00"),
        (datetime, "hier"),
        (tuple[int, ...], "123"),
        (Mapping[str, int], [1]),
        (Leaf, {"size": 1, "color": "red"}),
        (Leaf, {}),
        (Leaf, [1]),
    ],
)
def test_a_wrong_type_is_refused(kind, value):
    with pytest.raises(ValueError):
        from_plain(kind, value)


def test_what_has_no_json_form_is_a_bug():
    with pytest.raises(TypeError):
        to_plain(object())
