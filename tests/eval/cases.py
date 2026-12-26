"""Listings that a person has read, to tell how well Claude reads them.

They are real ones: they stay on the computer of whoever made the set, in a folder that git
ignores. ``sheet.py`` makes it and shows it, ``reading.py`` measures Claude on it.
"""

import json
import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from scout.brain.schemas import Reading, Sheet
from scout.core.codec import from_plain, to_plain
from scout.core.listing import fact_type

FOLDER = Path(__file__).parents[1] / "fixtures" / "private" / "eval"

Values = Mapping[str, Any]
"""Facts by name, each of the type that ``scout.core.listing.Facts`` gives it."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Case:
    id: str  # « iad-1234567 »: also the name of its file
    title: str
    description: str
    fields: Values = field(default_factory=dict)  # given by its page: Claude isn't asked for them
    says: Values = field(default_factory=dict)  # all the rest that its text says, read with care
    open: frozenset[str] = frozenset()  # two careful readers could differ: never counted
    checked: bool = False  # by a person, from the first word to the last

    @property
    def sheet(self) -> Sheet:
        """As the loop shows it to Claude."""
        return Sheet(self.title, self.description, frozenset(self.fields))


# --- Files --------------------------------------------------------------------------------


def load(folder: Path = FOLDER) -> list[Case]:
    """In the order of their names. Empty without a set: everyone makes their own."""
    return [_read(file) for file in sorted(folder.glob("*.json"))]


def save(case: Case, folder: Path = FOLDER) -> None:
    if not re.fullmatch(r"[\w-]+", case.id):
        raise ValueError(f"not the name of a file: {case.id!r}")
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(to_plain(case), ensure_ascii=False, indent=1)
    beside = folder / f"{case.id}.new"  # a computer that stops here leaves the old one whole
    beside.write_text(text, encoding="utf-8")
    beside.replace(folder / f"{case.id}.json")


def _read(file: Path) -> Case:
    try:
        return read_case(json.loads(file.read_text(encoding="utf-8")))
    except ValueError as error:
        raise ValueError(f"{file.name}: {error}") from error


def read_case(data: Any) -> Case:
    """From a file, or from the page of ``sheet.py``. Anything wrong is a ``ValueError``."""
    case = from_plain(Case, data)
    typed = {name: _typed(getattr(case, name)) for name in ("fields", "says")}
    return Case(
        id=case.id,
        title=case.title,
        description=case.description,
        open=case.open,
        checked=case.checked,
        **typed,
    )


def _typed(values: Values) -> Values:
    return {name: from_plain(fact_type(name), value) for name, value in values.items()}


# --- The count ----------------------------------------------------------------------------


class Mark(StrEnum):
    RIGHT = "right"
    WRONG = "wrong"  # its text says something else
    INVENTED = "invented"  # its text says nothing of it
    MISSED = "missed"  # its text says it, and Claude doesn't


@dataclass(frozen=True, slots=True)
class Answer:
    """What Claude said of one fact, or left out, against what the text says."""

    case: str
    fact: str
    mark: Mark
    expected: Any = None
    given: Any = None
    quote: str | None = None


def compare(case: Case, reading: Reading) -> list[Answer]:
    """One for each fact that either of them speaks of, but for the ``open`` ones. A doubt is
    no answer: the user is asked to check."""
    given = {fact.name: fact for fact in reading.facts if fact.name != "sale_unsure"}
    names = dict.fromkeys((*case.says, *given))  # each once, in this order
    answers = []
    for name in names:
        if name in case.open or name in case.fields:
            continue
        expected, fact = case.says.get(name), given.get(name)
        if fact is None:
            mark = Mark.MISSED
        elif expected is None:
            mark = Mark.INVENTED
        else:
            mark = Mark.RIGHT if _same(expected, fact.value) else Mark.WRONG
        found = (None, None) if fact is None else (fact.value, fact.quote)
        answers.append(Answer(case.id, name, mark, expected, *found))
    return answers


def _same(expected: Any, given: Any) -> bool:
    """An area may be given without its decimals."""
    if isinstance(expected, float) and isinstance(given, float):
        return abs(expected - given) < 1
    return expected == given


@dataclass(frozen=True, slots=True)
class Tally:
    """How many answers of each kind, over several listings."""

    counts: Mapping[Mark, float]  # shares of one, when a listing is read several times

    @classmethod
    def of(cls, answers: Iterable[Answer]) -> "Tally":
        return cls(Counter(answer.mark for answer in answers))

    @property
    def given(self) -> float:
        """What the user would see: a fact left out is « non précisé », never a mistake."""
        return sum(self.counts.get(mark, 0) for mark in (Mark.RIGHT, Mark.WRONG, Mark.INVENTED))

    @property
    def right(self) -> float | None:
        """The share of the facts given that are right: 95 % are wanted. None without any."""
        return self.counts.get(Mark.RIGHT, 0) / self.given if self.given else None

    @property
    def found(self) -> float | None:
        """The share of what the texts say that was found, and rightly read."""
        wanted = sum(self.counts.get(mark, 0) for mark in (Mark.RIGHT, Mark.WRONG, Mark.MISSED))
        return self.counts.get(Mark.RIGHT, 0) / wanted if wanted else None

    @property
    def at_least(self) -> float | None:
        """What ``right`` is worth on other listings, 95 times out of 100.

        The lower end of Wilson's interval: 19 facts right out of 20 prove much less than
        190 out of 200.
        """
        count, share, z = self.given, self.right, 1.96
        if share is None:
            return None
        middle = share + z * z / (2 * count)
        spread = z * math.sqrt(share * (1 - share) / count + z * z / (4 * count * count))
        return (middle - spread) / (1 + z * z / count)


def by_fact(answers: Sequence[Answer]) -> dict[str, Tally]:
    """The same count for each fact, the most often wrong first."""
    names = dict.fromkeys(answer.fact for answer in answers)
    tallies = {name: Tally.of(a for a in answers if a.fact == name) for name in names}

    def wrong(name: str) -> int:
        tally = tallies[name]
        return tally.given - tally.counts.get(Mark.RIGHT, 0)

    return dict(sorted(tallies.items(), key=lambda item: (-wrong(item[0]), item[0])))
