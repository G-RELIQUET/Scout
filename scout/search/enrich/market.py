"""What homes were sold for: « DVF », the sales that the State publishes twice a year.

The sheet of the dataset names its files, one a year. Another host reads them, and gives the
lines of a few towns at a time. Of a sale, Scout keeps the price and the living area: neither
the address, nor the plot. Free, without a key, for anyone.
"""

import csv
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise
from urllib.parse import quote, urlencode

from scout.core.criteria import Trip
from scout.core.errors import SiteChangedError
from scout.core.geo import Towns
from scout.core.listing import Facts, Kind
from scout.core.market import Sales, towns_to_ask
from scout.core.public import Said, Service
from scout.core.state import SourceInfo
from scout.search.enrich.base import CHANGED, Open, ask, read

SHEET = "https://www.data.gouv.fr/api/1/datasets/demandes-de-valeurs-foncieres-geolocalisees/"
_YEARS = 2
_PEOPLE = 200_000
"""In the towns of one request, unless a single one has more. The service refuses to give more
than 50,000 lines, some five times what the largest city sells in a year, and a refusal
stops everything for a day."""
_AT_ONCE = 50  # towns: all of them are in the address
_SOME_ARE_SOLD = 5_000
"""Where so many people live, homes are sold every month: no sale at all is a mistake."""

_KINDS = {"Maison": Kind.HOUSE, "Appartement": Kind.APARTMENT}
_SHOP = "Local industriel. commercial ou assimilé"
_HOME = ("code_commune", "id_parcelle", "type_local", "surface_reelle_bati")
_HOME += ("nombre_pieces_principales",)
_COLUMNS = ("id_mutation", "valeur_fonciere", *_HOME)
_LEAST_PRICE, _LEAST_AREA = 1_000, 9  # a sale for one euro, a cellar: no price of a home


class PastSales:
    service = Service.SALES
    sites = (
        SourceInfo(
            key=Service.SALES,
            label="Ventes passées (DVF)",
            home="https://tabular-api.data.gouv.fr",
            kinds=frozenset(),
        ),
        SourceInfo(
            key="sales-files",
            label="Ventes passées (data.gouv.fr)",
            home="https://www.data.gouv.fr",
            kinds=frozenset(),
        ),
    )
    lasts = timedelta(days=30)

    def questions(
        self, homes: Iterable[Facts], trips: Iterable[Trip], towns: Towns
    ) -> Iterable[str]:
        return (code for home in homes for code in sorted(towns_to_ask(home, towns)))

    def together(self, about: Sequence[str], towns: Towns) -> Iterable[Sequence[str]]:
        some, people = [], 0
        for code in about:
            size = _people([code], towns)
            if some and (people + size > _PEOPLE or len(some) == _AT_ONCE):
                yield some
                some, people = [], 0
            some.append(code)
            people += size
        if some:
            yield some

    async def answer(self, about: Sequence[str], site: Open, towns: Towns) -> Mapping[str, Said]:
        lines, sheet = site(self.sites[0]), site(self.sites[1])
        # Read again each time: the names of the files change with every delivery.
        since, until, files = _latest(await ask(sheet, SHEET))
        found: dict[str, dict[Kind, list[tuple[int, int]]]] = {
            code: {kind: [] for kind in _KINDS.values()} for code in about
        }
        for file in files:
            for code, kind, price, area in _sales(await read(lines, _address(file, since, about))):
                if code in found:
                    found[code][kind].append((price, area))
        if _people(about, towns) >= _SOME_ARE_SOLD and not any(
            sold for kinds in found.values() for sold in kinds.values()
        ):
            raise SiteChangedError(CHANGED)
        return {
            code: Said(
                answer=Sales(since, until, {k: tuple(v) for k, v in kinds.items()}).to_plain(),
                dated=until,
            )
            for code, kinds in found.items()
        }


@dataclass(frozen=True, slots=True)
class _File:
    id: str
    since: date
    until: date


def _people(codes: Iterable[str], towns: Towns) -> int:
    return sum(town.population for code in codes if (town := towns.get(code)))


def _latest(sheet: object) -> tuple[date, date, list[_File]]:
    """The last two years of sales: their first day, their last day, and the files that hold
    them. One of them lacks, or has another name: the sales would be those of another time."""
    match sheet:
        case {"resources": [*resources]}:
            files = sorted(filter(None, map(_file, resources)), key=lambda one: one.since)
        case _:
            files = []
    if not files:
        raise SiteChangedError(CHANGED)
    until = files[-1].until
    since = until.replace(year=until.year - _YEARS) + timedelta(days=1)
    files = [one for one in files if one.until >= since]
    follow = all(one.until + timedelta(days=1) == then.since for one, then in pairwise(files))
    if files[0].since > since or not follow:
        raise SiteChangedError(CHANGED)
    return since, until, files


_NAME = re.compile(r"DVF (\d{4})(?: \((1er|2nd|2e|2ème) semestre\))?")


def _file(resource: object) -> _File | None:
    """« DVF 2025 », « DVF 2026 (1er semestre) ». Neither the documentation, nor the file that
    holds them all: it answers ten times slower."""
    match resource:
        case {"id": str(key), "title": str(title), "type": "main"}:
            name = _NAME.fullmatch(title.strip())
        case _:
            name = None
    if name is None:
        return None
    year, half = int(name[1]), name[2]
    return _File(
        id=key,
        since=date(year, 1 if half in (None, "1er") else 7, 1),
        until=date(year, 6, 30) if half == "1er" else date(year, 12, 31),
    )


def _address(file: _File, since: date, codes: Sequence[str]) -> str:
    asked = {
        "code_commune__in": ",".join(codes),
        "nature_mutation__exact": "Vente",
        "type_local__in": ",".join((*_KINDS, _SHOP)),
        "date_mutation__greater": since.isoformat(),
        "columns": ",".join(_COLUMNS),
    }
    query = urlencode(asked, safe=",", quote_via=quote)
    key = quote(file.id, safe="")
    return f"https://tabular-api.data.gouv.fr/api/resources/{key}/data/csv/?{query}"


def _sales(text: str) -> Iterator[tuple[str, Kind, int, int]]:
    """The town, the kind, the price and the living area of each home that was sold alone.

    A sale has one line for each plot and each kind of land, and its price is on all of them:
    with a second home, or a shop, nobody knows what each was worth.
    """
    lines = csv.DictReader(text.splitlines())
    if not set(_COLUMNS) <= set(lines.fieldnames or ()):
        raise SiteChangedError(CHANGED)
    sales: dict[str, set[tuple[str, ...]]] = defaultdict(set)
    prices: dict[str, str] = {}
    for line in lines:
        home = tuple(line[name] for name in _HOME)
        if None in home:  # a line cut short
            raise SiteChangedError(CHANGED)
        sales[line["id_mutation"]].add(home)
        prices[line["id_mutation"]] = line["valeur_fonciere"]
    for sale, homes in sales.items():
        ((code, _, kind, area, _), *others) = homes
        if others or kind not in _KINDS:
            continue
        price, size = _whole(prices[sale]), _whole(area)
        if price >= _LEAST_PRICE and size >= _LEAST_AREA:
            yield code, _KINDS[kind], price, size


def _whole(written: str | None) -> int:
    """« 279500.0 ». 0 when it says nothing."""
    try:
        return round(float(written or 0))
    except (ValueError, OverflowError) as error:
        raise SiteChangedError(CHANGED) from error
