"""The figures and letters of a quote, and what each one is about.

« Séjour de 35 m² » is no living area, « rénovée en 2019 » no year of construction, and
« 3 chambres » neither two bedrooms nor nine. A *plain* text has neither accents nor capitals:
see ``proofs.Written``.
"""

import re
from collections.abc import Iterator, Mapping, Sequence
from math import isfinite

from scout.brain.vocabulary import AREA_OF, COUNTED, NOT_YET, YEAR_OF, any_of

Span = tuple[int, int]
"""Where some words begin and end, in a plain text."""

LIMITS: Mapping[str, tuple[float, float]] = {
    "condo_fees": (0, 200_000),
    "living_area": (1, 100_000),
    "land_area": (1, 100_000_000),
    "garden_area": (1, 100_000_000),
    "rooms": (1, 200),
    "bedrooms": (0, 200),
    "bathrooms": (0, 200),
    "parking_spaces": (0, 1_000),
    "floor": (-5, 100),
    "year_built": (1000, 2100),
    "price": (1_000, 1_000_000_000),  # not the « 279 » of « 279 500 € »
}
"""Beyond, it isn't a home, or not the right figure."""

_AROUND = 60
"""Characters before a figure where the words that it is about are looked for."""


# --- Numbers ----------------------------------------------------------------------------------

_FIGURE = re.compile(r"(?<!m)\d+(?:[.,]\d+)?", re.I)  # not the end of « m2 »
_IN_THOUSANDS = re.compile(r"(?<!\w)\d{1,3}(?:[ .\u00a0\u202f]\d{3})+(?!\d)")


def figures_of(text: str) -> set[float]:
    """« 1 850 m² et 3 chambres » : 1850 and 3."""
    thousands = {float(re.sub(r"\D", "", found)) for found in _IN_THOUSANDS.findall(text)}
    return thousands | _plain_figures(_IN_THOUSANDS.sub(" ", text))


def possible_figures(text: str) -> set[float]:
    """Every figure that this text may hold: « T4 118 m² » gives 4, 118, and 4118 too."""
    plain = _plain_figures(text)
    return figures_of(text) | plain | {float(int(figure)) for figure in plain}


def _plain_figures(text: str) -> set[float]:
    """Without those that no home has: hundreds of digits in a row are infinite for Python."""
    figures = (float(found.replace(",", ".")) for found in _FIGURE.findall(text))
    return {figure for figure in figures if isfinite(figure)}


_IN_ORDER = (
    "zero un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze"
    " seize dix-sept dix-huit dix-neuf vingt"
)
_NUMBERS: Mapping[str, int] = {
    **{word: number for number, word in enumerate(_IN_ORDER.split())},
    **{"une": 1, "double": 2, "doubles": 2, "triple": 3},
}
_AT_MOST: Mapping[str, int] = {**_NUMBERS, "plusieurs": 5}


def _either(words: Mapping[str, int]) -> str:
    return "|".join(sorted(words, key=len, reverse=True))  # « dix-sept » before « dix »


def _number(word: str) -> int:
    return int(word) if word.isdecimal() else _AT_MOST[word]


# --- How many ---------------------------------------------------------------------------------

_NUMBER = re.compile(
    rf"(?<![\d,.m])\d{{1,3}}(?!\d|[,.]\d| ?(?:m2|km|min)\b)|\b(?:{_either(_AT_MOST)})\b"
)
_ONE_MORE = re.compile(
    r"[,+&/]|\b(?:leurs?|chacune?|chaque|suites?|autres?|seconde?|et|puis|ainsi que?)\b"
)
"""« Séjour, cuisine, 3 chambres »: up to five rooms. « Garage double + carport »: three cars."""
_A_FEW = 10

