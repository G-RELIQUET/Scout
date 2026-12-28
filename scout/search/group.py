"""Whether two listings are about the same home, by rules alone.

Each clue is weighed in bits: at 3 bits, two listings of one home share it eight times as often
as two homes of one town. Their sum is held against how rare such a pair is in that town. What
is left are the odds that both listings are about one home.

Good odds are not enough where homes were built together. The houses of a new street share their
area, their plot and their letters, and so do the flats of a building: there it takes a *proof*
too, something that those next to a home don't share with it.

Weights and rarities were measured on 5 600 real listings of a large city and of two whole
départements, 330 pairs of them read by eye: what two listings of one home share, held against
what two homes of one town and of one kind do. What is said here of building plots is reasoned,
not measured, and stays on the safe side.
"""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from itertools import product
from math import fsum, inf, log2

from scout.brain.figures import LIMITS
from scout.core.french import bare, euros, measure, number
from scout.core.geo import load_towns
from scout.core.listing import Facts, Kind, Listing, ListingDraft, Newness, SaleForm
from scout.core.mentions import OUTRIGHT, mention
from scout.core.pairs import Comparison, Likeness
from scout.core.portals import has_one_seller
from scout.core.price_story import is_after

# --- The odds, in bits: at 0, as likely as not ------------------------------------------------

_WORTH_READING = 0.0
"""For ``UNSURE``: each one is a question to Claude."""
_PROVEN = 5.0
"""For ``SAME``, with a proof. Most pairs that reach it go far beyond."""
_PRICED = 7.5
"""For ``SAME``, when all that proves it is one and the same price: two flats of a building, or two
twin houses, are sometimes sold for as much."""
_SERIOUS = -3.0
"""And then nothing may weigh this much against it: another postcode, for instance."""
_CONTRARY = -4.0
"""Whatever the proof, nothing may weigh this much against it. Two homes may well be described in
the same sentences, but not one home with 400 m² of land here and 900 m² there. Of 100 real pairs
joined, read by eye, this parted none."""
_CERTAIN = 10.0
"""For ``SAME``, without any proof: a house of some age only."""
_AGAINST = 7.0
"""A hundred to one. For ``DIFFERENT``, when all that both say is as much against it: of 170 real
pairs about one home, none came anywhere near."""

_PEOPLE = 90
"""In a town of 9 000 people, one pair in a hundred is about one home, and one in a thousand in
a city of 90 000: the more homes, the more of them alike. True from 3 000 people to 240 000."""
_MANY_FLATS = 2.0
"""Where flats are for sale, they are several times as many as houses, and closer in size."""
_ONE_SITE = 5.0
"""On a single site, an office copies its sentences and its figures from one home to the next."""

# --- What a gap is worth, up to this share of the larger figure -------------------------------

_AREA_GAPS = ((0.012, 5.0), (0.035, 2.5), (0.08, 1.0), (0.12, -0.5), (0.2, -2.5), (inf, -5.0))
"""An agency rounds it, or counts the veranda: one home in twenty is more than 8 % apart."""
_PRICE_GAPS = ((0.01, 3.5), (0.02, 2.0), (0.05, 0.0), (0.08, -0.5), (0.15, -3.0), (inf, -6.0))
"""Fees and a drop: one home in fifteen is more than 5 % apart. So are two homes of one size, more
often than not."""
_LAND_GAPS = ((0.03, 2.5), (0.15, 0.0), (0.3, -2.5), (inf, -4.0))
"""One agency counts the garden, another one every plot: up to 30 % apart, it only weighs. No
proof holds against more: see ``_CONTRARY``."""
_ALIKE_DETAILS = (0.0, 1.0, 4.0, 6.5, 8.0)
"""For none of them, for one, for two… Two homes seldom share more than one."""

# --- What makes a proof -----------------------------------------------------------------------

