"""What Scout concludes about a property for one search, and why."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from scout.core.criteria import CRITERIA, Level
from scout.core.listing import Origin


class Finding(StrEnum):
    MET = "met"
    NOT_MET = "not_met"
    UNKNOWN = "unknown"  # the listing does not say


@dataclass(frozen=True, slots=True)
class Judgment:
    """One criterion, or one free wish, held against one property."""

    key: str  # of the criterion, or see ``wish_key``
    level: Level
    finding: Finding
    reason: str  # French, for the user: « 92 m² pour 80 m² demandés »
    strict: bool = False
    origin: Origin | None = None
    quote: str | None = None


_WISH = "wish:"


def wish_key(wish: str) -> str:
    """The ``key`` of the judgment on a free wish. It carries the wish: nothing else names it."""
    return _WISH + wish


def wish_of(key: str) -> str | None:
    """The free wish that a judgment speaks of. None for a criterion of the list."""
    return key.removeprefix(_WISH) if key.startswith(_WISH) else None


def shortcomings(judgments: Iterable[Judgment]) -> dict[str, str]:
    """The criteria that a home fails, by key, each with its reason, « » for none.

    It is all that Claude is told of these judgments: its sentence on the home stays true for
    as long as they are the same.

    - Only what is wished. A home that fails what is required is discarded, and Claude never
      hears of it.
    - No reason for the place nor for the budget: it would give away the address that the user
      searches around, and what they can pay.
    - Neither the age of the listing nor a drop of its price: the sentence would soon be false.
    - None of the free wishes: what is known of them comes from Claude.
    """
    failed = [one for one in judgments if one.key in CRITERIA and one.finding is Finding.NOT_MET]
    return {
        one.key: "" if CRITERIA[one.key].private else one.reason
        for one in failed
        if one.level is Level.WISHED and not CRITERIA[one.key].passing
    }


@dataclass(frozen=True, slots=True)
class Opinion:
    """What Claude makes of one free wish, for one listing. ``UNKNOWN``: it says nothing of it."""

    wish: str  # in the user's own words
    finding: Finding
    quote: str | None = None  # the words of the listing that prove it

    def __post_init__(self) -> None:
        if self.finding is not Finding.UNKNOWN and not (self.quote or "").strip():
            raise ValueError(f"{self.wish}: an opinion needs the words that prove it")


class Outcome(StrEnum):
    KEPT = "kept"  # « retenue »
    TO_CHECK = "to_check"  # « à vérifier » : something required is not stated
    DISCARDED = "discarded"  # « écartée », still consultable with its reason


@dataclass(frozen=True, slots=True)
class Verdict:
    outcome: Outcome
    judgments: tuple[Judgment, ...]
    score: float | None = None  # 0 to 100: how much of what is asked it meets
    summary: str | None = None  # one French sentence by Claude, once it has read the listing


def decide(judgments: Iterable[Judgment]) -> Outcome:
    """Only required criteria can discard. Silence never discards, unless ``strict``."""
    required = [j for j in judgments if j.level is Level.REQUIRED]
    if any(j.finding is Finding.NOT_MET for j in required):
        return Outcome.DISCARDED
    unknown = [j for j in required if j.finding is Finding.UNKNOWN]
    if any(j.strict for j in unknown):
        return Outcome.DISCARDED
    return Outcome.TO_CHECK if unknown else Outcome.KEPT