_FINE = (
    "(?:(?:autres?|beaux|belles?|bonnes?|et|grande?s?|jolie?s|petite?s?|spacieuses?|vastes?"
    "|veritables?|vraies?) )*"
)
_THIS_MANY = rf"(?<![\w,./])(\d{{1,3}}|{_either(_NUMBERS)}) {_FINE}"
_RIGHT_BESIDE: Mapping[str, re.Pattern[str]] = {
    **{
        name: re.compile(
            rf"{_THIS_MANY}{COUNTED[name].pattern}"
            rf"|{COUNTED[name].pattern} ?: ?(\d{{1,2}})\b(?![,.]?\d* ?m)"
        )
        for name in ("bedrooms", "bathrooms", "parking_spaces")
    },
    "rooms": re.compile(rf"\b(?:[tf]|type) ?(\d{{1,2}})\b|{_THIS_MANY}pieces?\b"),
}
_FOR_TWO_CARS = re.compile(r"\b(?:box|carport|garage)s? (?:\w+ )?(double|triple)s?\b")


def so_many(name: str, pieces: Sequence[str], value: int) -> bool:
    """« 3 chambres » proves neither two bedrooms nor nine. Without a figure, a few at most:
    « garages »."""
    pieces = [re.sub(r"(?<=\d)(?=[a-z])", " ", piece) for piece in pieces]  # « 2SDB »
    if value < max((_at_least(name, piece) for piece in pieces), default=0):
        return False
    counted = [_NUMBER.findall(piece) for piece in pieces]
    if not any(counted):
        return value <= _A_FEW
    one_more = sum(not numbers for numbers in counted)
    one_more += len(_ONE_MORE.findall(" … ".join(pieces)))
    return value <= sum(_number(one) for numbers in counted for one in numbers) + one_more


def _at_least(name: str, piece: str) -> int:
    """« 4 chambres dont 2 au rez-de-chaussée » are four: neither two nor three."""
    beside = [
        _number(one[1] or one[2])
        for one in _RIGHT_BESIDE[name].finditer(piece)
        if not NOT_YET.search(piece[: one.start()])
    ]
    if name == "parking_spaces":
        beside += [_number(one) for one in _FOR_TWO_CARS.findall(piece)]
    if name == "rooms" and not beside:  # and a living room
        return _at_least("bedrooms", piece) + 1
    return max(beside, default=0)


# --- Which floor ------------------------------------------------------------------------------

_ORDINALS = (
    "premier deuxieme troisieme quatrieme cinquieme sixieme septieme huitieme neuvieme dixieme"
    " onzieme douzieme"
)
_FLOORS: Mapping[int, re.Pattern[str]] = {
    **{floor: any_of(word) for floor, word in enumerate(_ORDINALS.split(), 1)},
    -1: any_of("souplex", "sous[ -]?sol"),
    0: any_of("entresol", "pl(?:ai|ei)n[ -]?pied", "rdc", "rez"),
    1: any_of("premiere?"),
    2: any_of("deuxieme", "seconde?"),
}
_FLOOR = re.compile(
    r"(?<!\w)(\d{1,2}) ?(?:er|ere|e|eme|ieme|nd|nde|etage|/ ?\d{1,2})\b"  # « 2e », « 3/5 »
    r"|\b(?:etage|niveau) ?:? ?(-?\d{1,2})\b|\br ?\+ ?(\d)\b|(?<!\w)-( ?\d)\b"
)
_AMONG = re.compile(r"\b(\d{1,2}) ?(?:er|e|eme|nd)?(?: etage)? ?(?:sur|/) ?(\d{1,2})\b")


def floors(plain: str) -> set[int]:
    """« 2e étage sur 5 »: 2. « Un immeuble de 5 étages » names none."""
    named = {floor for floor, words in _FLOORS.items() if words.search(plain)}
    for one in _FLOOR.finditer(plain):
        named.add(-int(one[4]) if one[4] else int(one[1] or one[2] or one[3]))
    return named


def below_the_top(plain: str) -> bool:
    """« 1er étage sur 5 », « 2/4 »."""
    return any(int(floor) < int(last) for floor, last in _AMONG.findall(plain))


# --- Areas and prices -------------------------------------------------------------------------