_NEIGHBOURS, _LOOKALIKES, _NOTHING = 1, 2, 3
"""Whom a proof tells the home from: those around it, or those built with it too, all alike.
Nothing tells the plots of one field from each other: neither their area, nor their price."""
_NEW_STREETS = 2010
"""Homes built since then are still sold several at once: the first kind of proof won't do."""
_PRECISE = 30
"""« 812 m² » is, « 500 m² » and « 120 m² » are not: see ``_telling``."""
_SMALL_PLOT, _LARGE_PLOT = 150, 600
"""m². The houses of a street are cut into the same small plots, never into the same large ones."""
_A_ROOM = 40
"""m². What is smaller and whole is the size of a room: of two texts that give them, one out of
twelve shares a bedroom of 12 m² and another of 14 with a home that has nothing to do with it."""

# --- Texts ------------------------------------------------------------------------------------

_ENOUGH_TO_READ = 200
"""Characters. In a shorter text, Claude would find nothing to compare."""
_RUN = 5
"""Words in a row. Two people who describe a home hardly ever write the same five."""
_COPIED = 0.6
"""Of the runs of the shorter text. Between two sites, the sentences that the law or a network asks
for make up to half of it: 52 % at most, in 5 700 real texts. Within one site they go up to 81 %,
from one home to another: there, sentences prove nothing."""
_FEW_RUNS = 30
"""Under which such a share means nothing."""
_NEARLY_ALL, _FEW_LINES = 0.9, 10
"""The same two, for a listing seen twice on its own site."""
_LONGEST = 20_000
"""Characters: three times the longest real one."""
_TOO_MANY = 40
"""Figures. A real text has 17 at most: one that listed them all would look like any home."""

_FOR_LIFE = (SaleForm.LIFE_ANNUITY, SaleForm.BARE_OWNERSHIP)
_ORDINARY: frozenset[SaleForm] = frozenset()
"""What a listing says of a sale of no special kind. One kind says nothing of the others."""
_INSIDE = re.compile(
    "(?:dans|au sein|au c(?:œ|oe)ur) (?:de |d['’]|du )?(?:l['’]|la |une? |cette )?"
    r"(?:[^\s.,;:]{1,20} )?\Z",
    re.I,
)
"""What leads to the place where a home stands: not « près d'une résidence étudiante »."""
_LIVED_IN = {Kind.HOUSE, Kind.APARTMENT, Kind.BUILDING}

_DETAILS = {
    "un abri de jardin": ("abri de jardin", "cabanon", "chalet"),
    "un adoucisseur": ("adoucisseur",),
    "une alarme": ("alarme",),
    "un architecte": ("architecte",),
    "un atelier": ("atelier",),
    "un bardage": ("bardage",),
    "un bâtiment industriel": ("entrepot", "imprimerie", "manufacture", "usine"),
    "un bel étage": ("bel etage",),
    "une borne de recharge": ("borne de recharge", "borne electrique"),
    "un carport": ("carport",),
    "des carreaux de ciment": ("carreaux de ciment",),
    "un cellier": ("cellier",),
    "la climatisation": ("climatis",),
    "une colocation": ("coliving", "colocation"),
    "une cour": ("cour ",),
    "deux logements": ("2 logements", "deux habitations", "deux logements", "deux maisons"),
    "une ferme": ("ancienne ferme", "corps de ferme", "ferme au carre", "fermette"),
    "la fibre": ("fibre",),
    "une grange": ("grange",),
    "des granulés": ("granules", "pellets"),
    "un grenier": ("grenier",),
    "un îlot": ("ilot",),
    "une impasse": ("impasse",),
    "un loft": ("loft",),
    "une maison de maître": ("bourgeoise", "maison de maitre"),
    "une mezzanine": ("mezzanine",),
    "des moulures": ("moulure",),
    "des panneaux solaires": ("panneau solaire", "panneaux solaires", "photovolta"),
    "du parquet": ("parquet",),
    "un patio": ("patio",),
    "une piscine": ("piscine",),
    "un plain-pied": ("plain pied",),
    "un plancher chauffant": ("chauffage au sol", "plancher chauffant"),
    "un poêle": ("poele",),
    "une pompe à chaleur": ("pac ", "pompe a chaleur"),
    "un portail motorisé": ("portail electrique", "portail motorise"),
    "une salle de sport": ("salle de sport",),
    "un sauna": ("hammam", "sauna"),
    "une maison semi-individuelle": ("semi indiv", "semi mitoy"),
    "aucun vis-à-vis": ("sans vis a vis",),
    "un sous-sol": ("sous sol",),
    "un spa": ("balneo", "jacuzzi", "spa "),
    "un studio": ("studio",),
    "un tramway": ("tram ", "tramway"),
    "une véranda": ("veranda",),
    "un verger": ("arbres fruitiers", "verger"),
    "une verrière": ("verriere",),
    "des vitraux": ("vitrail", "vitraux"),
}
"""How the words that tell of each one begin. None is in more than one listing out of nine."""


