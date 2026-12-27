"""What a home has cost, whichever of its listings said so, and each time it was lowered.

An agency often takes a listing down, then puts the same home back for less under a new number.
Each listing then has a single price: only the home has a story.
"""

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum

from scout.core.listing import Listing, PricePoint

LEAST = 1_000
"""In euros. Less than that is how an agency rounds its figures, not what a seller gives up."""

_FEES = 0.01
"""Of the price. Two agencies that sell the same home are often this far apart: they do not take
the same fees. Of 90 real homes sold by several in two departments, in December 2026, 13 were
within that without being equal."""

_TOO_MUCH = 0.5
"""Of the price. No seller lowers it by half: a figure is missing, or the sale is another one."""

_TOGETHER = timedelta(days=1)
"""Two listings found within a day were there together: neither has come after the other."""

_TO_BE_SURE = timedelta(days=7)
"""Scout says that a listing is gone once several surveys have missed it. Its replacement may be
there before."""


class Cause(StrEnum):
    LOWERED = "lowered"  # the same listing asks less
    RELISTED = "relisted"  # it was taken down, and the home is back for less
    ELSEWHERE = "elsewhere"  # another listing of the same home asks less, beside it


@dataclass(frozen=True, slots=True, kw_only=True)
class Drop:
    listing_id: int  # the one that asks less
    was_id: int  # the one that was the cheapest until then: itself, or another one
    before: int
    price: int
    at: datetime
    cause: Cause


@dataclass(frozen=True, slots=True, kw_only=True)
class Step:
    """What the home costs from then on, where it costs the least."""

    price: int
    since: datetime
    listing_id: int  # the one that asks this
    drop: Drop | None = None  # when the seller gave something up


def story(listings: Iterable[Listing]) -> tuple[Step, ...]:
    """The price of a home, oldest first. Those of its listings that are gone count: what they
    asked is how a home that comes back is seen to cost less.

    Not a drop, although the price is lower from then on:

    - a figure closer than ``LEAST``, or than the fees of another agency;
    - one that this listing had already asked, or this home when the listing is new, and what is
      above it: a site that shows a price now with its fees, now without, would ring every other
      day, and an agency could raise a price only to lower it;
    - the first price of a listing that was there before Scout looked: it has always been so, and
      the story begins again from there. Of two found on the same day, only the cheapest counts;
    - less than half: a figure was missing. It is left out if it was corrected since, else the
      story begins again: what the home cost before can't be compared.

    As in ``as_one``, a listing whose page was not read says nothing beside one that was.
    """
    listings = tuple(listings)
    told = [one for one in listings if one.page_read] or listings
    now: dict[int, int] = {}  # by listing, what those for sale ask
    lowest: dict[int, int] = {}  # by listing, the least that each has ever asked
    steps: list[Step] = []
    newest: set[int] = set()  # the listings that made the last step as they came, on one day
    by_id = {one.id: one for one in told}
    for at, _, one, price in sorted(_moves(told), key=lambda move: (*move[:2], move[2].id)):
        if price is None:
            now.pop(one.id, None)
        else:
            now[one.id] = price
        if not now:  # for sale nowhere: it keeps its last price until it is back
            continue
        cost, cheapest = min((now[each.id], each.id) for each in told if each.id in now)
        is_new = price is not None and one.id not in lowest
        same_day = is_new and bool(newest) and at - steps[-1].since < _TOGETHER
        if steps and _is_another(steps[-1].price, cost):
            steps, newest, lowest = [], set(), {}
        if not steps:
            steps = [Step(price=cost, since=at, listing_id=cheapest)]
            newest = {one.id} if is_new else set()
        elif cheapest != steps[-1].listing_id and _are_fees(steps[-1].price, cost):
            _correct(steps, cost, cheapest)  # nobody has changed anything
            newest = newest | {one.id} if same_day else set()
        elif cost > steps[-1].price:
            steps.append(Step(price=cost, since=at, listing_id=cheapest))
            newest = set()
        elif cost < steps[-1].price and is_new and one.starting_stock:
            steps = [Step(price=cost, since=steps[0].since, listing_id=cheapest)]
            newest = set()
        elif cost < steps[-1].price:  # only this price can have done it
            since = steps.pop().since if same_day else at
            newest = newest | {one.id} if same_day else {one.id} if is_new else set()
            floor = min((lowest[each] for each in lowest if each not in newest), default=0)
            floor = lowest.get(one.id, floor)
            drop = None
            if steps:
                last = by_id[steps[-1].listing_id]
                drop = _drop(min(floor, steps[-1].price), cost, since, one, last)
            steps.append(Step(price=cost, since=since, listing_id=cheapest, drop=drop))
        if price is not None:
            lowest[one.id] = min(price, lowest.get(one.id, price))
    return tuple(steps)