_ITS_UNITS = {
    "land_area": {"h": 10_000, "a": 100, "c": 1},
    "garden_area": {"h": 10_000, "a": 100, "c": 1},
    "price": {"k": 1_000, "m": 1_000_000},
}
"""By the first letter of the unit: « 11 ares 50 », « 1ha20 », « 250 k€ », « 1,2 M€ »."""
_MEASURE = re.compile(
    r"(?<![\d/\u2044])(\d+(?:[.,]\d+)?) ?(hectares?|ha|ares?|centiares?|ca|a|millions?|m€|k€?)"
    r"(?![^\W\d])"
)
_AND_A_FEW = re.compile(r" ?(\d{1,2})(?!\w|[,.]\d)")
_IN_ONE_PIECE = len(" et ")
_SAID_IN_WORDS = re.compile(
    rf"(?:(?<![\w,./])(\d{{1,3}}|{_either(_NUMBERS)}) )?(\bdemi[ -]|\b1 ?[/\u2044] ?2 ?)?"
    r"\b(hectare|are|ha)s?( et demi)?\b"
)

_UNIT = r"[ \d]*(?:m2|metres? carres?|hectares?|ha|ares?|ca|a)?(?: environ)?"
_LIVABLE = re.compile(rf"{_UNIT} (?:loi )?(?:carrez|habitables?)\b")
_SAID_AFTER = re.compile(rf"{_UNIT} (?:de |du |d')(?:\w+ )?{AREA_OF.pattern}")
_SAME_CLAUSE = re.compile(r"[^.,;(|…\d]*$")
_LEADS_TO_IT = re.compile(r"(?:^|\b(?:de|environ|env)|\bd'|[:=])\W*$")
_SUITS = {
    "living_area": ("living_area",),
    "land_area": ("land_area", "garden_area"),
    "garden_area": ("garden_area",),
}


def is_area(name: str, plain: str, span: Span, wanted: float) -> bool:
    """Whether this area is written there, and said of nothing else: « garage de 20 m² »."""
    return any(
        _whose(plain, *place) in (None, *_SUITS[name])
        for place in _written(name, plain, span, wanted)
    )


def is_price(plain: str, span: Span, wanted: float) -> bool:
    return any(True for _ in _written("price", plain, span, wanted))


def _written(name: str, plain: str, span: Span, wanted: float) -> Iterator[Span]:
    """Each place that holds this figure, in its own unit or in another one."""
    for pattern, separator in ((_IN_THOUSANDS, ""), (_FIGURE, ".")):
        for one in pattern.finditer(plain, *span):
            if abs(float(re.sub(r"\D", separator, one[0])) - wanted) < 1:
                yield one.span()
    units, total, start, end = _ITS_UNITS.get(name, {}), 0.0, 0, 0
    for one in _MEASURE.finditer(plain, *span):
        size = units.get(one[2][0], 0)
        if not total or one.start() - end > _IN_ONE_PIECE:
            total, start = 0.0, one.start()
        total, end = total + float(one[1].replace(",", ".")) * size, one.end()
        rest = _AND_A_FEW.match(plain, end, span[1])  # « 11 ares 50 »
        for figure in (total, total + int(rest[1]) * size / 100 if rest else total):
            if abs(figure - wanted) <= wanted / 50:
                yield start, end
    for one in _SAID_IN_WORDS.finditer(plain, *span):  # « deux hectares et demi »
        count, half, unit, and_a_half = one.groups()
        size = 0.5 if half else (_number(count) if count else 0) + (0.5 if and_a_half else 0)
        if abs(size * units.get(unit[0], 0) - wanted) <= wanted / 50:
            yield one.span()


def _whose(plain: str, start: int, end: int) -> str | None:
    """What this area is said of. None when nothing says so: Claude is trusted."""
    if _LIVABLE.match(plain, end):
        return "living_area"
    if after := _SAID_AFTER.match(plain, end):
        return after.lastgroup
    clause = _SAME_CLAUSE.search(plain[max(start - _AROUND, 0) : start])
    named = [*AREA_OF.finditer(clause[0])] if clause else []
    if named and _LEADS_TO_IT.search(clause[0][named[-1].end() :]):
        return named[-1].lastgroup
    return None


# --- Years ------------------------------------------------------------------------------------

