"""Step 1: the whole list of a site, compared with what Scout knows of it."""

from collections.abc import Mapping, Sequence

from scout.core.errors import SiteChangedError
from scout.core.listing import ListingDraft
from scout.core.state import SourceState
from scout.search.sources.base import Survey, Target
from scout.search.steps.kit import DAY, Visit, aside
from scout.store.listings import Known

_BATCH = 100  # saved in a tenth of a second


async def survey(visit: Visit) -> None:
    """Save what is new, then what is still there or gone, and the survey itself at last.

    Cut before the end, the next one starts again from the same ``coverage``: what was
    already online doesn't turn into news.
    """
    result = await visit.source.discover(visit.target, visit.fetch)
    visit.answered = True
    leads = {lead.external_id: lead for lead in result.leads}
    known, covered = await aside(_look_back, visit, result)
    to_save = [
        lead for name, lead in leads.items() if name not in known or known[name].url != lead.url
    ]
    for start in range(0, len(to_save), _BATCH):
        visit.new += await aside(_save, visit, to_save[start : start + _BATCH], covered)
    await aside(_conclude, visit, result, leads, known)
    visit.found = len(leads)


def _look_back(visit: Visit, result: Survey) -> tuple[Mapping[str, Known], Target]:
    """What the site gave so far, and what its last complete survey would have shown.

    ``SiteChangedError`` when this one can't be believed.
    """
    store = visit.kit.store
    last = store.sources.get(visit.key)
    placed, before = _placed(result), _placed(last)
    if placed is not None:
        recent = before is not None and visit.kit.clock.now() - last.surveyed_at < DAY
        if placed < result.listed / 2 or (recent and placed < before / 2):
            raise SiteChangedError(
                "Scout ne reconnaît plus la liste de ce site : il y manque plus de la moitié des"
                " annonces attendues, sans doute par erreur. Il garde ce qu'il connaît, et"
                " regardera de nouveau au prochain passage."
            )
    covered = Target(store.sources.coverage(visit.key), visit.kit.towns)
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


def _conclude(
    visit: Visit, result: Survey, leads: Mapping[str, ListingDraft], known: Mapping[str, Known]
) -> None:
    store, now = visit.kit.store, visit.kit.clock.now()
    here = [one.id for name, one in known.items() if name in leads]
    missing = [one for name, one in known.items() if one.online and name not in leads]
    store.listings.still_online(here, now)
    store.listings.withdraw([one.id for one in missing if _was_looked_for(visit, one)], now)
    store.sources.surveyed(
        visit.key,
        now,
        listed=result.listed,
        unplaced=result.unplaced,
        coverage=visit.target.scope,
    )


def _was_looked_for(visit: Visit, listing: Known) -> bool:
    """Whether this survey would have shown it: from its address, whatever its page says."""
    lead = visit.source.read_address(listing.url or "")
    return lead is not None and visit.target.wants(lead)