def drops(steps: Sequence[Step]) -> tuple[Drop, ...]:
    """Those that still hold, oldest first: not one that was taken back since, or nearly."""
    return tuple(
        one.drop for one in steps if one.drop and one.drop.before - steps[-1].price >= LEAST
    )


def times_back(listings: Iterable[Listing]) -> int:
    """How many times the home was put back on sale by a site that had taken it down."""
    came = sorted(listings, key=lambda one: (one.first_seen_at, one.id))
    return sum(
        any(is_after(one, other) and one.source == other.source for other in came[:rank])
        for rank, one in enumerate(came)
    )


def _moves(listings: Iterable[Listing]) -> Iterator[tuple[datetime, int, Listing, int | None]]:
    """When each one asks a price, and when it no longer does. At one moment, who leaves is first,
    except one that was sold as Scout read its last price.

    A price read days after the listing was found is the one that it came with.
    """
    for one in listings:
        believed = _believable(one.prices)
        for point in believed:
            came_with = point is one.prices[0]
            at = min(one.first_seen_at, point.seen_at) if came_with else point.seen_at
            yield at, 1, one, point.price
        if one.withdrawn_at is not None and believed:
            last = believed[-1].seen_at
            gone_at = max(one.withdrawn_at, last)
            yield gone_at, 2 if gone_at == last else 0, one, None


def _believable(points: Sequence[PricePoint]) -> list[PricePoint]:
    """Without the prices that miss a figure, or have one too many.

    One that was corrected is left out. When it was not, nobody knows which one is wrong, or the
    sale is another one: only what came last counts.
    """
    kept: list[PricePoint] = []
    for rank, point in enumerate(points):
        if kept and _is_another(kept[-1].price, point.price):
            if any(not _is_another(kept[-1].price, later.price) for later in points[rank + 1 :]):
                continue
            kept = []
        kept.append(point)
    return kept


def _correct(steps: list[Step], price: int, listing_id: int) -> None:
    """The last step, told by another listing with its own fees. If it is no longer a drop, it may
    be the price that there was before."""
    last = steps.pop()
    drop = last.drop if last.drop and last.drop.before - price >= LEAST else None
    if last.drop and not drop and steps and _are_fees(steps[-1].price, price):
        return _correct(steps, price, listing_id)
    steps.append(replace(last, price=price, listing_id=listing_id, drop=drop))


def _drop(before: int, price: int, at: datetime, one: Listing, last: Listing) -> Drop | None:
    if before - price < LEAST:
        return None
    if one.id == last.id:
        cause = Cause.LOWERED
    else:
        cause = Cause.RELISTED if is_after(one, last) else Cause.ELSEWHERE
    return Drop(listing_id=one.id, was_id=last.id, before=before, price=price, at=at, cause=cause)


def _are_fees(before: int, price: int) -> bool:
    """Whether these two, of two listings, may be the same price with the fees of each."""
    return abs(before - price) < max(LEAST, before * _FEES)


def _is_another(price: int, other: int) -> bool:
    """Whether one is less than half of the other: no seller goes that far."""
    return min(price, other) < max(price, other) * _TOO_MUCH


def is_after(one: Listing, other: Listing) -> bool:
    """Whether it came once the other had gone, or as it went."""
    gone_at = other.withdrawn_at
    came_later = one.first_seen_at > other.first_seen_at
    return came_later and gone_at is not None and gone_at <= one.first_seen_at + _TO_BE_SURE
