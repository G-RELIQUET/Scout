"""Each criterion held against a listing: met, not met or not stated, and why.

No network, no database, no Claude: the same listing always gives the same verdict.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, NamedTuple

from scout.core.criteria import (
    CRITERIA,
    Between,
    Communes,
    Criterion,
    FloorRange,
    FromFloor,
    Level,
    NoneOf,
    OneOf,
    Present,
    Search,
    Trip,
    WantedOrRefused,
    Within,
    Words,
    WorstClass,
)
from scout.core.french import bare, euros, percent
from scout.core.geo import Town, Towns, distance
from scout.core.listing import (
    LABELS,
    EnergyClass,
    Fact,
    Facts,
    Heating,
    Kind,
    Listing,
    Newness,
    Origin,
    Risk,
    Transaction,
    strongest,
)
from scout.core.market import NoMarket, market_of
from scout.core.mentions import mention
from scout.core.public import Known
from scout.core.risks import place_of
from scout.core.scope import Scope, town_at, zone_of
from scout.core.travel import Reach, address_of, ride_of
from scout.core.verdict import Finding, Judgment, Verdict, decide, rank_of, trip_key
from scout.search import reasons
from scout.search.reasons import Choices, Scale, listed, quoted, rank, storey

_NOTHING = Known()
_PLURAL = re.compile(r"(?<=\w{3})s\b|(?<=[aeo]u)x\b")  # neither « bus » nor « prix »


def scope_of(searches: list[Search], towns: Towns, reaches: Mapping[str, Reach]) -> Scope:
    """What these searches ask of a site. ``reaches``: see ``zone_of``."""
    return Scope(tuple(zone_of(search, towns, reaches) for search in searches))


def nowhere(searches: list[Search], scope: Scope) -> list[str]:
    """A sentence for each of these searches that ``scope`` leaves without any town."""
    return [
        f"La recherche « {search.name} » ne couvre aucune commune. Vérifiez ses villes, son rayon,"
        " ses trajets et ses communes exclues."
        for search, zone in zip(searches, scope.zones, strict=True)
        if not zone.towns
    ]


def highest_price(search: Search) -> float | None:
    """What it accepts to pay, its margin included. None when it sets no limit."""
    price = _set(search, "price")
    if price is None or price.maximum is None:
        return None
    margin = _set(search, "price_margin")
    return _with_margin(price.maximum, (margin and margin.maximum) or 0)


def _set(search: Search, key: str) -> Any:
    """The setting of this criterion. None when it is ignored, or not there at all."""
    criterion = search.get(key)
    return criterion.setting if criterion and criterion.level is not Level.IGNORED else None


def judge(
    search: Search, listing: Listing, towns: Towns, now: datetime, public: Known = _NOTHING
) -> Verdict:
    """What Scout concludes, with one ``Judgment`` per criterion and per trip the user set.

    General rules
    - Ignored criteria leave no judgment, nor do the trips that are only shown. The others
      come in the order of ``rank_of``.
    - The value is the one of ``listing.known``. The judgment takes the origin and the
      quote of the fact that gave it.
    - Not stated is ``UNKNOWN``, never « no ». Except where the kind makes the question
      meaningless: a plot of land has no rooms and no energy class, a house no floor
      and no lift. The criterion is then met, and the reason says so. A house that
      states no condominium fees has none.
    - Not stated by any field, but the text speaks of it, and Claude has not read it yet:
      ``UNKNOWN`` too, with the sentence for quote. The user is told where to look.
    - ``strict`` is passed on only once Scout has looked everywhere: the page was read,
      and its description too (``read_at``) when the criterion may be settled there.
      Before that, silence proves nothing. A page that could not be read proves nothing
      either: see ``Listing.page_read``.
    - A rental is always discarded: until rentals are supported, Scout only looks for
      homes to buy, and the form does not ask.
    - Every choice of a list ticked, for something that a home always is, old or new for
      instance: silence is then met.
    - Reasons are for the user, in French, one short sentence without a full stop, with
      the figure of the listing then what was asked: « 92 m² pour 80 m² demandés »,
      « 372 000 €, au-dessus de 350 000 € », « Étage non précisé ».

    By criterion
    - ``cities`` and ``radius``, both required: either is enough, and there is only one
      judgment, for the one that is met, else for ``radius``. Several possible towns that
      disagree: unknown. A district fits its city; a city whose district is asked for is
      unknown.
    - ``radius`` is measured from the position of the listing, else from the centre of its
      town, and the reason says « environ ». In the very town of the address, a centre
      that is too far proves nothing: unknown. ``excluded_cities`` is met elsewhere.
    - ``price`` includes the margin when ``price_margin`` is set and not ignored:
      « 361 000 €, dans la marge de 5 % ». ``price_margin`` itself leaves no judgment.
    - ``price_per_m2``: from the price and the living area, else the land area for a plot.
    - ``price_drop``: met when the last price is lower than the one before.
    - ``rooms``, when only the bedrooms are known: met by one less. No home has nothing else.
    - ``garden`` is met by a garden, a garden area, or a house with land when no garden
      area is asked. When one is, and the house only states its land: not met by a land
      too small for this garden, met by one that still leaves as much once the living
      area is taken off. ``parking`` counts ``parking_spaces``: one is enough, unless a
      number is asked. « Garage : oui » tells of one at least: unknown for two.
    - ``newness``: a home built more than five years ago is no new one, for the tax office
      either.
    - ``orientations``, ``views``, ``heating``: one value in common is enough. An energy says
      nothing of « collectif », nor the reverse. ``sale_forms`` and ``risks``: one value in
      common is too much, and another one leaves the question open. An empty set is a
      known « none ». An agency always names a sale that isn't ordinary: a description
      without a word of what is excluded meets ``sale_forms``. So does one that Claude has
      read without finding any, unless « viager » or « enchères » is written there: unknown.
      Unknown too when Claude sees one in words that don't settle it (``sale_unsure``).
      « Sans vis-à-vis » says nothing of a « vue dégagée », nor the reverse: unknown.
    - ``words``: whole words, without case nor accents (``bare``), in the title and the
      description. No forbidden one, and every required one, in the singular or in the
      plural. Without a description to read, only a forbidden word in the title settles
      the question.
    - ``with_photos``: ``photos`` or ``photo_count``. None of them is a « no » only once
      the page was read.
    - ``age``: from ``published_at``, else from ``first_seen_at``. The latter is only the
      latest possible date for a listing of the starting stock: too old is not met, else
      unknown.
    - ``risks``: what the report of the State says of the very place, when it is known. For
      the whole town only, a risk that is somewhere in it is unknown. ``market_gap``: from
      the recent sales of the town, a price below them is always met.
    - A trip: from the position, else from the centre of the town, and the reason says
      « environ ». Too close to the limit to tell without the address: unknown.
    - What a public service has not said yet is unknown, and ``strict`` waits for it.

    The outcome is ``decide(judgments)``. The score and the summary stay None.
    """
    known = listing.known
    margin = _set(search, "price_margin")
    case = _Case(
        listing=listing,
        known=known,
        facts=strongest(listing.facts),
        places=towns.of(known),
        towns=towns,
        now=now,
        margin=margin and margin.maximum,
        public=public,
    )
    asked = [c for c in search.criteria if c.level is not Level.IGNORED and c.key != "price_margin"]
    if known.transaction is Transaction.RENT and all(c.key != "transaction" for c in asked):
        asked.append(_ONLY_SALES)
    judgments = {c.key: _judge_one(c, case) for c in asked}
    if {"cities", "radius"} <= {c.key for c in asked if c.level is Level.REQUIRED}:
        judgments["radius"] = _either(judgments.pop("cities"), judgments["radius"])
    trips = [_judge_trip(one, case) for one in search.trips if one.level is not Level.IGNORED]
    found = sorted([*judgments.values(), *trips], key=lambda one: rank_of(one.key))
    return Verdict(decide(found), tuple(found))


# --- One criterion ----------------------------------------------------------------

_TRUST = {origin: place for place, origin in enumerate(Origin)}  # 0 for the most trusted
_FINDING = {True: Finding.MET, False: Finding.NOT_MET, None: Finding.UNKNOWN}
_ONLY_SALES = Criterion("transaction", Level.REQUIRED, OneOf(frozenset({Transaction.SALE})))


@dataclass(frozen=True, slots=True, kw_only=True)
class _Case:
    """A listing, ready to be held against any criterion."""

    listing: Listing
    known: Facts
    facts: Mapping[str, Fact]  # those that ``known`` is made of
    places: tuple[Town, ...]  # every town it may be in
    towns: Towns
    now: datetime
    margin: float | None  # % above the maximum price
    public: Known  # what the public services have said so far

    @property
    def placed_by(self) -> tuple[str, ...]:
        """The facts that ``places`` comes from. See ``Towns.of``."""
        insee = self.known.insee
        return ("insee",) if insee and self.towns.get(insee) else ("city", "postcode")

    def looked_everywhere(self, key: str) -> bool:
        """Nothing is left to read: what isn't stated by now never will be.

        A missing description is not a silent one: Scout may have failed to find it.
        """
        read = self.listing.read_at is not None
        return self.listing.page_read and (read or not CRITERIA[key].described)

    @property
    def text(self) -> str:
        return f"{self.listing.title}\n{self.listing.description}"

    def mention(self, *of: str) -> str | None:
        """The sentence that speaks of it. What Claude did not find there is not there."""
        return None if self.listing.read_at else mention(self.text, *of)


class _Answer(NamedTuple):
    met: bool | None  # None: it can't be told
    reason: str
    by: tuple[str, ...] = ()  # the facts it rests on
    quote: str | None = None  # else the one of these facts
    is_final: bool = True  # False: Scout has yet to ask, its silence proves nothing


_Rule = Callable[[Any, _Case], _Answer | None]
"""Holds a listing against a setting. None when the listing says nothing of the matter."""


def _judge_one(criterion: Criterion, case: _Case) -> Judgment:
    kind = case.known.kind
    if criterion.key in _MEANINGLESS.get(kind, ()):
        answer = _Answer(True, f"ne concerne pas les {LABELS[kind]}s", ("kind",))
    else:
        rule = _RULES[criterion.key]
        answer = rule(criterion.setting, case) or _silence(criterion, case)
    # A listing is not to blame for what Scout has not looked for yet.
    strict = criterion.strict and answer.is_final and case.looked_everywhere(criterion.key)
    return _written(criterion.key, criterion.level, answer, case, strict=strict)


def _judge_trip(trip: Trip, case: _Case) -> Judgment:
    reach = case.public.reaches.get(address_of(trip))
    if reach is None:
        answer = _Answer(None, "temps de trajet pas encore connu", is_final=False)
    elif (ride := ride_of(case.known, case.towns, trip, reach)) is None:
        answer = _somewhere(case) or _Answer(None, reasons.SILENCE["radius"])
    else:
        by = ("latitude", "longitude") if case.known.latitude is not None else case.placed_by
        met = None if trip.minutes is None else ride.within(trip.minutes)
        answer = _Answer(met, reasons.ride(trip, ride), by)
    strict = trip.strict and answer.is_final and case.looked_everywhere("radius")
    return _written(trip_key(trip.name), trip.level, answer, case, strict=strict)


def _written(key: str, level: Level, answer: _Answer, case: _Case, *, strict: bool) -> Judgment:
    given = [case.facts[name] for name in answer.by if name in case.facts]
    weakest = max(given, key=lambda fact: _TRUST[fact.origin], default=None)
    return Judgment(
        key=key,
        level=level,
        finding=_FINDING[answer.met],
        reason=answer.reason[:1].upper() + answer.reason[1:],
        strict=strict,
        origin=weakest.origin if weakest else None,
        quote=answer.quote or (weakest.quote if weakest else None),
    )


def _silence(criterion: Criterion, case: _Case) -> _Answer:
    key = criterion.key
    if key in _ALWAYS_ONE_OF and criterion.setting.values >= set(criterion.spec.options):
        return _Answer(True, reasons.WHATEVER)
    if said := case.mention(key):
        return _Answer(None, reasons.to_read(key), quote=said)
    return _Answer(None, reasons.SILENCE[key])


def _either(cities: Judgment, radius: Judgment) -> Judgment:
    """The towns and the circle add up, so that one judgment speaks for both."""
    if cities.finding is Finding.MET:
        return cities
    if cities.finding is Finding.UNKNOWN and radius.finding is Finding.NOT_MET:
        return replace(cities, key="radius")  # out of the circle, but maybe in one of the towns
    return radius


# --- Settled by one fact ----------------------------------------------------------


def _from(fact: str, hold: Callable[[Any, Any, Any], tuple[bool | None, str]], words: Any) -> _Rule:
    """The rule that holds this fact against the setting, and tells it in these words."""

    def rule(asked: Any, case: _Case) -> _Answer | None:
        value = getattr(case.known, fact)
        return None if value is None else _Answer(*hold(asked, value, words), (fact,))

    return rule


def _between(
    asked: Between, value: float, scale: Scale, said: str | None = None
) -> tuple[bool, str]:
    """``said`` replaces what the scale says of the value."""
    said, low, high = said or scale.say(value), asked.minimum, asked.maximum
    if low is not None and value < low:
        return False, f"{said}, {scale.fill(scale.too_little, low)}"
    if high is not None and value > high:
        return False, f"{said}, {scale.fill(scale.too_much, high)}"
    if low and high is not None and low < high:
        return True, f"{said}, {scale.between.format(scale.limit(low), scale.limit(high))}"
    if low:
        return True, f"{said} {scale.fill(scale.enough, low)}"
    return True, said if high is None else f"{said} {scale.fill(scale.not_too_much, high)}"


def _one_of(asked: OneOf, value: Any, choices: Choices) -> tuple[bool, str]:
    """For a single value, or for a set that needs only one in common."""
    held = value if isinstance(value, frozenset) else {value}
    if held.isdisjoint(asked.values):
        return False, f"{choices.say(held)}, {choices.ask(asked.values)}"
    return True, choices.say(held)


def _none_of(asked: NoneOf, held: frozenset[str], choices: Choices) -> tuple[bool | None, str]:
    if unwanted := held & asked.values:
        return False, f"{choices.say(unwanted)}, que vous excluez"
    if held:
        return None, f"{choices.say(held)}, {choices.leave_open(asked.values)}"
    return True, choices.none


def _some(asked: Present, held: frozenset[str], choices: Choices) -> tuple[bool, str]:
    return bool(held), choices.say(held)


def _yes_no(
    asked: Present | WantedOrRefused, has: bool, words: tuple[str, str]
) -> tuple[bool, str]:
    yes, no = words
    if isinstance(asked, WantedOrRefused) and not asked.wanted:
        return not has, f"{yes}, que vous refusez" if has else no
    return has, yes if has else no


def _no_worse(asked: WorstClass, letter: EnergyClass, name: str) -> tuple[bool, str]:
    if letter == asked.worst:
        return True, f"{name} {letter}, comme demandé"
    better = "mieux" if letter < asked.worst else "moins bien"
    return letter < asked.worst, f"{name} {letter}, {better} que le {asked.worst} demandé"


# --- Settled by more --------------------------------------------------------------


def _where(case: _Case) -> str:
    """« Saint-Herblain ou Nantes », with three names at most."""
    names = list(dict.fromkeys(town.name for town in case.places))
    return f"{', '.join(names[:3])}…" if len(names) > 3 else listed(names, "ou")


def _somewhere(case: _Case) -> _Answer | None:
    """Why the place of the listing doesn't settle the question."""
    written = case.known.city or case.known.postcode
    if len(case.places) > 1:
        reason = f"commune incertaine : {_where(case)}"
    elif case.places:
        reason = f"{_where(case)}, sans plus de précision"
    elif written:
        reason = f"commune non reconnue : {written}"
    else:
        return None
    return _Answer(None, reason, case.placed_by)


