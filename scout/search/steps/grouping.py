"""Step 6: the listings of the same home put together, so that it is sorted only once."""

import logging
from collections.abc import Collection, Iterable
from dataclasses import replace
from itertools import product
from threading import Lock

from scout.core.errors import StoreError
from scout.core.listing import Listing
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.portals import has_one_seller
from scout.search.steps.judging import judge_property
from scout.search.steps.kit import Kit, aside

log = logging.getLogger(__name__)

_BATCH = 20
_NEXT_TOWN = 15
"""Kilometres. To be found, an agent lists a home under the next town too."""

# Two sites may show the same home at the same moment: the second one has to find the first.
_ONE_AT_A_TIME = Lock()


async def group_the_rest(kit: Kit) -> int:
    """Hold against the others all the listings that say something new since the last time, or
    that Scout knew before it could compare them. Returns how many joined another one.

    To be done at the end of a pass, before ``judge_again``, that judges them. A pass that is
    cut goes on from there the next time.
    """
    joined, waiting = 0, True
    while waiting:
        more, waiting = await aside(_group_batch, kit)
        joined += more
    return joined


def find_home(kit: Kit, listing: Listing) -> bool:
    """Put a listing with those of the same home, then judge every home that it changed.

    As soon as it says something new: its page was read, or its text by Claude. One that no
    longer looks like those it was with leaves them. True when it has joined another one.
    """
    moved, joined = _hold(kit, listing)
    for home in sorted({listing.property_id, *moved}):
        judge_property(kit, home)
    return joined


def settle(kit: Kit, one: Listing, other: Listing, found: Comparison) -> bool:
    """Keep what Claude found of two listings. True when they are now shown together."""
    with _ONE_AT_A_TIME:
        if found.likeness is Likeness.SAME and not _fit(kit, one, other):
            found = replace(found, likeness=Likeness.UNSURE)  # rules set two others apart
        now = kit.clock.now()
        moved = kit.store.homes.settle(one, other, found, Judge.CLAUDE, now)
    for home in sorted(moved):
        judge_property(kit, home)
    return bool(moved) and found.likeness is Likeness.SAME


def _group_batch(kit: Kit) -> tuple[int, bool]:
    """How many joined another one, and whether some are left."""
    waiting = kit.store.homes.to_compare(_BATCH)
    joined = sum(_hold(kit, listing)[1] for listing in waiting)
    return joined, len(waiting) == _BATCH


def _hold(kit: Kit, listing: Listing) -> tuple[set[int], bool]:
    """The homes that have changed, and whether this listing has joined one of them."""
    with _ONE_AT_A_TIME:
        towns: frozenset[str] = frozenset()
        try:
            towns = frozenset(town.insee for town in kit.towns.of(listing.known))
            moved = _leave(kit, listing)
            joined = _join(kit, kit.store.listings.get(listing.id), towns)  # maybe elsewhere now
        except StoreError:
            raise
        except Exception:  # an odd listing is shown alone, and must not keep the others waiting
            log.exception("listing %s can't be held against the others", listing.id)
            moved, joined = set(), set()
        kit.store.homes.compared(listing, kit.towns.covering(towns), kit.clock.now())
    return moved | joined, bool(joined)


def _leave(kit: Kit, listing: Listing) -> set[int]:
    """Set it apart from those that it is shown with, when it is not the same home after all.

    A doubt changes nothing. Nor does the loss of what brought them together, until Claude has
    read both texts: it may be about to find it again. But two listings that one site sells side
    by side, and that another site alone brought together, no longer are: see ``_fit``. One of
    them had gone, and is back.
    """
    others = [other for other in _shown_with(kit, listing) if other.id != listing.id]
    all_found = []
    for other in others:
        found = kit.compare(listing, other)
        if (
            found.likeness is not Likeness.SAME
            and _side_by_side(listing, other)
            and not kit.store.homes.are_linked(listing, other)
        ):
            found = replace(found, likeness=Likeness.DIFFERENT)
        all_found.append((other, found))
    # Once it has left, one that looks the same would bring it back: what is certain comes last.
    all_found.sort(key=lambda pair: pair[1].likeness is Likeness.DIFFERENT)
    moved: set[int] = set()
    for other, found in all_found:
        is_lost = found.likeness is Likeness.UNLIKELY
        too_early = is_lost and None in (listing.read_at, other.read_at)
        if found.likeness is not Likeness.UNSURE and not too_early:
            # The home stays with the first of the two that Scout knew.
            moved |= _settle(kit, *sorted((listing, other), key=lambda one: one.id), found)
    return moved


def _join(kit: Kit, listing: Listing, towns: Collection[str]) -> set[int]:
    """Put it with the listings of the other homes that are about the same one.

    With all of a home or with nothing of it: see ``_fit``. The most alike comes first: of two
    homes that one site sells, it joins a single one. When rules can't tell, Claude is asked,
    once for each home: see ``doubts``.
    """
    kit.store.homes.forget(listing)
    here, around = kit.towns.covering(towns), kit.towns.around(towns, _NEXT_TOWN)
    others: dict[int, list[Listing]] = {}
    for other in kit.store.homes.alike(listing, here, around):
        others.setdefault(other.property_id, []).append(other)
    alike: list[list[tuple[Listing, Comparison]]] = []
    for home in others.values():
        found = [(other, kit.compare(listing, other)) for other in home]
        found.sort(key=lambda pair: -pair[1].odds)
        same = [pair for pair in found if pair[1].likeness is Likeness.SAME]
        doubts = [pair for pair in found if pair[1].likeness is Likeness.UNSURE]
        if told := same or doubts[:1]:
            alike.append(told)
    alike.sort(key=lambda told: (told[0][1].likeness is Likeness.UNSURE, -told[0][1].odds))
    moved: set[int] = set()
    for told in alike:
        if _fit(kit, listing, told[0][0]):
            for other, one in told:
                moved |= _settle(kit, listing, other, one)
    return moved


def _settle(kit: Kit, one: Listing, other: Listing, found: Comparison) -> set[int]:
    return kit.store.homes.settle(one, other, found, Judge.RULES, kit.clock.now())


def _fit(kit: Kit, one: Listing, other: Listing) -> bool:
    """Whether all the listings of these two homes may be put together.

    Not when something sets two of them apart. Nor when one site sells two of them side by
    side, that prove nothing by themselves: a listing of another site that looks like both would
    hide one home behind the other.
    """
    for a, b in product(_shown_with(kit, one), _shown_with(kit, other)):
        likeness = kit.compare(a, b).likeness
        if likeness is Likeness.DIFFERENT:
            return False
        between_others = {a.id, b.id} != {one.id, other.id}
        if likeness is not Likeness.SAME and between_others and _side_by_side(a, b):
            return False
    return True


def _side_by_side(a: Listing, b: Listing) -> bool:
    """Whether one agency has both for sale at the same time, or had. When one has only come after
    the other had gone, it may well have listed the same home again, under a new number. One that
    a single list leaves out is not gone: it is often back in the next.
    """
    are = a.withdrawn_at is None and b.withdrawn_at is None
    were = max(a.first_seen_at, b.first_seen_at) <= min(a.last_seen_at, b.last_seen_at)
    return a.source == b.source and has_one_seller(a.source) and (are or were)


def _shown_with(kit: Kit, listing: Listing) -> Iterable[Listing]:
    """All the listings of the home where this one is now, itself included."""
    now = kit.store.listings.get(listing.id)
    return kit.store.board.estate(now.property_id).listings
