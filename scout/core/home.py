"""Several listings of the same home, seen as one.

Both halves of Scout need it: the loop judges a home on all that its listings say, and the
dashboard shows the same.
"""

from collections.abc import Iterable, Sequence
from dataclasses import replace

from scout.core.listing import Listing, strongest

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
    """
    first, *others = [one for one in listings if one.withdrawn_at is None] or listings
    if not others:
        return first
    together = (first, *others)
    # Not a count of rooms that makes no sense by itself: it would hide the one of the others.
    facts, *more = [strongest(one.facts) for one in together]
    for told in more:
        for name, fact in told.items():
            if name not in OF_THE_LISTING:
                facts.setdefault(name, fact)
    rooms, bedrooms = facts.get("rooms"), facts.get("bedrooms")
    if rooms and bedrooms and rooms.value <= bedrooms.value:
        counts = (told["rooms"] for told in more if "rooms" in told)
        facts["rooms"] = next((one for one in counts if one.value > bedrooms.value), rooms)
    texts = [first.description, *(f"{one.title}\n{one.description}" for one in others)]
    published = [one.published_at for one in together if one.published_at is not None]
    read = [one.read_at for one in together if one.description]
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
    )


def _rank(listing: Listing) -> tuple[bool, bool, bool, int, int]:
    price = listing.known.price
    return (
        listing.withdrawn_at is not None,
        not listing.page_read,
        price is None,
        price or 0,
        listing.id,
    )