@dataclass(frozen=True, slots=True)
class _Clue:
    bits: float
    words: str  # for the page of the home
    proof: int = 0
    shaky: bool = False  # a proof that lookalikes share now and then


@dataclass(frozen=True, slots=True)
class _Text:
    """What the title and the description of a listing give to compare."""

    written: str
    plain: str  # neither accents, capitals nor marks, and a space at both ends
    description: str  # the same, without the title
    runs: frozenset[str]  # every ``_RUN`` words of it
    areas: frozenset[float]  # m²: the home, its rooms, its garden
    energy: tuple[float, float] | None  # what a year of it costs, as the diagnosis estimates it
    details: frozenset[str]


@dataclass(frozen=True, slots=True)
class _Place:
    """Every town that a listing may be in, with all that they hold."""

    codes: frozenset[str]
    names: tuple[str, ...]  # as in ``_Text.plain``
    people: int


def compare(one: ListingDraft, other: ListingDraft) -> Comparison:
    """``of_two_homes``, but for what a site took down before it published the other one: the same
    home put back on sale, perhaps, with a new text and for less. Rules that find too little then
    say ``UNSURE``. It costs nothing: Claude is only asked about homes for sale, the user about
    the others."""
    found = of_two_homes(one, other)
    if found.likeness is Likeness.UNLIKELY and _in_turn(one, other):
        return _maybe_back(one, other) or found
    return found


def of_two_homes(one: ListingDraft, other: ListingDraft) -> Comparison:
    """Two listings of the same town, or of two towns next to each other, held side by side.
    Whatever their order.

    ``SAME`` only on proof: things that two homes of one town hardly ever share by chance, such
    as a price to the euro, a plot of 812 m² to the metre or the estimated cost of its energy.
    Or, for a house of some age, many less rare ones together. ``DIFFERENT`` as soon as one thing
    that nobody writes wrong sets them apart, or a lot of others together. ``UNSURE`` when their
    texts have to be read: Claude does it, and costs. ``UNLIKELY`` for all the rest: most pairs
    of a town.

    - What a listing doesn't say proves nothing, either way.
    - Two agencies round an area, set their own fees and count rooms their own way: a small gap
      is no difference.
    - Two listings of the same site are two homes, short of a stronger proof: an agent who lists
      a home twice is rarer than one who copies a text from one flat to the next. Not on a big
      site, where several agencies sell the same one.
    - Quick: called for hundreds of pairs at each pass.
    """
    a, b = one.known, other.known
    text_a, text_b = _text(one), _text(other)
    one_site = one.source == other.source and has_one_seller(one.source)
    if apart := _set_apart(a, b, text_a, text_b):
        return Comparison(Likeness.DIFFERENT, (apart,))

    clues = [*_price(_prices(one, a), _prices(other, b)), *_facts(a, b)]
    clues += _measures(a, b, text_a, text_b)
    clues += _words(text_a, text_b, one_site)
    clues.sort(key=_the_heaviest)
    both_say = fsum(clue.bits for clue in clues)
    odds = both_say - _rarity(a, b, one_site)
    if odds < _WORTH_READING:
        against = tuple(clue.words for clue in clues if clue.bits < 0)[:3]
        likeness = Likeness.DIFFERENT if both_say <= -_AGAINST else Likeness.UNLIKELY
        return Comparison(likeness, against, odds)

    if {_for_life(a, text_a), _for_life(b, text_b)} == {True, False}:
        return Comparison(
            Likeness.DIFFERENT, ("l'un en viager ou en nue-propriété, l'autre non",), odds
        )
    needed = _proof_needed(a, b)
    if alike := _all_alike(a, b, text_a, text_b):
        return Comparison(Likeness.UNLIKELY, (alike,), odds)
    if one_site and needed > _NEIGHBOURS and not _has_its_own(clues, needed):
        # There, an office writes the same of all its lookalikes.
        alike = "un même site, des biens qui peuvent être semblables"
        return Comparison(Likeness.UNLIKELY, (alike,), odds)
    reasons = tuple(clue.words for clue in clues if clue.bits >= 1)[:3]
    if _is_proven(odds, clues, needed):
        return Comparison(Likeness.SAME, reasons, odds)
    if min(len(text_a.description), len(text_b.description)) < _ENOUGH_TO_READ:
        return Comparison(Likeness.UNLIKELY, (), odds)
    return Comparison(Likeness.UNSURE, reasons, odds)


