"""What the public services say around a home, and what Scout has kept of it.

Each one is asked a question about a town, a place or the way to an address, never about the
user nor about their searches. The words of these questions belong to the module that asks:
``market.towns_to_ask``, ``risks.place_of``, ``travel.questions``.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

from scout.core.market import Sales
from scout.core.risks import Dangers
from scout.core.travel import Reach


class Service(StrEnum):
    """The user may turn each of them off. In the order of the page « Sources »."""

    TRIPS = "trips"
    SALES = "sales"
    RISKS = "risks"


@dataclass(frozen=True, slots=True, kw_only=True)
class Said:
    """The answer of a service to one question."""

    answer: Any = None  # JSON-ready. None: it has none, and ``problem`` says why
    dated: date | None = None  # the last day that it speaks of. None: the day it was given
    problem: str | None = None  # French, for this question alone: the service works

    def __post_init__(self) -> None:
        if (self.answer is None) is (self.problem is None):
            raise ValueError("an answer, or the reason why there is none")


@dataclass(frozen=True, slots=True, kw_only=True)
class Known:
    """What the services have said so far of the homes that are looked at. Without a line for
    a town, a place or a trip, nothing is known of it yet."""

    sales: Mapping[str, Sales] = field(default_factory=dict)  # by ``market.towns_to_ask``
    dangers: Mapping[str, Dangers] = field(default_factory=dict)  # by ``risks.place_of``
    reaches: Mapping[str, Reach] = field(default_factory=dict)  # by ``travel.address_of``