def _inside(asked: Communes, case: _Case) -> bool | None:
    """Whether the listing is in one of these towns. None when it only may be."""
    codes = [commune.insee for commune in asked.communes]
    places = {town.insee for town in case.places}
    if places and places <= case.towns.covering(codes):
        return True
    return False if places and places.isdisjoint(case.towns.reachable(codes)) else None


def _cities(asked: Communes, case: _Case) -> _Answer | None:
    inside = _inside(asked, case)
    if inside is None:
        return _somewhere(case)
    reason = _where(case) if inside else f"{_where(case)}, hors des villes choisies"
    return _Answer(inside, reason, case.placed_by)


def _excluded_cities(asked: Communes, case: _Case) -> _Answer | None:
    inside = _inside(asked, case)
    if inside is None:
        return _somewhere(case)
    why = "que vous excluez" if inside else "hors des communes exclues"
    return _Answer(not inside, f"{_where(case)}, {why}", case.placed_by)


def _radius(asked: Within, case: _Case) -> _Answer | None:
    center, limit, known = asked.center, asked.kilometers, case.known

    def away(spot: Facts | Town) -> float:
        return distance(center.latitude, center.longitude, spot.latitude, spot.longitude)

    if known.latitude is not None and known.longitude is not None:
        by, spots, parts = ("latitude", "longitude"), [away(known)], []
    else:
        by, spots = case.placed_by, [away(town) for town in case.places]
        # A listing in one of its districts may only name the city.
        codes = case.towns.covering([town.insee for town in case.places])
        parts = [away(case.towns.get(code)) for code in codes]
        home = town_at(center, case.towns)
        if home and home.insee in codes:  # some of it is next to the address
            parts.append(0)
    if not spots or max(spots) > limit >= min([*spots, *parts]):
        return _somewhere(case)
    # The farthest when they are all in the circle, the nearest when they are all out.
    far = max(spots) if max(spots) <= limit else min(spots)
    shown = reasons.rounded(far, limit) or min(1, limit)
    said = f"{reasons.DISTANCE.say(shown)} depuis {center.label}"
    return _Answer(*_between(Between(maximum=limit), far, reasons.DISTANCE, said), by)


