"""A sentence of the user turned into a search, for them to check before it is saved."""

import logging
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from scout.brain.calls import Asks
from scout.brain.prompts import instructions
from scout.brain.schemas import search_format
from scout.core.codec import from_plain
from scout.core.criteria import (
    CRITERIA,
    MINUTES,
    MOST_TRIPS,
    Commune,
    Communes,
    Criterion,
    Level,
    Place,
    Search,
    Setting,
    TravelMode,
    Trip,
    Within,
)
from scout.core.errors import BrainReplyError
from scout.core.french import bare, number
from scout.core.geo import Town, Towns
from scout.core.travel import BY

log = logging.getLogger(__name__)

TASK = "understand_search"  # its name in ``brain_calls``
LONGEST = 1_000  # characters of a sentence

_PATIENCE = 60.0  # seconds: someone is waiting in front of the page
_MOST_WISHES = 20  # as the form
_LONGEST_WISH = 300
_LONGEST_NAME = 40  # of a trip: « Travail »
_LONGEST_QUOTE = 120  # of words left aside: Claude may give the whole sentence back
_UNUSABLE = (
    "Claude n'a pas donné de réponse utilisable. Réessayez, ou remplissez le formulaire vous-même."
)


@dataclass(frozen=True, slots=True)
class Understood:
    """Nothing is saved: the form is filled, and the user has the last word."""

    search: Search  # without a name. ``problems()`` says what the sentence left out
    unclear: tuple[str, ...] = ()  # French, one for each thing left aside, and why


async def understand(brain: Asks, sentence: str, towns: Towns, *, model: str) -> Understood:
    """What this sentence asks for. Raises what ``Brain.ask`` raises, and ``BrainReplyError``
    for an answer outside the format.

    - Instructions: ``scout/prompts/understand_search.md``. Format: ``search_format``. The
      question is the sentence alone: the demonstration, which stands in for Claude, reads it.
    - Every setting is checked as the form does. One that can't be used is left out, and
      ``unclear`` says so.
    - Towns are looked up in ``towns``, never invented. Two of the same name, or none, is
      ``unclear``. So is the one that everyone thinks of, far larger than the others: it is
      chosen, and that is said. « 20 km autour d'Angers »: ``radius``, from the centre.
    - « À 30 minutes de mon travail à Angers »: a trip, from the centre of the town, since only
      the form can look an address up. ``unclear`` asks for it. The time is the closest one of
      ``MINUTES``. Without any, the trip is only shown.
    - A rental: Scout only looks for homes to buy, and ``unclear`` says so.
    - What no criterion says, « calme », « lumineux », becomes a free wish, in the words of
      the user.
    - Levels: what the sentence demands is ``REQUIRED``, what it hopes for (« si possible »,
      « idéalement ») is ``WISHED``. The kind, the place and the price are ``REQUIRED``
      unless it says otherwise.
    """
    answer = await brain.ask(
        TASK,
        sentence,
        system=instructions(TASK),
        schema=search_format(),
        model=model,
        seconds=_PATIENCE,
    )
    try:
        said = _parsed(answer)
    except ValueError as error:
        # Its kind and no more: its message may hold the words of the user.
        log.warning("%s: an answer outside the format, %s", TASK, type(error).__name__)
        raise BrainReplyError(_UNUSABLE) from None
    form = _Form(sentence, towns)
    for key in CRITERIA:  # in the order of the page
        if key in said.criteria:
            form.fill(key, said.criteria[key].level, said.criteria[key].setting)
    trips, wishes = form.trips(said.trips), form.wishes(said.wishes)
    form.leave(said.unclear)
    search = Search("", tuple(form.criteria), wishes, trips=trips)
    return Understood(search, tuple(form.unclear))


# --- The answer, with the types of Scout ---------------------------------------------------


@dataclass(frozen=True, slots=True)
class _TownNamed:
    name: str
    postcode: str = ""


@dataclass(frozen=True, slots=True)
class _TownsNamed:
    towns: tuple[_TownNamed, ...]


@dataclass(frozen=True, slots=True)
class _Circle:
    center: str
    kilometers: float


_ONLY_NAMED = {Communes: _TownsNamed, Within: _Circle}
"""The settings with a place in them: Claude names it, and Scout finds where it is."""


@dataclass(frozen=True, slots=True)
class _Trip:
    name: str  # « Travail »
    to: str  # its town, empty when the sentence doesn't say it
    by: TravelMode
    level: Level
    minutes: int | None = None


@dataclass(frozen=True, slots=True)
class _Asked:
    level: Level
    setting: Any


@dataclass(frozen=True, slots=True)
class _Answer:
    """``search_format``."""

    criteria: Mapping[str, _Asked]
    trips: tuple[_Trip, ...]
    wishes: tuple[str, ...]
    unclear: tuple[str, ...]