# --- What nobody writes wrong -----------------------------------------------------------------


def _set_apart(a: Facts, b: Facts, text_a: _Text, text_b: _Text) -> str | None:
    kinds = {a.kind, b.kind} - {None}
    if a.transaction and b.transaction and a.transaction != b.transaction:
        return "l'un à vendre, l'autre à louer"
    if len(kinds) == 2 and not kinds <= _LIVED_IN:  # a loft is a house for some, a flat for others
        return "deux types de bien"
    if kinds == {Kind.APARTMENT} and None not in (a.floor, b.floor) and a.floor != b.floor:
        return "deux étages différents"
    if kinds == {Kind.LAND} and (land := _both("land_area", a, b)) and land[0] < 0.9 * land[1]:
        return "deux terrains de tailles différentes"
    here, there = _place(a), _place(b)
    if (
        here.codes
        and there.codes
        and here.codes.isdisjoint(there.codes)
        # To be found, an agent lists a home under the next town too: the text names the true one.
        and not any(name in text_a.plain for name in there.names)
        and not any(name in text_b.plain for name in here.names)
    ):
        return "deux communes différentes"
    return None


def _all_alike(a: Facts, b: Facts, text_a: _Text, text_b: _Text) -> str | None:
    """Homes that Claude couldn't tell from each other either. Only asked when the odds are good:
    it reads the texts once more.
    """
    if _one_of_many(a, text_a) or _one_of_many(b, text_b):
        return "un programme ou une résidence aux logements semblables"
    if _same_sentences(text_a, text_b) and _other_figures(a, b):
        return "les mêmes phrases, mais pas les mêmes chiffres"
    return None


def _other_figures(a: Facts, b: Facts) -> bool:
    """An office copies its text from one house of a street to the next, then sends both to the
    site of its network. What it writes of one home has the same figures everywhere: only the
    price moves, or the plot is counted another way. Not both.
    """
    if (living := _both("living_area", a, b)) and living[1] - living[0] > max(1, living[1] / 80):
        return True  # « 52,57 m² » and « 52 m² » are one figure
    both = (_both(name, a, b) for name in ("land_area", "price"))
    return all(pair is not None and pair[1] - pair[0] > pair[1] / 100 for pair in both)


def _for_life(facts: Facts, text: _Text) -> bool | None:
    """The buyer waits for the home, and pays far less. None when the listing doesn't tell.

    Only asked when the odds are good: it reads the text once more.
    """
    if facts.sale_unsure and not facts.sale_unsure.isdisjoint(_FOR_LIFE):
        return None
    if facts.sale_forms and not facts.sale_forms.isdisjoint(_FOR_LIFE):
        return True
    if facts.sale_forms == _ORDINARY:
        return False
    if any(OUTRIGHT[form].search(text.written) for form in _FOR_LIFE):
        return True
    return False if len(text.description) >= _ENOUGH_TO_READ else None