def _price(asked: Between, case: _Case) -> _Answer | None:
    price, margin = case.known.price, case.margin
    if price is None:
        return None
    met, reason = _between(asked, price, reasons.PRICE)
    if margin and asked.maximum is not None and price > asked.maximum:
        met = price <= _with_margin(asked.maximum, margin)
        within = f"la marge de {percent(margin)}"
        reason = f"{euros(price)}, dans {within}" if met else f"{reason} et de {within}"
    return _Answer(met, reason, ("price",))


def _with_margin(price: float, percentage: float) -> float:
    """Rounded: 330 000 € and 0,1 % would otherwise stop just under 330 330 €."""
    return round(price * (100 + percentage) / 100, 2)


def _price_per_m2(asked: Between, case: _Case) -> _Answer | None:
    known = case.known
    name = "land_area" if known.kind is Kind.LAND and not known.living_area else "living_area"
    area = getattr(known, name)
    if known.price is None or not area:
        return None
    figure, scale = known.price / area, reasons.PRICE_PER_M2
    said = scale.say(reasons.rounded(figure, asked.maximum))
    return _Answer(*_between(asked, figure, scale, said), ("price", name))


def _price_drop(asked: Present, case: _Case) -> _Answer | None:
    prices = [point.price for point in case.listing.prices[-2:]]
    if len(prices) == 2 and prices[1] < prices[0]:
        reason = f"prix passé de {euros(prices[0])} à {euros(prices[1])}"
        return _Answer(True, reason, ("price",))
    if prices or case.known.price is not None:
        return _Answer(False, "pas de baisse de prix", ("price",))
    return None