def _parsed(answer: Any) -> _Answer:
    """``ValueError`` when anything is outside the format."""
    said = from_plain(_Answer, answer)
    possible = search_format()["properties"]["criteria"]["properties"]
    criteria = {}
    for key, asked in said.criteria.items():
        if key not in possible or asked.level is Level.IGNORED:
            raise ValueError("not in the format")
        kind = CRITERIA[key].setting
        setting = from_plain(_ONLY_NAMED.get(kind, kind), asked.setting)
        criteria[key] = _Asked(asked.level, setting)
    if any(trip.level is Level.IGNORED for trip in said.trips):
        raise ValueError("not in the format")
    return _Answer(criteria, said.trips, said.wishes, said.unclear)


# --- The form ----------------------------------------------------------------------------------

_RENTAL = ("location", "a louer", "louer")  # the instructions ask for the first one
_FIGURE = re.compile(r"\d+(?:[.,]\d+)?")
_SIGNS = ' \n,;:.«»"“”'


class _Form:
    """Filled one criterion after the other. What can't be is said in ``unclear``."""

    def __init__(self, sentence: str, towns: Towns) -> None:
        self._sentence = sentence
        self._towns = towns
        self._filled: dict[str, Criterion] = {}
        self._quoted: list[str] = []
        self.unclear: list[str] = []

    @property
    def criteria(self) -> Iterable[Criterion]:
        return self._filled.values()

    def fill(self, key: str, level: Level, asked: Any) -> None:
        match asked:
            case _TownsNamed(towns=named):
                found = {}
                for one in named:
                    if town := self._town(one.name, one.postcode):
                        found[town.insee] = Commune(town.insee, town.name, self._postcode(town))
                if named and not found:
                    return  # said for each of them
                self._keep(key, level, Communes(tuple(found.values())))
            case _Circle(center=center, kilometers=kilometers):
                self._circle(level, center, kilometers)
            case _:
                self._keep(key, level, asked)

    def trips(self, said: Iterable[_Trip]) -> tuple[Trip, ...]:
        """Each has a name of its own, or the form would refuse them both."""
        kept: dict[str, Trip] = {}
        for asked in said:
            trip = self._trip(asked)
            if trip is None or trip in kept.values():
                continue
            if trip.name.casefold() in kept:
                trip = replace(trip, name=f"{trip.name}, {trip.to.label}")
            if len(kept) == MOST_TRIPS or trip.name.casefold() in kept:
                self._say(
                    trip.name, f"un formulaire garde {MOST_TRIPS} trajets différents au plus."
                )
                continue
            kept[trip.name.casefold()] = trip
        return tuple(kept.values())

    def wishes(self, said: Iterable[str]) -> tuple[str, ...]:
        """In the words of the user, each of them once."""
        kept: dict[str, str] = {}
        for wish in said:
            words = " ".join(wish.split()).strip(_SIGNS)[:_LONGEST_WISH].strip()
            if bare(words):
                kept.setdefault(bare(words), words)
        wishes = tuple(kept.values())
        for extra in wishes[_MOST_WISHES:]:
            self._say(extra, f"un formulaire garde {_MOST_WISHES} souhaits au plus.")
        return wishes[:_MOST_WISHES]

    def leave(self, quotes: Iterable[str]) -> None:
        """What Claude did not know where to put. Not twice what is said already."""
        for quote in quotes:
            words = bare(quote)
            if words in _RENTAL:
                why = "Scout ne cherche que des biens à acheter."
                self.unclear.insert(0, f"« Location » : {why}")  # first: it changes everything
            elif words and not any(words in said for said in self._quoted):
                self._say(quote, "aucun critère ne correspond.")

    def _keep(self, key: str, level: Level, setting: Setting) -> bool:
        """Whether the form accepts it: a minimum above the maximum is left out."""
        criterion = Criterion(key, level, setting)
        problem = _problem(criterion)
        if problem is None:
            self._filled[key] = criterion
        else:
            self.unclear.append(f"{problem} Réglez ce critère vous-même.")
        return problem is None

    def _circle(self, level: Level, center: str, kilometers: float) -> None:
        town = self._town(center, far=f"{number(kilometers)} km")
        if town is None or not self._keep("radius", level, Within(_center_of(town), kilometers)):
            return
        figures = {float(one.replace(",", ".")) for one in _FIGURE.findall(self._sentence)}
        if kilometers not in figures:  # « près de Nantes », « within 10 miles »
            said = f"Scout a mis {number(kilometers)} km autour, à changer si besoin."
            self._say(center, said)

    def _trip(self, asked: _Trip) -> Trip | None:
        """None once ``unclear`` says why there is none."""
        wanted = asked.minutes if asked.minutes and asked.minutes > 0 else None
        far = f"{wanted} min {BY[asked.by]}" if wanted else BY[asked.by]
        name = " ".join(asked.name.split()).strip(_SIGNS)[:_LONGEST_NAME].strip()
        if not bare(asked.to):
            self._say(f"{name or 'Trajet'}, {far}", "dites où c'est dans le formulaire.")
            return None
        town = self._town(asked.to, far=far)
        if town is None:
            return None
        name = name if bare(name) else town.name
        name = f"{name[0].upper()}{name[1:]}"
        minutes = wanted and min(MINUTES, key=lambda one: (abs(one - wanted), -one))
        why = "Scout a pris le centre de la commune. Donnez l'adresse exacte dans le formulaire."
        if minutes != wanted:
            why = f"Scout a mis {minutes} min, la durée la plus proche qu'il mesure. {why}"
        self._say(f"{name}, {far}", why)
        level = asked.level if minutes else Level.IGNORED
        return Trip(name, _center_of(town), asked.by, minutes, level)

    # --- Towns ---------------------------------------------------------------------------

    def _town(self, name: str, code: str = "", far: str = "") -> Town | None:
        """The one that these words mean. None once ``unclear`` says why there is none, with
        how ``far`` from it the user looks."""
        name, code = _name_and_code(name, code, self._sentence)
        meant = self._meant(name, code)
        if len(meant) == 1:
            return meant[0]
        if _is_the_known_one(name, meant):
            known = f"{meant[0].name} ({self._postcode(meant[0])})"
            self._say(name, f"Scout a choisi {known}, la plus peuplée. Changez-la si besoin.")
            return meant[0]
        if meant:
            some = ", ".join(f"{town.name} ({self._postcode(town)})" for town in meant[:3])
            more = "…" if len(meant) > 3 else "."
            why = f"plusieurs communes possibles, {some}{more} Choisissez-la dans le formulaire."
        elif code and self._towns.named(name):
            why = "ce nom et ce code ne vont pas ensemble. Choisissez la ville dans le formulaire."
        else:
            why = "Scout ne connaît aucune ville de ce nom. Choisissez le lieu dans le formulaire."
        self._say(", ".join(filter(None, (" ".join(filter(None, (name, code))), far))), why)
        return None

    def _meant(self, name: str, code: str) -> Sequence[Town]:
        """The largest first. Several when one can't be sure."""
        known = self._towns.named(name) if name else ()
        if len(code) == 5:
            mine = {town.insee for town in known}
            found = self._towns.named(name, code)
            # « Nantes 49000 » leads to Angers: a slip somewhere, and nobody knows where.
            return [t for t in found if not known or not mine.isdisjoint((t.insee, t.part_of))]
        if code:  # the number of a department
            known = [town for town in known if town.insee.startswith(code)]
        # Before a town that merged with another one, the one that still has this name.
        found = [town for town in known if not town.part_of] or list(known)
        if len(found) == 1 and not code:
            found += self._better_known(name, found[0])
        return sorted(found, key=lambda town: -town.population)

    def _better_known(self, name: str, town: Town) -> list[Town]:
        """« Aix » is a village, and what everyone calls Aix-en-Provence."""
        start = f"{bare(name)} "
        return [
            other
            for other in self._towns.suggest(name)
            if bare(other.name).startswith(start)
            and town.insee not in (other.insee, other.part_of)
            and other.population > 10 * town.population
        ]

    def _postcode(self, town: Town) -> str:
        whole = self._towns.get(town.part_of) if town.part_of else None
        postcodes = town.postcodes or (whole.postcodes if whole else ())
        return postcodes[0] if postcodes else ""

    def _say(self, words: str, why: str) -> None:
        words = " ".join(words.split()).strip(_SIGNS)
        self._quoted.append(bare(words))
        if len(words) > _LONGEST_QUOTE:
            words = f"{words[:_LONGEST_QUOTE].rstrip()}…"
        self.unclear.append(f"« {words} » : {why}")