_TENS: Mapping[str, int] = {
    **{"dix": 10, "vingt": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60},
    **{"soixante-dix": 70, "quatre-vingt": 80, "quatre-vingts": 80, "quatre-vingt-dix": 90},
}
_DECADE = re.compile(rf"\bannees? ([1-9]0|{_either(_TENS)})(?: ?[/-] ?([1-9]0))?\b")


def is_year(plain: str, span: Span, wanted: int) -> bool:
    """Whether the home is of this year, or of this decade: neither its roof nor its works."""
    exact = [one.start() for one in _FIGURE.finditer(plain, *span) if one[0] == str(wanted)]
    decades = [
        one.start() for one in _DECADE.finditer(plain, *span) if wanted // 10 * 10 in _years(one)
    ]
    return any(_of_the_home(plain, start) for start in (*exact, *decades))


def _years(decades: re.Match[str]) -> set[int]:
    """Those of this century are written whole, but for the first ones: « les années 20 » may
    be either."""
    said = {_TENS.get(one) or int(one) for one in decades.groups() if one}
    return {
        century + ten for ten in said for century in (1900, 2000) if ten <= 20 or century < 2000
    }


def _of_the_home(plain: str, start: int) -> bool:
    before = plain[max(start - _AROUND, 0) : start].rpartition(". ")[2]
    about = [one.lastgroup for one in YEAR_OF.finditer(before)]
    return not about or about[-1] in ("home", "of")


# --- Fees and letters -------------------------------------------------------------------------

_TIMES_A_YEAR: Mapping[int, re.Pattern[str]] = {
    12: any_of("mois", r"mensuel\w*"),
    4: any_of(r"trimestr\w+"),
    2: any_of(r"semestr\w+"),
    1: any_of("ans?", "annees?", r"annuel\w*"),
}


def by_the_year(plain: str, value: float) -> bool:
    """Condominium fees: « 100 € par mois » are 1 200 a year, and nothing else."""
    said = [times for times, words in _TIMES_A_YEAR.items() if words.search(plain)]
    figures = possible_figures(plain)
    return any(
        abs(figure * times - value) <= max(1, value / 50)
        for figure in (*figures, sum(figures))
        for times in said or _TIMES_A_YEAR
    )


_LABELS = re.compile(
    r"(?P<energy_class>\b(?:dpe|[ée]nerg\w+|consommation\w*)\b)"
    r"|(?P<ghg_class>\b(?:ges|co2|serre|climat\w*|[ée]missions?)\b)"
    # Alone: neither « d'une » nor « A7 ». In lower case, « le dpe a été fait » names none.
    r"|(?<![\w'’])(?:(?-i:[A-G])|(?:(?<=:)|(?<=: )|(?<=classe )|(?<=dpe )|(?<=ges )"
    r"|(?<=tique ))[a-g](?! [ée]t))(?![\w'’])"
    r"(?! (?:[ée]tablir|faire|jour|pr[ée]voir|r[ée]aliser|venir)\b)",
    re.I,
)


def is_letter(name: str, words: str, after: str, letter: str) -> bool:
    """« DPE : D, GES : B » and « DPE/GES : D/B » prove a D for the energy, and a B for the gases.

    « Classe D » says nothing of which: Claude is trusted. ``after`` is what follows the words
    quoted: « DPE : A » may go on with « venir ».
    """
    found = [one for one in _LABELS.finditer(words + after) if one.start() < len(words)]
    labels: list[str] = []  # those that wait for their letter
    after_a_letter = False
    for place, one in enumerate(found):
        if one.lastgroup:
            labels = [] if after_a_letter else labels
            labels += [one.lastgroup] if labels[-1:] != [one.lastgroup] else []
            after_a_letter = False
            continue
        if labels:
            about = labels.pop(0)
        elif after_a_letter:  # « DPE : D/B »
            about = "ghg_class"
        else:  # « classé D au DPE »
            about = next((other.lastgroup for other in found[place:] if other.lastgroup), name)
        if one[0].upper() == letter and about == name:
            return True
        after_a_letter = True
    return False
