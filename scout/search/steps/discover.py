"""Step 1: the whole list of a site, compared with what Scout knows of it."""

from collections.abc import Mapping, Sequence
from dataclasses import replace

from scout.core.errors import SiteChangedError
from scout.core.listing import Channel, ListingDraft, listed_price
from scout.core.state import SourceState
from scout.search.sources.base import Source, Survey, Target
from scout.search.steps.kit import DAY, Visit, aside
from scout.store.listings import Known

_BATCH = 100  # saved in a tenth of a second
_SHORT = 20  # listings. A small agency may well sell half of its own in one day


async def survey(visit: Visit, source: Source) -> None:
    """Save what is new, then what is still there or gone, and the survey itself at last.

    Cut before the end, the next one starts again from the same ``coverage``: what was
    already online doesn't turn into news.
    """
    result = await source.discover(visit.target, visit.fetch)
    visit.answered = True
    leads = {lead.external_id: lead for lead in result.leads}
    known, covered = await aside(look_back, visit, result)
    to_save = [
        lead for name, lead in leads.items() if name not in known or says_more(lead, known[name])
    ]
    for start in range(0, len(to_save), _BATCH):
        visit.new += await aside(_save, visit, to_save[start : start + _BATCH], covered)
    await aside(conclude, visit, result, leads, known)
    visit.found = len(leads)


def says_more(lead: ListingDraft, known: Known) -> bool:
    """Whether the list has another address for it, or another price, than the last time. Or it
    shows one that only the user had sent until now: Scout may open it from then on."""
    has_moved = lead.url != known.url or listed_price(lead.facts) not in (None, known.listed_price)
    return has_moved or known.channel is not Channel.SITE


def look_back(visit: Visit, result: Survey) -> tuple[dict[str, Known], Target]:
    """What the site gave so far, and what its last complete survey would have shown.

    ``SiteChangedError`` when this one can't be believed.
    """
    store = visit.kit.store
    last = store.sources.get(visit.key)
    placed, before = _placed(result), _placed(last)
    if placed is not None:
        recent = before is not None and visit.kit.clock.now() - last.surveyed_at < DAY
        may_shrink = visit.target.local and before is not None and before < _SHORT
        lost_half = recent and not may_shrink and placed < before / 2
        if placed < result.listed / 2 or lost_half:
            raise SiteChangedError(
                "Scout ne reconnaît plus la liste de ce site : il y manque plus de la moitié des"
                " annonces attendues, sans doute par erreur. Il garde ce qu'il connaît, et"
                " regardera de nouveau au prochain passage."
            )
    covered = replace(visit.target, scope=store.sources.coverage(visit.key))
    return store.listings.known(visit.key), covered


def _placed(one: Survey | SourceState) -> int | None:
    """How many listings of its whole list are in a town that Scout knows."""
    return None if one.listed is None else one.listed - (one.unplaced or 0)


def _save(visit: Visit, leads: Sequence[ListingDraft], covered: Target) -> int:
    """Returns how many are news: never seen, and not there already when Scout began."""
    save, now = visit.kit.store.listings.save, visit.kit.clock.now()
    news = 0
    for lead in leads:
        is_stock = not covered.wants(lead)
        news += save(lead, now, starting_stock=is_stock).is_new and not is_stock
    return news


def conclude(
    visit: Visit, result: Survey, leads: Mapping[str, ListingDraft], known: Mapping[str, Known]
) -> None:
    """Say which listings are still there and which are gone, then that the survey was done.

    Gone: missing now, and not seen either by the last survey nor since. One that the user has
    sent, and that no list of its site has ever shown, is not missing.
    """
    store, now = visit.kit.store, visit.kit.clock.now()
    here = leads.keys() | (result.online or ())
    last = store.sources.get(visit.key).surveyed_at
    missing = [
        one
        for name, one in known.items()
        if one.online
        and one.channel is Channel.SITE
        and name not in here
        and last is not None
        and one.last_seen_at < last
    ]
    if result.online is None:
        missing = [one for one in missing if _was_looked_for(visit, one)]
    store.listings.still_online([one.id for name, one in known.items() if name in here], now)
    store.listings.withdraw([one.id for one in missing], now)
    store.sources.surveyed(
        visit.key,
        visit.began,
        listed=result.listed,
        unplaced=result.unplaced,
        coverage=visit.target.scope,
    )


def _was_looked_for(visit: Visit, listing: Known) -> bool:
    """Whether this survey would have shown it: from its address, whatever its page says."""
    lead = visit.source.read_address(listing.url or "")
    return lead is not None and visit.target.wants(lead)