def _condo_fees(asked: Between, case: _Case) -> _Answer | None:
    fees = case.known.condo_fees
    if fees is not None:
        return _Answer(*_between(asked, fees, reasons.CONDO_FEES), ("condo_fees",))
    if case.known.kind in _OWNED_WHOLE:
        return _Answer(True, "aucune charge de copropriété annoncée", ("kind",))
    return None


def _newness(asked: OneOf, case: _Case) -> _Answer | None:
    newness, year = case.known.newness, case.known.year_built
    if newness is not None:
        return _Answer(*_one_of(asked, newness, reasons.NEWNESS), ("newness",))
    if year is None or year >= case.now.year - 5:
        return None
    said = reasons.YEAR_BUILT.say(year)
    if Newness.EXISTING in asked.values:
        return _Answer(True, said, ("year_built",))
    return _Answer(False, f"{said}, {reasons.NEWNESS.ask(asked.values)}", ("year_built",))


def _sale_forms(asked: NoneOf, case: _Case) -> _Answer | None:
    held, listing, stated = case.known.sale_forms, case.listing, None
    if held is not None:
        stated = _Answer(*_none_of(asked, held, reasons.SALE_FORMS), ("sale_forms",))
    settled = stated is not None and stated.met is not None
    refused = settled and not stated.met
    if not refused and asked.values & (case.known.sale_unsure or frozenset()):
        return _Answer(None, reasons.to_read("sale_forms"), ("sale_unsure",))
    if (settled and held) or not listing.description.strip():
        return stated
    # Once read, Claude's silence settles it, but against « viager » or « vendu loué ».
    if said := mention(case.text, *asked.values, outright=listing.read_at is not None):
        return _Answer(None, reasons.to_read("sale_forms"), quote=said)
    return stated if settled else _Answer(True, reasons.NOT_A_WORD)


