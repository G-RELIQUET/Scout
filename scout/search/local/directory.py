"""The agencies near a search, from the list that comes with Scout.

« agencies.csv » is made from OpenStreetMap (© its contributors, Open Database License) by
``tools/update_agencies.py``. It is read on the user's computer: where they look for a home is
told to nobody.
"""

import csv
from collections import defaultdict
from dataclasses import replace
from functools import cache
from itertools import groupby
from math import floor
from pathlib import Path

from scout.core.agency import Agency
from scout.core.geo import Towns, distance
from scout.core.scope import Scope

FILE = Path(__file__).with_name("agencies.csv")

MOST = 300
"""Agencies followed at once. The whole of a large département has about two hundred."""

AROUND = 15
"""Kilometres. How far an office may be from the centre of a town that a search looks at."""


_HEIGHT, _WIDTH = AROUND / 111, AROUND / 69
"""In degrees, a square that is at least ``AROUND`` wide everywhere in France."""


@cache
def load_agencies() -> tuple[Agency, ...]:
    """The whole list. Read once, then kept."""
    with FILE.open(encoding="utf-8", newline="") as file:
        rows = csv.reader((line for line in file if not line.startswith("#")), delimiter=";")
        next(rows)  # the names of the columns
        return tuple(  # one line per office, those of an agency together
            Agency(
                site=site,
                name=name,
                home=home,
                offices=tuple((float(lat), float(lon)) for *_, lat, lon in lines),
            )
            for (site, name, home), lines in groupby(rows, key=lambda row: tuple(row[:3]))
        )


def near(agencies: tuple[Agency, ...], scope: Scope, towns: Towns) -> tuple[Agency, ...]:
    """Those with an office at most ``AROUND`` km from a town of the scope, ``MOST`` at most.

    The nearest first: the distance of an agency is that of its nearest office to the nearest
    centre of a town. Two at the same distance come in the order of their ``site``. Each one
    has the town of that office. Less than a second for a whole region.
    """
    centres: dict[tuple[int, int], list[tuple[float, float]]] = defaultdict(list)
    for code in frozenset().union(*(zone.towns for zone in scope.zones)):
        if town := towns.get(code):
            row, column = floor(town.latitude / _HEIGHT), floor(town.longitude / _WIDTH)
            for square in ((row + i, column + j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
                centres[square].append((town.latitude, town.longitude))
    found = []
    for agency in agencies:
        distances = (
            (distance(*office, *centre), office)
            for office in agency.offices
            for centre in centres.get((floor(office[0] / _HEIGHT), floor(office[1] / _WIDTH)), ())
        )
        far, office = min(distances, default=(None, None))
        if far is not None and far <= AROUND:
            found.append((far, agency.site, agency, office))
    found.sort(key=lambda one: one[:2])
    return tuple(
        replace(agency, town=town.name if (town := towns.nearest(*office)) else None)
        for *_, agency, office in found[:MOST]
    )
