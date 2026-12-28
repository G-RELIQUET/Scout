"""The short labels that sites put beside a feature: « Individuel gaz », « Sud-Ouest », « RDC ».

The same words come back from one site to the next. Only for labels: a sentence has to be
understood (« gaz de ville dans la rue »), and that is Claude's work.
"""

import re
from collections.abc import Mapping
from typing import Any, TypeVar

from scout.core.french import bare
from scout.core.listing import Heating, Orientation
from scout.search.sources.text import number

T = TypeVar("T")

_HEATING = {
    Heating.HEAT_PUMP: r"pompes? a chaleur|heat pump|\bpac\b|aerothermi|geothermi|reversible",
    Heating.GAS: r"\bga[zs]\b",
    Heating.WOOD: r"\bbois\b|granule|pellet|\bpoele\b|\binsert\b|\bwood",
    Heating.COLLECTIVE: r"\bcollecti|\bcopropriete\b|reseau de chaleur|\burbain\b",
    Heating.OTHER: r"\bfioul\b|\bfuel\b|\bmazout\b|\boil\b|\bcharbon\b|\bsolaire\b|\bsolar\b",
    Heating.ELECTRIC: r"\belectri|\bconvecteur",
}
_POINTS = {
    Orientation.NORTH: ("nord", "north", "n"),
    Orientation.EAST: ("est", "east", "e"),
    Orientation.SOUTH: ("sud", "south", "s"),
    Orientation.WEST: ("ouest", "west", "o"),
}


def heating(*labels: Any) -> frozenset[Heating] | None:
    """« individuel gaz radiateur » is gas. None when no label names an energy: « radiateur ».

    A heat pump runs on electricity: sites that say both speak of the same heating.
    """
    text = " ; ".join(bare(label) for label in labels if isinstance(label, str))
    found = {kind for kind, words in _HEATING.items() if re.search(words, text)}
    if Heating.HEAT_PUMP in found:
        found.discard(Heating.ELECTRIC)
    return frozenset(found) or None


def orientations(*labels: Any) -> frozenset[Orientation] | None:
    """« Sud-Ouest » and « SO » are south and west. None when no label names one."""
    found = set()
    for label in labels:
        words = bare(label).split() if isinstance(label, str) else []
        if len(words) == 1 and re.fullmatch("[nseo]{2}", words[0]):
            words = list(words[0])
        found |= {point for point, names in _POINTS.items() if set(names) & set(words)}
    return frozenset(found) or None


def floor(label: Any) -> int | None:
    """« RDC » is 0, « 2ème étage » and « 2 / 5 » are 2. None for the rest."""
    if isinstance(label, int) and not isinstance(label, bool):
        return label
    text = bare(label) if isinstance(label, str) else ""
    if re.match(r"(rdc|rez de (chaussee|jardin))\b", text):
        return 0
    found = re.match(r"(?:etage )?(\d{1,2})(?= |$|er|e\b|eme|nd)", text)
    return int(found[1]) if found else None


def detached(label: Any) -> bool | None:
    """« Mitoyenne » and « semi-individuelle » share a wall, « non mitoyenne » doesn't."""
    text = bare(label) if isinstance(label, str) else ""
    if re.search(r"\b(?:semi individuel|jumel|(?<!non )mitoyen)", text):
        return False
    return True if re.search(r"\b(?:non mitoyen|individuel|independant)", text) else None


def ticked(boxes: Mapping[T, Any]) -> frozenset[T] | None:
    """The features whose box is ticked. None when none is: nobody may have filled them in."""
    return frozenset(name for name, value in boxes.items() if value is True) or None


def parking(*counts: Any) -> dict[str, Any]:
    """The facts on garages, parking spaces and boxes, from what the site says of each: how many,
    or True when it only says that there is one.

    « Garage : oui » may be a double one: a 1 would be a guess, and would keep the number that
    the description gives from being believed.
    """
    if any(count is True for count in counts):
        return {"parking": True}
    return {"parking_spaces": total(*counts)}


def total(*counts: Any) -> float | None:
    """How many in all: 1, « 2 » and « 3 places » make 6. None rather than 0: nobody may have
    filled them in."""
    return sum(number(count) or 0 for count in counts) or None