def _views(asked: OneOf, case: _Case) -> _Answer | None:
    held = case.known.views
    if held is None:
        return None
    met, reason = _one_of(asked, held, reasons.VIEWS)
    if held and not met:
        met, reason = None, f"{reasons.VIEWS.say(held)}, {reasons.VIEWS.leave_open(asked.values)}"
    return _Answer(met, reason, ("views",))


def _parking(asked: Present, case: _Case) -> _Answer | None:
    spaces, some = case.known.parking_spaces, case.known.parking
    if some and not spaces:
        if (asked.minimum or 1) <= 1:
            return _Answer(True, "stationnement", ("parking",))
        return _Answer(None, "stationnement, nombre de places non précisé", ("parking",))
    if spaces is None:
        return _Answer(False, "pas de stationnement", ("parking",)) if some is False else None
    if asked.minimum is None:
        return _Answer(spaces > 0, reasons.PARKING.say(spaces), ("parking_spaces",))
    limits = Between(minimum=asked.minimum)
    return _Answer(*_between(limits, spaces, reasons.PARKING), ("parking_spaces",))


def _heating(asked: OneOf, case: _Case) -> _Answer | None:
    """Its energy, and whether the building shares it: a listing often tells only one."""
    held, shared = case.known.heating, frozenset({Heating.COLLECTIVE})
    if held is None:
        return None
    met, reason = _one_of(asked, held, reasons.HEATING)
    if held and not met:
        if held == shared:
            met, reason = None, "chauffage collectif, énergie non précisée"
        elif shared <= asked.values:
            met, reason = None, f"{reasons.HEATING.say(held)}, sans dire s'il est collectif"
    return _Answer(met, reason, ("heating",))