def _is_the_known_one(name: str, towns: Sequence[Town]) -> bool:
    """« La Rochelle » has 80 000 inhabitants, or 35. Not for « Aix »: none of those that one
    thinks of has this very name."""
    if len({bare(town.name) for town in towns}) != 1 or bare(towns[0].name) != bare(name):
        return False
    first, second, *_ = towns  # the largest come first
    return first.population > 10 * max(second.population, 1)


def _center_of(town: Town) -> Place:
    return Place(town.name, town.latitude, town.longitude, town.insee)


def _problem(criterion: Criterion) -> str | None:
    """What the form would say of this setting, whatever else the search lacks."""
    start = f"« {criterion.spec.label} » : "
    found = (problem.text for problem in Search("", (criterion,)).problems())
    return next((text for text in found if text.startswith(start)), None)


_CODE_INSIDE = re.compile(r"\(?\b(\d{5})\b\)?|\((\d{2,3}|2[AB])\)", re.I)
_CODE = re.compile(r"\d{5}|\d{2,3}|2[AB]")  # a postcode, or the number of a department


def _name_and_code(name: str, code: str, sentence: str) -> tuple[str, str]:
    """« Nantes (44000) » in two parts. A code that the user did not write is no proof."""
    inside = _CODE_INSIDE.search(name)
    if inside:
        code = inside[1] or inside[2]
        name = f"{name[: inside.start()]} {name[inside.end() :]}"
    code = code.strip().upper()
    written = _CODE.fullmatch(code) and re.search(
        rf"(?<!\d){code[:2]}\s?{code[2:]}(?!\d)", sentence, re.I
    )
    return " ".join(name.split()).strip(_SIGNS), code if written else ""
