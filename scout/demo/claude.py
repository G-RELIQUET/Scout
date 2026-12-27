"""What stands in for Claude in the demonstration. Nothing leaves this computer.

It only knows the sentences that ``homes.py`` makes up, and the simplest words of a user who
says what they look for. Its answers have the shape of the real ones: facts and opinions with
the words that prove them, one sentence, a form to check.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from scout.brain import (
    compare_listings,
    read_alert,
    read_listing,
    read_page,
    score_listing,
    understand_search,
)
from scout.brain.compare_listings import Pair
from scout.brain.schemas import PageRead, Reading, Sheet, Weighing
from scout.brain.score_listing import Home
from scout.core.clock import Clock
from scout.core.criteria import Level
from scout.core.errors import BrainError
from scout.core.french import bare
from scout.core.listing import Condition, Fact, Kind, Origin
from scout.core.pairs import Comparison, Likeness
from scout.core.settings import ClaudeSettings
from scout.core.state import BrainCall
from scout.core.verdict import Finding, Opinion
from scout.search.reasons import listed
from scout.search.steps import Reader
from scout.store import Store

_SAID: tuple[tuple[str, str, Any], ...] = (
    (r"un jardin clos|un potager", "garden", True),
    (r"(?:parcelle|terrain|terrain plat) de ([\d\u202f]+) m²", "land_area", None),
    (r"refait récemment", "condition", Condition.RENOVATED),
    (r"bien entretenu", "condition", Condition.GOOD),
    (r"un rafraîchissement", "condition", Condition.TO_REFRESH),
    (r"gros travaux", "condition", Condition.MAJOR_WORKS),
    (r"au rez-de-chaussée d'une", "floor", 0),
    (r"au (\d+)er? étage", "floor", None),
    (r"un garage", "parking_spaces", 1),
)
"""Words of a description, the fact that they prove, and its value. None: the figure in them."""

_COST = re.compile(r"énergie estimées (entre .+? et .+?)\.")
_MEASURES = re.compile(r"\d[\d\s]*m²")

_PRAISED = {
    "rue calme": "une rue calme",
    "près du centre": "le centre tout près",
    "deux pas des commerces": "les commerces à deux pas",
    "refait récemment": "un intérieur refait",
    "jardin clos": "un jardin clos",
    "un potager": "la place d'un potager",
    "un garage": "un garage",
}
_REGRETTED = {
    "un rafraîchissement": "des peintures à refaire",
    "gros travaux": "de gros travaux à prévoir",
}


class StandIn:
    """Takes some time and a few tokens, as Claude does."""

    def __init__(self, store: Store, clock: Clock, pause: float) -> None:
        self._store, self._clock, self._pause = store, clock, pause
        self._models = ClaudeSettings()

    @property
    def reader(self) -> Reader:
        return Reader(self._read, self._compare, self._weigh, self._page, self._cards)

    async def _read(self, sheets: Sequence[Sheet]) -> Mapping[int, Reading]:
        await self._think(read_listing.TASK, self._models.reading_model, len(sheets), 1_500)
        return {place: Reading(tuple(_facts(sheet))) for place, sheet in enumerate(sheets)}

    async def _compare(self, pairs: Sequence[Pair]) -> Mapping[int, Comparison]:
        await self._think(compare_listings.TASK, self._models.reading_model, len(pairs), 600)
        return {place: _likeness(pair) for place, pair in enumerate(pairs)}

    async def _weigh(self, homes: Sequence[Home], wishes: Sequence[str]) -> Mapping[int, Weighing]:
        await self._think(score_listing.TASK, self._models.scoring_model, len(homes), 1_300)
        return {
            place: Weighing(tuple(_opinion(wish, home.sheet) for wish in wishes), _sentence(home))
            for place, home in enumerate(homes)
        }

    async def _page(self, text: str) -> PageRead | None:
        await self._think(read_page.TASK, self._models.reading_model, 1, 1_500)
        found = _seen_in(text)
        return found if {"price", "living_area"} & {fact.name for fact in found.facts} else None

    async def _cards(self, texts: Sequence[str]) -> Mapping[int, PageRead]:
        await self._think(read_alert.TASK, self._models.reading_model, len(texts), 400)
        return dict(enumerate(map(_seen_in, texts)))

    async def ask(self, task: str, prompt: str, *, model: str, **_: Any) -> Any:
        """As ``Brain.ask``, for the dashboard: the sentence of the user is the question."""
        if task != understand_search.TASK:
            raise BrainError("La démonstration ne sait pas répondre à cette question.")
        await self._think(task, model, 0, 300, instructions=8_400)
        return _understood(prompt)

    async def _think(
        self, task: str, model: str, listings: int, written: int, instructions: int = 4_500
    ) -> None:
        """Take a moment, and count what the real Claude takes for as much."""
        await self._clock.sleep(self._pause)
        call = BrainCall(
            task=task,
            model=model,
            input_tokens=instructions + 500 * listings,
            output_tokens=written * max(listings, 1),
            duration_ms=round(self._pause * 1_000),
            succeeded=True,
        )
        self._store.brain_calls.record(call, self._clock.now())


def _facts(sheet: Sheet) -> list[Fact]:
    found: dict[str, Fact] = {}
    for words, name, value in _SAID:
        said = re.search(words, sheet.description, re.I)
        if said and name not in sheet.known:
            figure = int(re.sub(r"\D", "", said[1])) if value is None else value
            found.setdefault(name, Fact(name, figure, Origin.TEXT, said[0]))
    return list(found.values())


_FIGURES_OF_A_HOME = {
    "price": r"(\d{1,3}(?:[\s.]?\d{3}){1,2}) ?(?:€|euros)",
    "living_area": r"(\d{2,3}) ?m[²2]",
    "rooms": r"(\d{1,2}) ?pièces?|\b[TF](\d)\b",
    "bedrooms": r"(\d{1,2}) ?chambres?",
}
_TOWN = re.compile(r"((?-i:[A-ZÉÈ])[\w'’ -]{1,40}?) ?\(?(\d{5})\b\)?")


def _seen_in(text: str) -> PageRead:
    """What the listing that the user has pasted says of its home."""
    found = [Fact("kind", kind, Origin.TEXT, word) for word, kind in _named(text)]
    for name, words in _FIGURES_OF_A_HOME.items():
        if said := re.search(words, text, re.I):
            figure = next(filter(None, said.groups()))
            found.append(Fact(name, int(re.sub(r"\D", "", figure)), Origin.TEXT, said[0]))
    if town := _TOWN.search(text):
        found += [Fact("city", town[1].strip(), Origin.TEXT, town[0])]
        found += [Fact("postcode", town[2], Origin.TEXT, town[0])]
    known = frozenset(fact.name for fact in found)
    title = next(filter(None, map(str.strip, text.splitlines())), "")[:120]
    return PageRead(title, text, (*found, *_facts(Sheet("", text, known))))


def _named(text: str) -> list[tuple[str, Kind]]:
    """The first kind of home that it speaks of."""
    said = re.search("|".join(_KINDS), text, re.I)
    return [(said[0], _KINDS[said[0].lower()])] if said else []


def _likeness(pair: Pair) -> Comparison:
    """Two agencies change the words, and copy the figures: areas, and costs of the diagnosis."""
    texts = pair.one.description, pair.other.description
    costs = [_COST.search(text) for text in texts]
    areas = [set(_MEASURES.findall(text)) for text in texts]
    if None in costs or costs[0][1] != costs[1][1] or areas[0] != areas[1]:
        return Comparison(Likeness.UNSURE)
    return Comparison(Likeness.SAME, (f"mêmes dépenses d'énergie ({costs[0][1]})",))


def _opinion(wish: str, sheet: Sheet) -> Opinion:
    """Whether a part of a sentence has one of the words of this wish."""
    words = bare(wish).split()
    refused = words[:1] in (["pas"], ["sans"], ["aucun"], ["aucune"])
    starts = tuple(word[:5] for word in words if len(word) > 4)
    for part in re.split(r"[,.:\n]+", sheet.description):
        if starts and any(word.startswith(starts) for word in bare(part).split()):
            return Opinion(wish, Finding.NOT_MET if refused else Finding.MET, part.strip())
    return Opinion(wish, Finding.UNKNOWN)


def _sentence(home: Home) -> str:
    text = home.sheet.description.lower()
    praised = [words for said, words in _PRAISED.items() if said in text]
    regretted = [words for said, words in _REGRETTED.items() if said in text]
    said = ", mais ".join(listed(words, "et") for words in (praised, regretted) if words)
    sentence = said or "peu de détails dans cette annonce"
    return f"{sentence[0].upper()}{sentence[1:]}."


# --- A sentence turned into a search ----------------------------------------------

_AREA = r"(\d+) ?m[²2]"
_PLACE = r"([\w'’-]+(?: (?-i:[A-ZÉÈ])[\w'’-]+)*)"  # one word, then those with a capital
_KINDS = {"maison": Kind.HOUSE, "appartement": Kind.APARTMENT, "immeuble": Kind.BUILDING}
_Read = Callable[[re.Match[str]], dict[str, Any]]


def _at_least(said: re.Match[str]) -> dict[str, Any]:
    """Its only figure, if there is one."""
    figure = next(filter(None, said.groups()), None)
    return {"minimum": int(figure)} if figure else {}


_ASKED: tuple[tuple[str, str, _Read], ...] = (
    (
        rf"(\d+) ?km\w*(?: maximum| au plus)?(?: autour)? d(?:e |u |['’]){_PLACE}",
        "radius",
        lambda said: {"kilometers": int(said[1]), "center": said[2]},
    ),
    (r"(\d+) ?(?:€|euros?)", "price", lambda said: {"maximum": int(said[1])}),
    (r"\bDPE\b.*\b([A-G])\b", "energy_class", lambda said: {"worst": said[1].upper()}),
    (rf"{_AREA} (?:minimum )?de jardin|jardin d(?:e |['’]au moins ){_AREA}", "garden", _at_least),
    (rf"{_AREA} de terrain|(?:terrain|parcelle) de {_AREA}", "land_area", _at_least),
    (r"\bjardin\b", "garden", _at_least),
    (_AREA, "living_area", _at_least),
    (r"(\d+) pièces?", "rooms", _at_least),
    (r"(\d+) chambres?", "bedrooms", _at_least),
    (r"\b(?:garage|parking)\b", "parking", _at_least),
    (r"\b(?:balcon|terrasse)\b", "outdoor_spaces", _at_least),
    (r"\bplain-pied\b", "single_level", _at_least),
    (r"\bindividuelle\b", "detached", _at_least),
    (r"\bpiscine\b", "pool", lambda _: {"wanted": True}),
    (rf"\b(?:{'|'.join(_KINDS)})", "kind", lambda said: {"values": [_KINDS[said[0].lower()]]}),
    (rf"\bà {_PLACE}", "cities", lambda said: {"towns": [{"name": said[1]}]}),
)
"""Words of the user, the criterion that they ask for, and its setting. In this order."""

_HOPED = re.compile(r"si possible|idéalement|de préférence|dans l['’]idéal", re.I)
_MUST = ("kind", "radius", "cities", "price")
_FIGURES = {"une": "1", "deux": "2", "trois": "3", "quatre": "4", "cinq": "5"}
_SMALL_WORDS = re.compile(
    r"\b(?:je|j['’]|nous|on|une?|des|les?|la|avec|cherch\w*|voud\w*"
    r"|maxi\w*|mini\w*|max|min|habitables?|[ée]tiquette|environ|(?:ou|au) (?:mieux|moins|plus))\b",
    re.I,
)


def _understood(sentence: str) -> dict[str, Any]:
    text = re.sub(r"(?<=\d)\s(?=\d{3}\b)", "", sentence)  # « 350 000 »
    for word, figure in _FIGURES.items():
        text = re.sub(rf"\b{word} (?=chambre|pièce)", f"{figure} ", text, flags=re.I)
    criteria: dict[str, Any] = {}
    wishes = []
    for part in re.split(r"[;.\n]+|,(?![^,]*\bDPE\b)|\bet\b(?! [A-G]\b)", text):
        left = _HOPED.sub(" ", part)
        hoped = left != part
        for words, key, read in _ASKED:
            said = None if key in criteria else re.search(words, left, re.I)
            if said:
                level = Level.WISHED if hoped and key not in _MUST else Level.REQUIRED
                criteria[key] = {"level": level, "setting": read(said)}
                left = f"{left[: said.start()]} {left[said.end() :]}"
        if len(bare(_SMALL_WORDS.sub(" ", left))) > 5:
            wishes.append(" ".join(left.split()))
    return {"criteria": criteria, "trips": [], "wishes": wishes, "unclear": []}
