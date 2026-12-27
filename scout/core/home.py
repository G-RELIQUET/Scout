"""Several listings of the same home, seen as one.

Both halves of Scout need it: the loop judges a home on all that its listings say, and the
dashboard shows the same.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace

from scout.core.listing import (
    Channel,
    Fact,
    Listing,
    Origin,
    PricePoint,
    SaleForm,
    merge,
    strongest,
)
from scout.core.price_story import Drop, drops, story

OF_THE_LISTING = ("price", "photo_count", "seller")
"""Facts of one listing, not of the home: the next agency has its own."""


def in_order(listings: Iterable[Listing]) -> tuple[Listing, ...]:
    """The one that speaks for the home first.

    Still online, its page read, then the cheapest: each agency adds its own fees, and the
    same home is worth looking at where it costs the least. Then the first that Scout knew.
    Nothing here moves by itself from one pass to the next: a home would change its face.
    """
    return tuple(sorted(listings, key=_rank))


def as_one(listings: Sequence[Listing]) -> Listing:
    """The first of these, completed with what the others say of the same home.

    ``listings`` are ``in_order``. Those no longer online count only when none is left: what
    they said of the sale may no longer be so.

    - A fact that the first one doesn't state comes from the next one that does. Its price
      stays its own: that is the one to pay there. And its « 1 pièce » gives way to the
      « 3 pièces » of another one, when they have a bedroom: see ``strongest``.
    - The texts of all of them, one after the other: a word that the user refuses may be in a
      single one.
    - Read by Claude only once all of them are: what one text doesn't say, another one may.
    - The dates of the first time that it was seen for sale, wherever that was: a home that
      waits for months is no news because one more agency sells it.
    - The prices that the home has had, all its listings together, those that are gone included:
      see ``story``. The last one is what the first listing asks.
    - Nothing proves who has written an alert. Beside a page that was read, it gives its dates,
      and its photos when there is none. If it alone speaks of a life annuity, of a tenant or of
      an auction, that is for the user to check: it neither sets the home aside nor is hidden.
    """
    first, *others = [one for one in listings if one.withdrawn_at is None] or listings
    prices = _prices(listings, first)
    if not others:
        return first if prices == first.prices else replace(first, prices=prices)
    together = (first, *others)
    heard = [one for one in others if one.channel is Channel.MAIL] if first.page_read else []
    proven = [one for one in together if one.channel is not Channel.MAIL or not heard]
    # Not a count of rooms that makes no sense by itself: it would hide the one of the others.
    facts, *more = [strongest(one.facts) for one in proven]
    for told in more:
        for name, fact in told.items():
            if name not in OF_THE_LISTING:
                facts.setdefault(name, fact)
    rooms, bedrooms = facts.get("rooms"), facts.get("bedrooms")
    if rooms and bedrooms and rooms.value <= bedrooms.value:
        counts = (told["rooms"] for told in more if "rooms" in told)
        facts["rooms"] = next((one for one in counts if one.value > bedrooms.value), rooms)
    facts |= _sales_to_check(facts, heard)
    texts = [first.description, *(f"{one.title}\n{one.description}" for one in proven[1:])]
    published = [one.published_at for one in together if one.published_at is not None]
    read = [one.read_at for one in proven if one.description]
    return replace(
        first,
        description="\n\n".join(filter(None, map(str.strip, texts))),
        photos=next((one.photos for one in together if one.photos), ()),
        published_at=min(published, default=None),
        facts=tuple(facts.values()),
        read_at=None if None in read else max(read, default=None),
        first_seen_at=min(one.first_seen_at for one in together),
        last_seen_at=max(one.last_seen_at for one in together),
        starting_stock=any(one.starting_stock for one in together),
        prices=prices,
    )


def lowered(listings: Iterable[Listing]) -> tuple[Drop, ...]:
    """Each time that this home was lowered, oldest first, if it still costs less.

    Nothing when it has no price today, such as an auction, nor when its page shows another price
    than its story: « 300 000 € » beside « lowered to 280 000 € » would be wrong somewhere.
    """
    ours = in_order(listings)
    steps = story(ours)
    if not steps or as_one(ours).known.price != steps[-1].price:
        return ()
    return drops(steps)


def _prices(listings: Sequence[Listing], first: Listing) -> tuple[PricePoint, ...]:
    """Its own when it is alone, or when the others tell of another price than its own today."""
    if len(listings) == 1:
        return first.prices
    points = tuple(PricePoint(step.price, step.since) for step in story(listings))
    return points if points and points[-1].price == first.known.price else first.prices


def _sales_to_check(facts: Mapping[str, Fact], heard: Iterable[Listing]) -> dict[str, Fact]:
    """The kinds of sale that only alerts speak of: a doubt, beside those that there were."""
    named: set[SaleForm] = set()
    for told in (merge(one.facts) for one in heard):
        named |= (told.sale_forms or frozenset()) | (told.sale_unsure or frozenset())
    if sure := facts.get("sale_forms"):
        named -= sure.value
    if not named:
        return {}
    doubt = facts.get("sale_unsure") or Fact("sale_unsure", frozenset(), Origin.ADDRESS)
    return {"sale_unsure": replace(doubt, value=doubt.value | named)}


def _rank(listing: Listing) -> tuple[bool, bool, bool, int, int]:
    price = listing.known.price
    return (
        listing.withdrawn_at is not None,
        not listing.page_read,
        price is None,
        price or 0,
        listing.id,
    )