def _rooms(asked: Between, case: _Case) -> _Answer | None:
    rooms, bedrooms = case.known.rooms, case.known.bedrooms
    if rooms is not None:
        return _Answer(*_between(asked, rooms, reasons.ROOMS), ("rooms",))
    if not bedrooms or asked.maximum is not None or bedrooms + 1 < (asked.minimum or 0):
        return None
    least = f"soit {reasons.ROOMS.say(bedrooms + 1)} au moins"
    return _Answer(True, f"{reasons.BEDROOMS.say(bedrooms)}, {least}", ("bedrooms",))


def _garden(asked: Present, case: _Case) -> _Answer | None:
    known = case.known
    if known.garden_area:
        limits, scale = Between(minimum=asked.minimum), reasons.GARDEN_AREA
        return _Answer(*_between(limits, known.garden_area, scale), ("garden_area",))
    if known.garden is False:
        return _Answer(False, "pas de jardin", ("garden",))
    if known.garden and not asked.minimum:
        return _Answer(True, "jardin", ("garden",))
    if known.kind is Kind.HOUSE and known.land_area:
        land, by = reasons.LAND_AREA.say(known.land_area), ("kind", "land_area")
        if not asked.minimum:
            return _Answer(True, land, by)
        # The house takes its share of the land: at most its living area, or nearly.
        left = known.land_area - known.living_area if known.living_area else 0
        if known.land_area < asked.minimum or left >= asked.minimum:
            limits, scale = Between(minimum=asked.minimum), reasons.LAND_FOR_GARDEN
            by = by if left < asked.minimum else (*by, "living_area")
            return _Answer(*_between(limits, known.land_area, scale), by)
        return _Answer(None, f"{land}, surface du jardin non précisée", by)
    return _Answer(None, "jardin, surface non précisée", ("garden",)) if known.garden else None


