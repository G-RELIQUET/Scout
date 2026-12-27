"""Step 4: each home held against the searches, as they are at that very moment."""

import logging
from collections.abc import Collection, Iterable, Mapping, Sequence
from threading import Lock
from types import MappingProxyType

from scout.core.criteria import Level, Search
from scout.core.home import as_one
from scout.core.listing import Listing
from scout.core.verdict import Finding, Judgment, Opinion, Outcome, Verdict
from scout.search.rules import highest_price, scope_of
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


def active_searches(kit: Kit) -> list[tuple[Search, Target]]:
    """Each one with the listings that concern it."""
    searches = kit.store.searches.all(active_only=True)
    return [(one, Target(scope_of([one], kit.towns), kit.towns)) for one in searches]


def may_please(kit: Kit, searches: Sequence[tuple[Search, Target]], listing: Listing) -> bool:
    """False when each of these searches already discards it, or isn't concerned."""
    verdicts = (_verdict(kit, search, target, listing) for search, target in searches)
    return any(one is not None and one.outcome is not Outcome.DISCARDED for one in verdicts)


def almost_affordable(searches: Sequence[tuple[Search, Target]], listing: Listing) -> bool:
    """Whether a drop of its price by a tenth, as sellers often grant, would please one of these."""
    price, limits = listing.known.price, [highest_price(search) for search, _ in searches]
    return price is not None and any(limit and price * 0.9 <= limit for limit in limits)


def _judge_batch(kit: Kit, after: int) -> tuple[int, int | None]:
    """How many verdicts changed, and the last home judged. None once there are no more."""
    with _ONE_AT_A_TIME:
        homes = kit.store.board.for_sale(after, _BATCH)
        return _judge(kit, homes), homes[-1][0].property_id if homes else None


def _judge(kit: Kit, homes: Iterable[Sequence[Listing]]) -> int:
    """Each home on its listings still online, ``in_order``. One that has none is left as it is."""
    online = {home[0].property_id: home for each in homes if (home := for_sale(each))}
    if not online:
        return 0
    changed, whole = 0, {key: as_one(home) for key, home in online.items()}
    said = kit.store.opinions.of([one.id for home in online.values() for one in home])
    opinions = {key: _opinions(home, said) for key, home in online.items()}
    reserved = kit.store.sources.reserved()
    for search, target in active_searches(kit):
        in_vain = kit.store.matches.given_up(search.id, online)
        verdicts = {
            key: _verdict(
                kit, search, target, whole[key], opinions[key], _silence(home, in_vain, reserved)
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
    opinions: Mapping[str, Opinion] = MappingProxyType({}),
    silence: Silence = Silence.NOT_YET,
) -> Verdict | None:
    # A page may name a place that Scout doesn't know. It has been looked for all the same:
    # the user is told so, rather than nothing.
    towns = [town.insee for town in kit.towns.of(listing.known)]
    if towns and not target.scope.may_hold(listing.known.kind, towns):
        return None
    try:
        verdict = kit.judge(search, listing, kit.towns, kit.clock.now())
        return scored(verdict, search.wishes, opinions, silence, page_read=listing.page_read)
    except Exception:  # an odd listing must not keep the others from their verdict
        log.exception("listing %s can't be judged by search %s", listing.id, search.id)
        return _to_check(search)


def _to_check(search: Search) -> Verdict:
    """For a listing that Scout fails to judge: the user is the one to look."""
    reason = "Un défaut de Scout l'a empêché de vérifier ce critère"
    judgments = tuple(
        Judgment(c.key, c.level, Finding.UNKNOWN, reason)
        for c in search.criteria
        if c.level is not Level.IGNORED
    )
    return Verdict(Outcome.TO_CHECK, judgments)
