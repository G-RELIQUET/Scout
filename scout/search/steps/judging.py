"""Step 4: each home held against the searches, as they are at that very moment."""

import logging
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from threading import Lock
from types import MappingProxyType
from typing import NamedTuple

from scout.core.criteria import Level, Search, Trip
from scout.core.french import about
from scout.core.home import as_one
from scout.core.home import lowered as fallen
from scout.core.listing import Channel, Listing
from scout.core.public import Known, Service
from scout.core.scope import Scope, awaited, zone_of
from scout.core.travel import Reach, address_of, questions
from scout.core.verdict import Finding, Judgment, Opinion, Outcome, Verdict, trip_key
from scout.search.rules import highest_price, nowhere, scope_of
from scout.search.scoring import Silence, scored
from scout.search.sources.base import Target
from scout.search.steps.kit import Kit, aside

log = logging.getLogger(__name__)

_BATCH = 500


# The user may change a search in the middle of a pass. One after the other, each judge reads
# the searches and the facts, then writes: the last to write is also the last to have read.
_ONE_AT_A_TIME = Lock()


async def judge_again(kit: Kit) -> int:
    """Hold every home for sale against every active search. Returns how many verdicts changed.

    Done at the end of a pass, because the age of a listing changes by itself, and as
    soon as a search is modified: from the facts already stored, without opening a page.
    A home outside the zone of a search doesn't concern it, and gets no verdict.
    Works in a thread, by batches: the loop goes on beating.
    """
    changed, last = 0, 0
    while last is not None:
        more, last = await aside(_judge_batch, kit, last)
        changed += more
    return changed


def judge_property(kit: Kit, property_id: int) -> None:
    """Hold one home against every active search, on all that its listings say of it.

    The property of a listing that was put with others leads to the one where they are.
    """
    with _ONE_AT_A_TIME:
        estate = kit.store.board.estate(property_id)
        _judge(kit, [] if estate is None else [estate.listings])


def for_sale(listings: Iterable[Listing]) -> list[Listing]:
    """Those still online: the only ones that speak for their home."""
    return [one for one in listings if one.withdrawn_at is None]


class Wanted(NamedTuple):
    """What the active searches ask of the sites."""

    scope: Scope
    lost: list[str]  # a sentence for each search that asks for nothing, as the user has set it
    waiting: list[str]  # and for each one that will begin by itself, once its trips are known
    unknown: list[str]  # and for each trip that the IGN can't tell, of those that look anyway


def look_for(kit: Kit, searches: Sequence[Search]) -> Wanted:
    reaches = _reaches(kit, searches)
    late = [(one, trips) for one in searches if (trips := awaited(one, reaches))]
    ready = [one for one in searches if not awaited(one, reaches)]
    scope = scope_of(ready, kit.towns, reaches)
    unknown = [one for search in ready for one in _never_known(kit, search, reaches)]
    wanted = Wanted(scope, nowhere(ready, scope), [], unknown)
    for search, trips in late:
        is_lost, why = _why_it_waits(kit, trips)
        sentence = f"La recherche « {search.name} » attend ses temps de trajet{why}"
        (wanted.lost if is_lost else wanted.waiting).append(sentence)
    return wanted


def _never_known(kit: Kit, search: Search, reaches: Mapping[str, Reach]) -> Iterable[str]:
    """The homes would all be « à vérifier » for this trip, and nobody would know why."""
    for trip in search.trips:
        if trip.level is not Level.REQUIRED or not trip.minutes or address_of(trip) in reaches:
            continue
        if problems := kit.store.public.problems(Service.TRIPS, questions(trip).values()):
            why = about(f"« {trip.name} »", next(iter(problems.values())))
            yield f"La recherche « {search.name} » ne peut pas vérifier un trajet. {why}"


def _why_it_waits(kit: Kit, trips: Iterable[Trip]) -> tuple[bool, str]:
    """The end of the sentence, and whether nothing will come of it until the user acts."""
    state = kit.store.sources.services().get(Service.TRIPS)
    if state is not None and not state.enabled:
        return True, ", et vous les avez coupés dans « Sources ». Scout ne cherche rien pour elle."
    for trip in trips:
        if problems := kit.store.public.problems(Service.TRIPS, questions(trip).values()):
            return True, f". {about(f'« {trip.name} »', next(iter(problems.values())))}"
    if state is not None and state.problem:
        return False, f". {about(state.info.label, state.problem)}"
    return False, ", que l'IGN calcule. Scout ira voir les sites dès qu'il les aura."


@dataclass(frozen=True, slots=True)
class Active:
    """The active searches at one moment, each with the listings that concern it."""

    searches: tuple[tuple[Search, Target], ...]
    public: Known  # how far their trips reach


def active_searches(kit: Kit) -> Active:
    searches = kit.store.searches.all(active_only=True)
    reaches = _reaches(kit, searches)
    zones = ((one, Scope((zone_of(one, kit.towns, reaches),))) for one in searches)
    return Active(
        searches=tuple((one, Target(scope, kit.towns)) for one, scope in zones),
        public=Known(reaches=reaches),
    )


