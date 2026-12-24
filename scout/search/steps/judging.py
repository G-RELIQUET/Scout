"""Step 4: each property held against the searches, as they are at that very moment."""

import logging
from collections.abc import Sequence
from threading import Lock

from scout.core.criteria import Level, Search
from scout.core.listing import Listing
from scout.core.verdict import Finding, Judgment, Outcome, Verdict
from scout.search.rules import highest_price, scope_of
from scout.search.sources.base import Target
from scout.search.steps.kit import Kit, aside

log = logging.getLogger(__name__)

_BATCH = 500


# The user may change a search in the middle of a pass. One after the other, each judge reads
# the searches and the facts, then writes: the last to write is also the last to have read.
_ONE_AT_A_TIME = Lock()


async def judge_again(kit: Kit) -> int:
    """Hold every online listing against every active search. Returns how many verdicts changed.

    Done at the end of a pass, because the age of a listing changes by itself, and as
    soon as a search is modified: from the facts already stored, without opening a page.
    A listing outside the zone of a search doesn't concern it, and gets no verdict.
    Works in a thread, by batches: the loop goes on beating.
    """
    changed, last = 0, 0
    while last is not None:
        more, last = await aside(_judge_batch, kit, last)
        changed += more
    return changed


def judge_property(kit: Kit, property_id: int) -> None:
    """Hold one property against every active search. The first of its listings online speaks."""
    with _ONE_AT_A_TIME:
        listings = kit.store.board.estate(property_id).listings
        _judge(kit, [one for one in listings if one.withdrawn_at is None][:1])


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
    """How many verdicts changed, and the last listing judged. None once there are no more."""
    with _ONE_AT_A_TIME:
        listings = kit.store.listings.online(after, _BATCH)
        return _judge(kit, listings), listings[-1].id if listings else None


def _judge(kit: Kit, listings: Sequence[Listing]) -> int:
    """One listing for each property: until milestone 6, none has a second one."""
    if not listings:
        return 0
    changed = 0
    for search, target in active_searches(kit):
        verdicts = {one.property_id: _verdict(kit, search, target, one) for one in listings}
        changed += kit.store.matches.save(search.id, verdicts, kit.clock.now())
    return changed


def _verdict(kit: Kit, search: Search, target: Target, listing: Listing) -> Verdict | None:
    # A page may name a place that Scout doesn't know. It has been looked for all the same:
    # the user is told so, rather than nothing.
    towns = [town.insee for town in kit.towns.of(listing.known)]
    if towns and not target.scope.may_hold(listing.known.kind, towns):
        return None
    try:
        return kit.judge(search, listing, kit.towns, kit.clock.now())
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
