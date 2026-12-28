"""The risks that the State knows of around a home, as Géorisques tells them.

Its report speaks of one place, or of a whole town when nothing says where the home is.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from scout.core.geo import Towns, blurred
from scout.core.listing import Facts, Risk


@dataclass(frozen=True, slots=True)
class Danger:
    """One risk, in one place."""

    name: str  # as a buyer calls it: « sols argileux »
    level: str  # in the words of the report, tidied: « risque important ». May be empty
    here: bool | None  # None: the report can't say, or speaks of the town only


@dataclass(frozen=True, slots=True, kw_only=True)
class Dangers:
    """What a report says. A risk that it does not speak of is not there: unknown is not « no »."""

    asked: Mapping[Risk, Danger]  # those that a search may refuse
    others: tuple[Danger, ...] = ()  # the others that are present: radon, earthquake
    whole_town: bool = False  # nothing says where the home is: this is about its town
    page: str | None = None  # the same report, for a person to read


def place_of(facts: Facts, towns: Towns) -> str | None:
    """Where to ask about: « 47.218 -1.554 », a hundred metres around the home, or the INSEE code
    of its town. None when even its town isn't sure.

    A position that its site blurs, or that is not in the town of the listing, says nothing of
    what is next to the home.
    """
    if facts.latitude is not None and facts.longitude is not None:
        spot = facts.latitude, facts.longitude
        if blurred(*spot) != spot:
            return f"{spot[0]:.3f} {spot[1]:.3f}"
    found = towns.of(facts)
    return towns.today(found[0]).insee if len(found) == 1 else None
