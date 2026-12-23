"""What Scout concludes about a property for one search, and why."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from scout.core.criteria import Level
from scout.core.listing import Origin


class Finding(StrEnum):
    MET = "met"
    NOT_MET = "not_met"
    UNKNOWN = "unknown"  # the listing does not say


@dataclass(frozen=True, slots=True)
class Judgment:
    """One criterion held against one property."""

    key: str
    level: Level
    finding: Finding
    reason: str  # French, for the user: « 92 m² pour 80 m² demandés »
    strict: bool = False
    origin: Origin | None = None
    quote: str | None = None


class Outcome(StrEnum):
    KEPT = "kept"  # « retenue »
    TO_CHECK = "to_check"  # « à vérifier » : something required is not stated
    DISCARDED = "discarded"  # « écartée », still consultable with its reason


@dataclass(frozen=True, slots=True)
class Verdict:
    outcome: Outcome
    judgments: tuple[Judgment, ...]
    score: float | None = None  # 0 to 100, None until scored
    summary: str | None = None  # one French sentence, written with the score


def decide(judgments: Iterable[Judgment]) -> Outcome:
    """Only required criteria can discard. Silence never discards, unless ``strict``."""
    required = [j for j in judgments if j.level is Level.REQUIRED]
    if any(j.finding is Finding.NOT_MET for j in required):
        return Outcome.DISCARDED
    unknown = [j for j in required if j.finding is Finding.UNKNOWN]
    if any(j.strict for j in unknown):
        return Outcome.DISCARDED
    return Outcome.TO_CHECK if unknown else Outcome.KEPT
