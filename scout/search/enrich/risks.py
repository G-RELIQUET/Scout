"""The risks around a home: the report that Géorisques, a service of the State, gives of a place.

One request for each place: a point a hundred metres around the home, or its town when nothing
says where it is. The service sees neither the user nor the listing. Free, without a key.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import timedelta
from typing import Any, NamedTuple
from urllib.parse import urlencode

from scout.core.codec import to_plain
from scout.core.criteria import Trip
from scout.core.errors import SiteChangedError
from scout.core.french import bare
from scout.core.geo import Towns
from scout.core.listing import Facts, Risk
from scout.core.public import Said, Service
from scout.core.risks import Danger, Dangers, place_of
from scout.core.state import SourceInfo
from scout.search.enrich.base import CHANGED, Open, ask, one_by_one

_HOST = "www.georisques.gouv.fr"
_REPORT = f"https://{_HOST}/api/v1/resultats_rapport_risque"

# The names that the report gives to its risks, and those that a buyer knows them by.
_FLOODS = {"inondation": "inondation", "risqueCotier": "submersion marine"}
_CLAY, _POLLUTION = "retraitGonflementArgile", "pollutionSols"
_BY_TOWN = {"seisme": "séisme", "radon": "radon"}
"""Mapped town by town: what holds for the town holds for each of its homes."""
_ON_THE_SPOT = {
    "remonteeNappe": "remontée de nappe",
    "mouvementTerrain": "mouvements de terrain",
    "feuForet": "feu de forêt",
    "avalanche": "avalanche",
    "reculTraitCote": "recul du trait de côte",
    "cyclone": "vents violents",
    "eruptionVolcanique": "volcan",
    "risqueMinier": "anciennes mines",
    "ruptureBarrage": "rupture de barrage",
}
_NEARBY = {
    "nucleaire": "installation nucléaire",
    "icpe": "site industriel classé",
    "canalisationsMatieresDangereuses": "conduite de gaz ou de produits dangereux",
}

_THERE = re.compile(r"risque (?:existant|concerne)(?: .+)?")
_NOT_THERE = re.compile(r"risque (?:non (?:existant|concerne)|inexistant)")
_LOW = re.compile(r"(?:tres )?faible")
_LONGEST = 40  # letters of a level


class RiskReports:
    service = Service.RISKS
    sites = (
        SourceInfo(
            key=Service.RISKS,
            label="Risques (Géorisques)",
            home=f"https://{_HOST}",
            kinds=frozenset(),
        ),
    )
    lasts = timedelta(days=180)

    def questions(
        self, homes: Iterable[Facts], trips: Iterable[Trip], towns: Towns
    ) -> Iterable[str]:
        return (place for home in homes if (place := place_of(home, towns)) is not None)

    def together(self, about: Sequence[str], towns: Towns) -> Iterable[Sequence[str]]:
        return one_by_one(about, towns)

    async def answer(self, about: Sequence[str], site: Open, towns: Towns) -> Mapping[str, Said]:
        (place,) = about
        report = await ask(site(self.sites[0]), _address(place))
        return {place: Said(answer=to_plain(_read(report, whole_town=" " not in place)))}


def _address(place: str) -> str:
    """From « 47.218 -1.554 », or from the INSEE code of a town."""
    latitude, _, longitude = place.partition(" ")
    asked = {"latlon": f"{longitude},{latitude}"} if longitude else {"code_insee": place}
    return f"{_REPORT}?{urlencode(asked, safe=',')}"


class _Found(NamedTuple):
    """What the report says of one risk."""

    here: bool | None  # None: it can't say, or not at this address
    level: str = ""  # its own word: « important ». Empty: it has none
    in_town: bool = False  # somewhere in the town, and nobody knows where

    def named(self, name: str, known: str = "risque connu ici") -> Danger:
        """``known``: what is said of a risk that is there, without a level."""
        if self.in_town:
            words = f"risque {self.level} dans la commune" if self.level else "dans la commune"
        elif self.level:
            words = f"risque {self.level}"
        else:
            words = known if self.here else ""
        return Danger(name, words, self.here)

    @property
    def is_low(self) -> bool:
        return _LOW.fullmatch(bare(self.level)) is not None


def _read(report: object, *, whole_town: bool) -> Dangers:
    """A risk that the report leaves out is left out here too: nobody knows, and that is no « no ».

    Only the risks that a search may refuse are said to be absent. Of the others, those that are
    there: the user can open the whole report.
    """
    match report:
        case {"risquesNaturels": {**natural}, "risquesTechnologiques": {**technological}}:
            said = {**natural, **technological}
        case _:
            raise SiteChangedError(CHANGED)
    found = {
        key: _found(said[key], whole_town, by_town=key in _BY_TOWN)
        for key in (*_FLOODS, _CLAY, _POLLUTION, *_BY_TOWN, *_ON_THE_SPOT, *_NEARBY)
        if key in said
    }
    asked = dict(_asked(found))
    if not asked:
        raise SiteChangedError(CHANGED)
    around = {key: one for key, one in found.items() if one.here and not one.is_low}
    return Dangers(
        asked=asked,
        others=(
            *(
                around[key].named(name)
                for key, name in (_BY_TOWN | _ON_THE_SPOT).items()
                if key in around
            ),
            *(
                around[key].named(name, "à proximité")
                for key, name in _NEARBY.items()
                if key in around
            ),
        ),
        whole_town=whole_town,
        page=_page(report),
    )


def _asked(found: Mapping[str, _Found]) -> Iterable[tuple[Risk, Danger]]:
    """Those that a search may refuse. A doubt never sets a home aside: it is to be checked."""
    floods = [(found.get(key, _Found(None)), name) for key, name in _FLOODS.items()]
    if not found.keys().isdisjoint(_FLOODS):  # the sea is one too: the worst of the two
        flood, name = max(floods, key=lambda one: (one[0].here is not False, bool(one[0].here)))
        yield Risk.FLOOD, (flood._replace(here=None) if flood.is_low else flood).named(name)
    if clay := found.get(_CLAY):
        # The law asks for a study of the ground from the middle level on: below, it is no danger.
        yield Risk.CLAY, (clay._replace(here=False) if clay.is_low else clay).named("sols argileux")
    if sites := found.get(_POLLUTION):
        # The report looks for sites around, old garages included. It never says that the ground
        # of the home itself is polluted.
        name, words = "pollution des sols", "au moins un site recensé aux alentours"
        yield Risk.POLLUTION, Danger(name, words, None) if sites.here else sites.named(name)


def _found(said: Any, whole_town: bool, by_town: bool) -> _Found:
    match said:
        case {
            "present": bool(is_known),
            "libelleStatutCommune": str() | None as in_town,
            "libelleStatutAdresse": str() | None as at_address,
        }:
            pass
        case _:
            raise SiteChangedError(CHANGED)
    for status, holds in ((at_address, not whole_town), (in_town, by_town)):
        here, level = _status(status)
        if holds and here is not None:
            return _Found(here, level)
    there, level = _status(in_town)
    if there is False or not is_known:
        return _Found(False)
    return _Found(None, level, in_town=bool(there))


def _status(words: str | None) -> tuple[bool | None, str]:
    """« Risque Existant - important »: whether the risk is there, and its level. None for
    « Risque Inconnu », and for words that Scout has never met."""
    flat = bare(words or "")
    if _THERE.fullmatch(flat):
        return True, (words or "").partition(" - ")[2].strip().lower()[:_LONGEST]
    return (False if _NOT_THERE.fullmatch(flat) else None), ""


def _page(report: Any) -> str | None:
    """The same report, for a person to read: only on the site of the service."""
    match report:
        case {"url": str(url)} if url.startswith(f"https://{_HOST}/"):
            return url
    return None
