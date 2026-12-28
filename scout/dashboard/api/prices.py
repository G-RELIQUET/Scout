"""What a price that went down says of a home, in French: in a list, and on its own page.

Clues, never advice: Scout does not know what a seller would accept.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta

from scout.core.french import duration, euros, percent
from scout.core.home import lowered as fallen
from scout.core.listing import Listing
from scout.core.price_story import Cause, Drop, Step, story, times_back
from scout.dashboard.schemas import Bargain, MarketSent, PriceStep
from scout.store.board import Estate

_LONG = timedelta(days=60)
"""For sale since then, a home may be negotiated although its price never moved."""

_MOVED = {
    Cause.LOWERED: "Prix baissé de {less}",
    Cause.RELISTED: "Remis en vente pour {less} de moins",
    Cause.ELSEWHERE: "Une autre annonce demande {less} de moins",
}


def loss(before: int, price: int) -> str:
    """« −6,6 % »."""
    return f"−{percent(round(100 * (before - price) / before, 1))}"


def less(before: int, price: int) -> str:
    """« 21 000 € de moins, soit −6,6 % »."""
    return f"{euros(before - price)} de moins, soit {loss(before, price)}"


def lowered(estate: Estate, drop: Drop, now: datetime) -> tuple[str, list[str]]:
    """What a list says of a home that costs less, then what else pleads for a better price."""
    price = estate.whole.known.price or drop.price
    says = f"Au lieu de {euros(drop.before)}, soit {loss(drop.before, price)}"
    held = fallen(estate.listings)
    again = [f"{len(held)}ᵉ baisse"] if len(held) > 1 else []
    elsewhere = ["Moins cher dans une autre annonce"] if drop.cause is Cause.ELSEWHERE else []
    return says, [*again, *elsewhere, *_waits(estate.listings, now)]


def bargain(estate: Estate, market: MarketSent | None, now: datetime) -> Bargain | None:
    """What helps to negotiate. None when nothing does, or once the home is no longer for sale:
    a price that never moved, on a home that has just come, says nothing."""
    if all(one.withdrawn_at is not None for one in estate.listings):
        return None
    steps = story(estate.listings)
    held, back = fallen(estate.listings), times_back(estate.listings)
    if not (held or back or now - _first_seen(estate.listings) >= _LONG):
        return None
    clues = _waits(estate.listings, now)
    if len(held) > 1:
        clues.insert(0, f"{len(held)} baisses de prix")
    if market is not None and market.asked > market.usual:
        clues.append(f"Prix au m² : {market.says}")
    return Bargain(
        says=_total(steps) if held else None,
        steps=[
            PriceStep(price=step.price, since=step.since, words=_words(step, before))
            for before, step in zip([None, *steps], steps, strict=False)
        ]
        if len(steps) > 1
        else [],
        clues=clues,
    )


def _total(steps: Sequence[Step]) -> str:
    highest, price = max(one.price for one in steps), steps[-1].price
    return (
        f"{euros(highest - price)} de moins que son prix le plus haut, soit {loss(highest, price)}"
    )


def _words(step: Step, before: Step | None) -> str:
    if before is None:
        return "Premier prix vu par Scout"
    # Against the line above, even when the home had already cost less than that one.
    if step.drop is not None and step.price < before.price:
        words = _MOVED[step.drop.cause].format(less=euros(before.price - step.price))
        return f"{words} ({loss(before.price, step.price)})"
    if step.price < before.price:
        return f"{euros(before.price - step.price)} de moins"
    more = euros(step.price - before.price)
    is_same = step.listing_id == before.listing_id
    return f"Prix monté de {more}" if is_same else f"Dans une autre annonce, {more} de plus"


def _waits(listings: Sequence[Listing], now: datetime) -> list[str]:
    """How long the home has been for sale, and whether it was put back.

    « Au moins » when it was there before Scout, and nothing says since when.
    """
    days, back = now - _first_seen(listings), times_back(listings)
    found = []
    if back:
        found.append("Remis en vente" if back == 1 else f"Remis en vente {back} fois")
    if days >= timedelta(days=1):
        first = min(listings, key=lambda one: one.first_seen_at)
        older = first.starting_stock and first.published_at is None
        length = f"{'au moins ' if older else ''}{duration(days)}"
        found.append(f"Première annonce il y a {length}" if back else f"En vente depuis {length}")
    return found


def _first_seen(listings: Sequence[Listing]) -> datetime:
    return min(min(one.first_seen_at, one.published_at or one.first_seen_at) for one in listings)