def may_please(kit: Kit, active: Active, listing: Listing) -> bool:
    """False when each of these searches already discards it, or isn't concerned."""
    verdicts = (
        _verdict(kit, one, target, listing, active.public) for one, target in active.searches
    )
    return any(one is not None and one.outcome is not Outcome.DISCARDED for one in verdicts)


def almost_affordable(active: Active, listing: Listing) -> bool:
    """Whether a drop of its price by a tenth, as sellers often grant, would please one of these."""
    price, limits = listing.known.price, [highest_price(one) for one, _ in active.searches]
    return price is not None and any(limit and price * 0.9 <= limit for limit in limits)


def _reaches(kit: Kit, searches: Sequence[Search]) -> Mapping[str, Reach]:
    return kit.store.public.reaches(trip for search in searches for trip in search.trips)


def _judge_batch(kit: Kit, after: int) -> tuple[int, int | None]:
    """How many verdicts changed, and the last home judged. None once there are no more."""
    with _ONE_AT_A_TIME:
        homes = kit.store.board.for_sale(after, _BATCH)
        return _judge(kit, homes), homes[-1][0].property_id if homes else None


def _judge(kit: Kit, homes: Iterable[Sequence[Listing]]) -> int:
    """Each home on its listings still online, ``in_order``. One that has none is left as it is.

    Those that are gone only tell what the home has cost, and whether that went down.
    """
    every = {each[0].property_id: each for each in homes if for_sale(each)}
    if not every:
        return 0
    lowered = {tuple(one.id for one in each): fallen(each) for each in every.values()}
    kit.store.drops.note(lowered, kit.clock.now())
    online = {key: for_sale(each) for key, each in every.items()}
    changed, whole = 0, {key: as_one(each) for key, each in every.items()}
    said = kit.store.opinions.of([one.id for home in online.values() for one in home])
    opinions = {key: _opinions(home, said) for key, home in online.items()}
    reserved, active = kit.store.sources.reserved(), active_searches(kit)
    around = kit.store.public.about([one.known for one in whole.values()], (), kit.towns)
    public = replace(around, reaches=active.public.reaches)  # already read
    for search, target in active.searches:
        in_vain = kit.store.matches.given_up(search.id, online)
        verdicts = {
            key: _verdict(
                kit,
                search,
                target,
                whole[key],
                public,
                opinions[key],
                _silence(home, in_vain, reserved),
            )
            for key, home in online.items()
        }
        changed += kit.store.matches.save(search.id, verdicts, kit.clock.now())
    return changed


def _opinions(
    home: Sequence[Listing], said: Mapping[int, Mapping[str, Opinion]]
) -> Mapping[str, Opinion]:
    """By wish, that of the first listing whose text settles it, else of the first asked about."""
    found: dict[str, Opinion] = {}
    for one in home:
        for wish, opinion in said.get(one.id, {}).items():
            if wish not in found or found[wish].finding is Finding.UNKNOWN:
                found[wish] = opinion
    return found


def _silence(
    home: Sequence[Listing], in_vain: Collection[int], reserved: Collection[str]
) -> Silence:
    texts = [one for one in home if one.description]
    if not texts and all(one.channel is Channel.MAIL for one in home):  # never to be opened
        return Silence.ONLY_AN_ALERT
    if not texts and home[0].opened_at is not None:
        return Silence.NO_TEXT if home[0].page_read else Silence.NO_PAGE
    if all(one.source in reserved for one in texts or home):
        return Silence.NOT_BY_AI
    return Silence.IN_VAIN if home[0].property_id in in_vain else Silence.NOT_YET


def _verdict(
    kit: Kit,
    search: Search,
    target: Target,
    listing: Listing,
    public: Known,
    opinions: Mapping[str, Opinion] = MappingProxyType({}),
    silence: Silence = Silence.NOT_YET,
) -> Verdict | None:
    if not target.scope.concerns(listing.known, kit.towns):
        return None
    try:
        verdict = kit.judge(search, listing, kit.towns, kit.clock.now(), public)
        return scored(verdict, search.wishes, opinions, silence, page_read=listing.page_read)
    except Exception:  # an odd listing must not keep the others from their verdict
        log.exception("listing %s can't be judged by search %s", listing.id, search.id)
        return _to_check(search)


def _to_check(search: Search) -> Verdict:
    """For a listing that Scout fails to judge: the user is the one to look."""
    reason = "Un défaut de Scout l'a empêché de vérifier ce critère"
    asked = [(c.key, c.level) for c in search.criteria]
    asked += [(trip_key(trip.name), trip.level) for trip in search.trips]
    judgments = tuple(
        Judgment(key, level, Finding.UNKNOWN, reason)
        for key, level in asked
        if level is not Level.IGNORED
    )
    return Verdict(Outcome.TO_CHECK, judgments)