def _one_of_many(facts: Facts, text: _Text) -> bool:
    """In a new programme or in a managed residence, nothing tells a home from the next one."""
    if facts.newness is Newness.NEW or SaleForm.MANAGED_RESIDENCE in (facts.sale_forms or ()):
        return True
    if facts.newness is None and mention(text.written, "newness"):
        return True
    if facts.sale_forms == _ORDINARY:
        return False
    for found in OUTRIGHT[SaleForm.MANAGED_RESIDENCE].finditer(text.written):
        # A house may stand near one, or above a shop with its lease.
        before = text.written[max(0, found.start() - 60) : found.start()]
        if facts.kind is Kind.APARTMENT or _INSIDE.search(before):
            return True
    return False


def _place(facts: Facts) -> _Place:
    return _find_place(facts.insee, facts.city, facts.postcode)


@lru_cache(maxsize=1024)
def _find_place(insee: str | None, city: str | None, postcode: str | None) -> _Place:
    towns = load_towns()
    found = towns.of(Facts(insee=insee, city=city, postcode=postcode))
    codes = towns.covering({town.insee for town in found})
    # A former town has no count of its own: that of the whole one.
    counted = [t if t.population else towns.get(t.part_of or "") for t in found]
    return _Place(
        codes=codes,
        names=tuple(f" {bare(town.name)} " for town in map(towns.get, codes) if town),
        people=max((town.population for town in counted if town), default=0),
    )


# --- How rare such a pair is, and how strong a proof it takes ---------------------------------


def _the_heaviest(clue: _Clue) -> tuple[float, str]:
    return -abs(clue.bits), clue.words


def _in_turn(one: ListingDraft, other: ListingDraft) -> bool:
    """Whether a single office published one of them once the other was gone."""
    if not (isinstance(one, Listing) and isinstance(other, Listing)):
        return False
    if one.source != other.source or not has_one_seller(one.source):
        return False
    return is_after(one, other) or is_after(other, one)


def _maybe_back(one: ListingDraft, other: ListingDraft) -> Comparison | None:
    """A doubt, when all but the price goes together. None: nothing to ask.

    That the same office wrote both speaks for it here, not against it. The price is left out:
    that it went down is why the home is back.
    """
    a, b = one.known, other.known
    text_a, text_b = _text(one), _text(other)
    one_is_for_life = {_for_life(a, text_a), _for_life(b, text_b)} == {True, False}
    if one_is_for_life or _all_alike(a, b, text_a, text_b):
        return None
    clues = [*_facts(a, b), *_measures(a, b, text_a, text_b), *_words(text_a, text_b, True)]
    clues.sort(key=_the_heaviest)
    odds = fsum(clue.bits for clue in clues) - _rarity(a, b, one_site=False)
    if odds < _WORTH_READING or any(clue.bits <= _SERIOUS for clue in clues):
        return None
    reasons = tuple(clue.words for clue in clues if clue.bits >= 1)[:3]
    return Comparison(Likeness.UNSURE, reasons, odds)


def _rarity(a: Facts, b: Facts, one_site: bool) -> float:
    people = max(_place(a).people, _place(b).people) or 100_000
    bits = log2(max(people, 3_000) / _PEOPLE)
    if Kind.APARTMENT in (a.kind, b.kind):
        bits += _MANY_FLATS
    return bits + _ONE_SITE if one_site else bits


def _is_proven(odds: float, clues: list[_Clue], needed: int) -> bool:
    """A proof that nothing contradicts. A house of some age may have such odds that it needs
    none."""
    worst = min((clue.bits for clue in clues), default=0.0)
    if worst <= _CONTRARY:
        return False
    if _has_its_own(clues, needed):
        return odds >= _PROVEN
    if any(clue.proof >= needed for clue in clues):
        return odds >= _PRICED and worst > _SERIOUS
    return odds >= _CERTAIN and needed == _NEIGHBOURS


def _has_its_own(clues: list[_Clue], needed: int) -> bool:
    """Whether both share a thing that lookalikes never do, such as a large plot."""
    return any(clue.proof >= needed and not clue.shaky for clue in clues)


def _proof_needed(a: Facts, b: Facts) -> int:
    kinds = {a.kind, b.kind} - {None}
    if Kind.LAND in kinds:
        return _NOTHING
    if kinds not in ({Kind.HOUSE}, {Kind.BUILDING}):
        return _LOOKALIKES
    years = [year for facts in (a, b) if (year := _known("year_built", facts))]
    letters = {a.energy_class, b.energy_class} - {None}
    old = max(years) < _NEW_STREETS if years else letters and letters.isdisjoint("AB")
    return _NEIGHBOURS if old else _LOOKALIKES