def _floor(asked: FloorRange, case: _Case) -> _Answer | None:
    floor, top = case.known.floor, case.known.top_floor
    if floor is None:
        if top is False and asked.top_floor:
            return _Answer(False, "pas au dernier étage", ("top_floor",))
        if top and asked == FloorRange(top_floor=True):
            return _Answer(True, "dernier étage", ("top_floor",))
        return _Answer(None, "dernier étage, sans dire lequel", ("top_floor",)) if top else None
    said = f"{rank(floor)} et dernier étage" if top and floor > 0 else storey(floor)
    by = ("floor", "top_floor") if top else ("floor",)
    if asked.not_ground_floor and floor <= 0:
        return _Answer(False, f"{said}, étage demandé", by)
    met, reason = _between(Between(asked.minimum, asked.maximum), floor, reasons.FLOOR, said)
    if met and asked.top_floor and not top:
        if top is None:
            return _Answer(None, f"{said}, sans dire si c'est le dernier", by)
        return _Answer(False, f"{said}, dernier étage demandé", ("floor", "top_floor"))
    return _Answer(met, reason, by)


def _lift(asked: FromFloor, case: _Case) -> _Answer | None:
    floor, lift = case.known.floor, case.known.lift
    if lift:
        return _Answer(True, "ascenseur", ("lift",))
    if floor is None:
        if lift is None:
            return None
        if asked.floor <= 0:
            return _Answer(False, "pas d'ascenseur", ("lift",))
        return _Answer(None, "pas d'ascenseur, étage non précisé", ("lift",))
    needed, since = floor >= asked.floor, f"demandé à partir du {rank(asked.floor)}"
    if lift is False:
        return _Answer(not needed, f"{storey(floor)} sans ascenseur, {since}", ("floor", "lift"))
    if needed:
        return _Answer(None, f"{storey(floor)}, ascenseur non précisé", ("floor",))
    return _Answer(True, f"{storey(floor)}, ascenseur {since}", ("floor",))


def _words(asked: Words, case: _Case) -> _Answer | None:
    listing = case.listing
    # The bar keeps an expression from starting in the title and ending in the description.
    text = f" {bare(listing.title)} | {bare(listing.description)} "

    if unwanted := [w for w in asked.forbidden if bare(w) and f" {bare(w)} " in text]:
        s = "s" if len(unwanted) > 1 else ""
        return _Answer(False, f"contient {quoted(unwanted, 'et')}, mot{s} interdit{s}")
    if not listing.page_read:
        return None
    text = _singular(text)
    missing = [w for w in asked.required if bare(w) and f" {_singular(bare(w))} " not in text]
    if not listing.description.strip() and (missing or asked.forbidden):
        return None  # maybe Scout failed to find it
    if missing:
        s = "s" if len(missing) > 1 else ""
        return _Answer(False, f"ne contient pas {quoted(missing, 'ni')}, mot{s} obligatoire{s}")
    if not asked.required:
        return _Answer(True, "aucun mot interdit")
    said = f"contient {quoted(asked.required, 'et')}"
    return _Answer(True, f"{said}, aucun mot interdit" if asked.forbidden else said)


def _singular(text: str) -> str:
    """« deux garages » as « garage » would be found in it. Only good for comparing."""
    return _PLURAL.sub("", text)


def _with_photos(asked: Present, case: _Case) -> _Answer | None:
    count = max(case.known.photo_count or 0, len(case.listing.photos))
    if not count and not case.listing.page_read:
        return None
    return _Answer(count > 0, reasons.PHOTOS.say(count), ("photo_count",))


def _age(asked: Between, case: _Case) -> _Answer | None:
    listing = case.listing
    days = max((case.now - (listing.published_at or listing.first_seen_at)).days, 0)
    said = None
    if listing.published_at is None and listing.starting_stock:
        # Already online on the first pass, nobody knows since when.
        if asked.maximum is None or days <= asked.maximum:
            return None
        said = f"en ligne depuis au moins {reasons.days(days)}"
    return _Answer(*_between(asked, days, reasons.AGE, said))


# --- Settled by the public services -----------------------------------------------