# --- The clues --------------------------------------------------------------------------------


def _prices(listing: ListingDraft, facts: Facts) -> list[float]:
    """Today's, then those before it."""
    before = [point.price for point in listing.prices] if isinstance(listing, Listing) else []
    return [price for price in (_known("price", facts), *reversed(before)) if price]


def _price(prices_a: list[float], prices_b: list[float]) -> Iterator[_Clue]:
    """Now or before: one agency lowers it days ahead of the other. Two of them ask the same for
    one home nearly half of the time, the owners of twin houses hardly ever do."""
    pairs = {(min(both), max(both)) for both in product(prices_a, prices_b)}
    if not pairs:
        return
    low, high = min(pairs, key=lambda both: ((both[1] - both[0]) / both[1], both))
    now = {low, high} == {prices_a[0], prices_b[0]}
    then = "" if now else " auparavant"
    if low == high:
        bits = 5.5 if low % 50_000 == 0 else 7.0  # more of them ask 300 000 €
        yield _Clue(bits, f"même prix{then} ({euros(low)})", _LOOKALIKES, shaky=True)
    else:
        words = f"({euros(low)} et {euros(high)})"
        near, far = f"prix proches{then} {words}", f"prix différents {words}"
        yield _gap((low, high), _PRICE_GAPS, near, far)


def _facts(a: Facts, b: Facts) -> Iterator[_Clue]:
    """All the fields but the price and the areas."""
    if a.energy_class and b.energy_class:
        same, same_gases = a.energy_class == b.energy_class, a.ghg_class == b.ghg_class
        both_gases = a.ghg_class is not None and b.ghg_class is not None
        if same and same_gases and both_gases:
            rare = a.energy_class in "ABFG" or a.ghg_class in "AF"
            letters = f"({a.energy_class} et {a.ghg_class})"
            yield _Clue(4.5 if rare else 2.0, f"mêmes étiquettes énergie et climat {letters}")
        elif same and not both_gases:
            yield _Clue(1.0, f"même étiquette énergie ({a.energy_class})")
        else:  # a new diagnosis may change one letter. Both: see ``_CONTRARY``
            neither = both_gases and not same and not same_gases
            yield _Clue(-5.0 if neither else -2.5, "étiquettes énergie différentes")

    # Rooms tell nothing: homes of one size have as many, and each agency counts them its own way.
    if bedrooms := _both("bedrooms", a, b):
        if apart := bedrooms[1] - bedrooms[0]:
            yield _Clue(-1.0 if apart == 1 else -2.0, "nombres de chambres différents")
        else:
            yield _Clue(0.5, f"même nombre de chambres ({number(bedrooms[0])})")

    if years := _both("year_built", a, b):
        if years[0] == years[1]:
            # « 1970 » and « 1948 » only mean « old ».
            guessed = years[0] % 10 == 0 or years[0] == 1948
            yield _Clue(2.0 if guessed else 5.0, f"même année de construction ({years[0]})")
        elif years[1] - years[0] > 10:  # up to that, agencies guess
            yield _Clue(-2.0, f"années de construction différentes ({years[0]} et {years[1]})")
    if a.kind is b.kind is Kind.APARTMENT and a.floor is not None and a.floor == b.floor:
        yield _Clue(2.5, "même étage")
    if a.postcode and b.postcode and a.postcode != b.postcode:
        yield _Clue(-3.5, "codes postaux différents")  # agents name the town next door


def _measures(a: Facts, b: Facts, text_a: _Text, text_b: _Text) -> Iterator[_Clue]:
    """The home, its plot, then whatever else both listings measure. A figure counts once."""
    if living := _both("living_area", a, b):
        shared = (text_a.areas | {a.living_area}) & (text_b.areas | {b.living_area})
        whole = (area for area in shared if _is_near(area, living[0]) and _is_near(area, living[1]))
        if same := _most_telling(whole):
            to_the_tenth = round(same[0] * 100) % 50 != 0  # « 112,37 m² »
            bits = 10.0 if to_the_tenth else 7.0 if _telling(same[0]) >= _PRECISE else 5.5
            words = f"même surface de {measure(same[0], 'm²')}"
            yield _Clue(bits, words, _NEIGHBOURS if to_the_tenth else 0)
        else:
            words = f"({number(living[0])} et {measure(living[1], 'm²')})"
            near, far = f"surfaces proches {words}", f"surfaces différentes {words}"
            yield _gap(living, _AREA_GAPS, near, far)

    # What a flat gives is the plot of its building, that all its neighbours share.
    is_flat = Kind.APARTMENT in (a.kind, b.kind)
    land = None if is_flat else _both("land_area", a, b)
    if land and land[0] == land[1]:
        yield _same_plot(land[0])
    elif land:
        words = f"({number(land[0])} et {measure(land[1], 'm²')})"
        near, far = f"terrains proches {words}", f"terrains différents {words}"
        yield _gap(land, _LAND_GAPS, near, far)

    # The plot that one gives may be the garden of the other, or missing from its facts.
    lands = _known("land_area", a), _known("land_area", b)
    livings = [area for area in (_known("living_area", a), _known("living_area", b)) if area]
    rest = _most_telling(
        area
        for area in (text_a.areas | {lands[0]}) & (text_b.areas | {lands[1]})
        if area and not lands[0] == lands[1] == area
        if not any(_is_near(area, living) for living in livings)
        if not (is_flat and area > max(livings, default=0))
    )
    if rest:
        bits = {area: max(0.0, log2(_telling(area)) - 1) for area in rest}
        proofs = fsum(bits[area] for area in rest if area >= _A_ROOM or area % 1)
        figures = " et ".join(measure(area, "m²") for area in rest[:2])
        words = f"mêmes mesures dans les deux annonces ({figures})"
        yield _Clue(min(9.5, fsum(bits.values())), words, _NEIGHBOURS if proofs >= 5 else 0)


def _same_plot(area: float) -> _Clue:
    words = f"même terrain de {measure(area, 'm²')}"
    if (telling := _telling(area)) < _PRECISE or area < _SMALL_PLOT:
        return _Clue(3.5, words)
    if area < 2 * _SMALL_PLOT:
        return _Clue(6.0, words, _NEIGHBOURS)
    bits = min(9.5, log2(telling) + 0.5)  # ten times as many plots of 620 m² as of 621
    return _Clue(bits, words, _LOOKALIKES if area >= _LARGE_PLOT else _NEIGHBOURS)


def _words(text_a: _Text, text_b: _Text, one_site: bool) -> Iterator[_Clue]:
    """What else the texts say. On a single site they are copied: only a difference counts."""
    if text_a.energy and text_b.energy and text_a.energy != text_b.energy:
        yield _Clue(-4.0, "dépenses d'énergie estimées différentes")
    if one_site:
        return
    if text_a.energy and text_a.energy == text_b.energy:
        cost = f"{number(text_a.energy[0])} à {euros(text_a.energy[1])} par an"
        yield _Clue(7.0, f"mêmes dépenses d'énergie estimées ({cost})", _LOOKALIKES)
    if details := sorted(text_a.details & text_b.details):
        bits = _ALIKE_DETAILS[min(len(details), len(_ALIKE_DETAILS) - 1)]
        yield _Clue(bits, f"mêmes détails ({', '.join(details[:3])})")
    if _same_sentences(text_a, text_b):
        yield _Clue(12.0, "mêmes phrases dans les deux annonces", _LOOKALIKES)


def says_the_same(one: str, other: str) -> bool:
    """Whether one listing was seen twice: its figures may have changed, and one of these
    descriptions may be a part of the other.

    Within one site, and only when nothing sets the two homes apart: then one pair in 7 000 of
    different ones gets here, measured on 260 000.
    """
    words = (
        [word for word in bare(text[:_LONGEST]).split() if word.isalpha()] for text in (one, other)
    )
    runs_a, runs_b = map(_runs, words)
    fewest = min(len(runs_a), len(runs_b))
    return fewest >= _FEW_LINES and len(runs_a & runs_b) >= _NEARLY_ALL * fewest