def _risks(asked: NoneOf, case: _Case) -> _Answer:
    place = place_of(case.known, case.towns)
    if place is None:
        return _somewhere(case) or _Answer(None, reasons.SILENCE["excluded_cities"])
    report = case.public.dangers.get(place)
    if report is None:
        return _Answer(None, "risques pas encore demandés à l'État", is_final=False)
    wanted = [report.asked.get(risk) for risk in Risk if risk in asked.values]
    if there := [one for one in wanted if one and one.here]:
        return _Answer(False, f"{reasons.dangers(there)}, que vous excluez")
    if maybe := [one for one in wanted if one and one.here is None]:
        return _Answer(None, f"{reasons.dangers(maybe)}, à vérifier à l'adresse exacte")
    if None in wanted:
        return _Answer(None, "l'État n'en dit rien à cet endroit")
    return _Answer(True, "aucun de ceux que vous excluez")


def _market_gap(asked: Between, case: _Case) -> _Answer:
    market, most = market_of(case.known, case.towns, case.public.sales), asked.maximum or 0
    if isinstance(market, NoMarket):
        why = market.reason.rstrip(".")
        return _Answer(None, why[:1].lower() + why[1:], is_final=market.lasting)
    met = round(market.gap * 100, 2) <= most
    return _Answer(met, reasons.gap(market.gap, most), ("price", "living_area"))


# --- The list ---------------------------------------------------------------------

_ALWAYS_ONE_OF = ("newness", "condition", "seller")
"""What every home is, one way or another, even when its listing says nothing of it."""

_OWNED_WHOLE = (Kind.HOUSE, Kind.LAND, Kind.BUILDING)  # no condominium, unless they state its fees
_MEANINGLESS: Mapping[Kind | None, frozenset[str]] = {
    Kind.HOUSE: frozenset({"floor", "lift"}),
    Kind.APARTMENT: frozenset({"detached"}),
    Kind.BUILDING: frozenset({"detached", "floor", "lift"}),
    Kind.LAND: frozenset(
        {
            "detached",
            "newness",
            "condition",
            "living_area",
            "rooms",
            "bedrooms",
            "bathrooms",
            "single_level",
            "garden",
            "outdoor_spaces",
            "pool",
            "parking",
            "storage_rooms",
            "floor",
            "lift",
            "energy_class",
            "ghg_class",
            "heating",
            "year_built",
        }
    ),
}
"""What can't be asked of each kind, even when its listing says something about it."""

_RULES: Mapping[str, _Rule] = {
    "transaction": _from("transaction", _one_of, reasons.TRANSACTION),
    "kind": _from("kind", _one_of, reasons.KIND),
    "detached": _from("detached", _yes_no, reasons.DETACHED),
    "newness": _newness,
    "condition": _from("condition", _one_of, reasons.CONDITION),
    "sale_forms": _sale_forms,
    "cities": _cities,
    "radius": _radius,
    "excluded_cities": _excluded_cities,
    "price": _price,
    "price_per_m2": _price_per_m2,
    "price_drop": _price_drop,
    "condo_fees": _condo_fees,
    "living_area": _from("living_area", _between, reasons.LIVING_AREA),
    "land_area": _from("land_area", _between, reasons.LAND_AREA),
    "rooms": _rooms,
    "bedrooms": _from("bedrooms", _between, reasons.BEDROOMS),
    "bathrooms": _from("bathrooms", _between, reasons.BATHROOMS),
    "single_level": _from("single_level", _yes_no, reasons.SINGLE_LEVEL),
    "garden": _garden,
    "outdoor_spaces": _from("outdoor_spaces", _some, reasons.OUTDOOR_SPACES),
    "pool": _from("pool", _yes_no, reasons.POOL),
    "orientations": _from("orientations", _one_of, reasons.ORIENTATIONS),
    "views": _views,
    "parking": _parking,
    "storage_rooms": _from("storage_rooms", _some, reasons.STORAGE_ROOMS),
    "floor": _floor,
    "lift": _lift,
    "energy_class": _from("energy_class", _no_worse, "DPE"),
    "ghg_class": _from("ghg_class", _no_worse, "GES"),
    "heating": _heating,
    "year_built": _from("year_built", _between, reasons.YEAR_BUILT),
    "risks": _risks,
    "market_gap": _market_gap,
    "seller": _from("seller", _one_of, reasons.SELLER),
    "words": _words,
    "with_photos": _with_photos,
    "age": _age,
}
"""How to judge each criterion."""