def _runs(words: list[str]) -> frozenset[str]:
    return frozenset(" ".join(words[i : i + _RUN]) for i in range(len(words) - _RUN + 1))


def _same_sentences(text_a: _Text, text_b: _Text) -> bool:
    fewest = min(len(text_a.runs), len(text_b.runs))
    return fewest >= _FEW_RUNS and len(text_a.runs & text_b.runs) >= _COPIED * fewest


def _known(name: str, facts: Facts) -> float | None:
    """None when the listing is silent, or beyond all sense."""
    value, (low, high) = getattr(facts, name), LIMITS[name]
    return value if value and low <= value <= high else None


def _both(name: str, a: Facts, b: Facts) -> tuple[float, float] | None:
    """What both listings say, the smaller first."""
    x, y = _known(name, a), _known(name, b)
    return (min(x, y), max(x, y)) if x and y else None


def _gap(
    both: tuple[float, float], gaps: tuple[tuple[float, float], ...], near: str, far: str
) -> _Clue:
    bits = next(bits for most, bits in gaps if (both[1] - both[0]) / both[1] <= most)
    return _Clue(bits, near if bits > 0 else far)


def _is_near(area: float, living: float) -> bool:
    """Whether a figure is about the whole home, and not about one of its rooms."""
    return abs(area - living) <= 0.04 * living


_STEPS = (1_000_000, 500_000, 100_000, 50_000, 10_000, 5_000, 1_000, 500, 100, 50, 10, 5, 1)


def _telling(figure: float) -> float:
    """How precise it looks: 812 for « 812 m² », 1 for « 500 m² », 11 237 for « 112,37 m² »."""
    cents = round(figure * 100)
    return cents / next(step for step in _STEPS if cents % step == 0)


def _most_telling(figures: Iterable[float]) -> list[float]:
    return sorted(figures, key=lambda figure: (-_telling(figure), figure))


# --- Texts ------------------------------------------------------------------------------------

_FIGURE = r"(?<![\w.,])(\d{1,3}(?:[ .\u00a0\u202f]\d{3}){1,2}|\d{1,6})(?:[.,](\d{1,2}))?\s{0,3}"
_AREA = re.compile(rf"{_FIGURE}m(?:²|2|[èe]tres? carr)", re.I)
_FROM_TO = re.compile(
    rf"{_FIGURE}(?:€|euros?)?\s{{0,3}}(?:et|[àa]|[-–])\s{{0,3}}{_FIGURE}(?:€|eur)", re.I
)


def _text(listing: ListingDraft) -> _Text:
    return _read(listing.title[:1_000], listing.description[:_LONGEST])


@lru_cache(maxsize=512)
def _read(title: str, description: str) -> _Text:
    written, alone = f"{title}\n{description}", bare(description)
    plain = f" {bare(title)} {alone} "
    areas = {_value(*found.groups()) for found in _AREA.finditer(written)}
    words = alone.split()
    return _Text(
        written=written,
        plain=plain,
        description=alone,
        runs=_runs(words),
        areas=frozenset(areas if len(areas) <= _TOO_MANY else ()),
        energy=_energy(written),
        details=frozenset(
            name for name, words in _DETAILS.items() if any(f" {word}" in plain for word in words)
        ),
    )


def _energy(text: str) -> tuple[float, float] | None:
    """« Dépenses annuelles d'énergie estimées entre 1 230 € et 1 730 € »: the same two figures at
    every agency, for they come from one diagnosis."""
    for found in _FROM_TO.finditer(text):
        low, high = _value(found[1], found[2]), _value(found[3], found[4])
        before = text[max(0, found.start() - 200) : found.start()].lower()
        if 100 <= low < high <= 2 * low and ("nerg" in before or "annuel" in before):
            return low, high
    return None


def _value(whole: str, cents: str | None) -> float:
    return float(f"{re.sub(r'[^0-9]', '', whole)}.{cents or 0}")
