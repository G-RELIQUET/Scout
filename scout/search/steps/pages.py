"""Steps 2, 3 and 9: the pages worth opening, in their order, and what they say."""

import logging
from collections import deque
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import replace
from itertools import zip_longest

from scout.core.decision import KEPT_CHOICES
from scout.core.errors import (
    DailyLimitError,
    NoHomeError,
    PageClosedError,
    PageGoneError,
    SiteBrokenError,
    SiteChangedError,
    SiteUnreachableError,
    SoldError,
    StoreError,
)
from scout.core.geo import Towns
from scout.core.listing import Channel, Listing, ListingDraft, merge
from scout.search.sources.base import Page
from scout.search.steps.grouping import find_home
from scout.search.steps.judging import (
    active_searches,
    almost_affordable,
    judge_property,
    look_for,
    may_please,
)
from scout.search.steps.kit import DAY, Visit, aside
from scout.search.words import says_sold, with_words

log = logging.getLogger(__name__)

_IN_A_ROW = 5  # pages that show no listing: it is not them any more, it is the site
_WITNESSES = 3  # pages that were read before, asked for again to know which of the two it is
_LOST = (
    "Scout ne reconnaît plus les pages de ce site : elles ont changé, ou il est en panne."
    " Scout garde ce qu'il connaît, et réessaiera au prochain passage. Si cela dure, mettez"
    " Scout à jour."
)


async def open_pages(visit: Visit) -> None:
    """The news, then in turn the listings to follow and the starting stock."""
    news, others, asked = await aside(_plan, visit)
    reserve = (asked + visit.fetch.pages_left()) // 5  # of all that one day allows
    with suppress(DailyLimitError):  # met on the way to a page: the rest waits for tomorrow
        await _open_each(visit, news)
        await _open_each(visit, others, reserve)
    if visit.silence is not None:  # nothing came after it
        listing, error = visit.silence
        if not isinstance(error, SiteBrokenError):
            raise error  # maybe the connection: this page is not at fault
        await aside(_show_as_it_is, visit, listing)
    await _settle(visit)


def _plan(visit: Visit) -> tuple[list[Listing], list[Listing], int]:
    """The news, the rest, and how many pages were asked for in the last 24 hours."""
    store, now = visit.kit.store, visit.kit.clock.now()
    unopened = store.listings.unopened(visit.key)
    news = [one for one in unopened if not one.starting_stock]
    stock = [one for one in unopened if one.starting_stock]
    to_follow = store.listings.to_follow(visit.key, now - DAY)
    active = active_searches(visit.kit)
    too_dear = [
        one
        for one in store.listings.too_dear(visit.key, now - 7 * DAY)
        if almost_affordable(active, one)
    ]
    too_dear += store.listings.refused_for_its_price(visit.key, now - 7 * DAY)
    # Whichever is the longest, it does not keep the others waiting.
    turns = zip_longest(to_follow, stock, too_dear)
    others = {one.id: one for turn in turns for one in turn if one is not None}
    return news, list(others.values()), store.requests.pages_in_a_day(visit.key, now)


def is_still_asked(visit: Visit) -> bool:
    """Whether the user still wants this site read, for no more than this pass looks for.

    When a search now looks elsewhere, the site has to be surveyed again.
    """
    if not visit.kit.store.sources.get(visit.key).enabled:
        return False
    scope = look_for(visit.kit, visit.kit.store.searches.all(active_only=True)).scope
    return visit.target.scope.covers(scope)


async def _open_each(visit: Visit, listings: Iterable[Listing], reserve: int = 0) -> None:
    queue = deque(listings)
    while visit.fetch.pages_left() > reserve:
        listing = await aside(_next, visit, queue)
        if listing is None:
            return
        await _open(visit, listing)
        if visit.unreadable >= _IN_A_ROW:
            await _settle(visit)  # which stops there when the site is at fault


def _next(visit: Visit, queue: deque[Listing]) -> Listing | None:
    """The first one still worth opening: the user may have changed everything since the last."""
    if not is_still_asked(visit):
        return None
    kit = visit.kit
    active = active_searches(kit)
    while queue:
        listing = queue.popleft()
        if listing.channel is not Channel.SITE:  # sent by the user: Scout never opens those
            continue
        decision = kit.store.decisions.get(listing.property_id)
        unwanted = decision is not None and decision.choice not in KEPT_CHOICES
        if unwanted and not (decision.is_for_its_price and listing.opened_at is not None):
            continue  # discarded by the user meanwhile
        if listing.opened_at is not None or may_please(kit, active, listing):
            return listing
    return None


async def _open(visit: Visit, listing: Listing) -> None:
    try:
        page = await visit.fetch.page(listing.url)
    except PageClosedError:  # nothing was asked
        return await aside(_show_as_it_is, visit, listing)
    except SiteUnreachableError as error:
        if await aside(visit.kit.store.listings.silent, listing.id, visit.kit.clock.now()):
            await aside(_show_as_it_is, visit, listing)  # it had its second chance
            if visit.works:
                return None  # the others do answer
        if visit.silence is not None:  # two in a row: it is the site, or the connection
            raise
        visit.silence = listing, error
        return None
    except PageGoneError:
        await aside(_lead_nowhere, visit, listing)
    except SiteChangedError as error:
        await aside(_give_up, visit, listing, error)
    else:
        visit.opened += 1
        await aside(_read, visit, listing, page)
    if visit.silence is not None:  # the site does answer: that other page alone is at fault
        (silent, _), visit.silence = visit.silence, None
        await aside(_show_as_it_is, visit, silent)


def _read(visit: Visit, listing: Listing, page: Page) -> None:
    """Save all that the page says, and judge it at once: the user doesn't wait for the others."""
    kit = visit.kit
    try:
        draft = visit.source.read_page(page)
        if draft.external_id != listing.external_id:
            return _lead_nowhere(visit, listing)
        _site_works(visit)  # first: this page, the proof, comes back after a power cut
        # The address stays the one of the list: the next survey is compared with it.
        draft = replace(draft, url=listing.url)
        if says_sold(draft, visit.source.info.label):
            raise SoldError("Ce bien est vendu, ou sous compromis.")
        draft = with_words(draft, draft.known.kind or listing.known.kind)
        draft = _well_placed(draft, listing, kit.towns)
        saved = kit.store.listings.save(draft, kit.clock.now(), whole_page=True)
    except (SoldError, NoHomeError):  # the page itself says so
        _site_works(visit)
        _close(visit, listing)
    except PageGoneError:
        return _lead_nowhere(visit, listing)
    except StoreError:
        raise
    except Exception as error:  # noqa: BLE001, logged by _give_up
        return _give_up(visit, listing, error)
    else:
        if saved.has_changed:  # maybe the home of another listing
            visit.joined += find_home(kit, saved.listing)
        else:
            judge_property(kit, saved.listing.property_id)
    _count_unreadable(visit, 0)


def _well_placed(draft: ListingDraft, listing: Listing, towns: Towns) -> ListingDraft:
    """Without a position that its own town denies: the distance to an address rests on it.

    Some pages leave the town to their address, which only the ``listing`` holds.
    """
    if draft.known.latitude is None or towns.agree(merge((*listing.facts, *draft.facts))):
        return draft
    spot = ("latitude", "longitude")
    return replace(draft, facts=tuple(one for one in draft.facts if one.name not in spot))


def _lead_nowhere(visit: Visit, listing: Listing) -> None:
    """This page alone is at fault, or the whole site is: the other pages will tell."""
    visit.gone.append(listing)
    _count_unreadable(visit, visit.unreadable + 1)


def _site_works(visit: Visit) -> None:
    """A page shows its listing, so those that led nowhere until then are at fault themselves."""
    visit.works = True
    while visit.gone:
        visit.kit.store.listings.lost(visit.gone.pop().id, visit.kit.clock.now())


async def _settle(visit: Visit) -> None:
    """Decide on those that led nowhere, when no other page comes to tell.

    Is it them, or the site? One that was read before tells: the lists of some sites keep
    dozens of homes that are gone. ``SiteChangedError`` when it shows no listing any more.
    """
    is_doubtful = not visit.works or visit.unreadable >= _IN_A_ROW
    if visit.gone and is_doubtful and not visit.puzzled:
        try:
            if await _still_shows_what_it_did(visit):
                log.warning("%s: %s pages lead nowhere, not the site", visit.key, len(visit.gone))
                await aside(_site_works, visit)
                return await aside(_count_unreadable, visit, 0)
        except DailyLimitError:  # nobody knows: they are asked again tomorrow
            visit.gone.clear()
            return await aside(_count_unreadable, visit, 0)
    await aside(_conclude, visit)


async def _still_shows_what_it_did(visit: Visit) -> bool:
    for witness in await aside(_witnesses, visit):
        try:
            page = await visit.fetch.page(witness.url)
            if (await aside(visit.source.read_page, page)).external_id == witness.external_id:
                return True
        except (SoldError, NoHomeError):  # its page still speaks of it
            await aside(_close, visit, witness)
            return True
        except (PageClosedError, PageGoneError, SiteChangedError):
            continue
    return False


def _witnesses(visit: Visit) -> list[Listing]:
    """The last ones that were read, except those that lead nowhere now."""
    gone = {one.id for one in visit.gone}
    last = visit.kit.store.listings.last_read(visit.key, _WITNESSES + len(gone))
    return [one for one in last if one.id not in gone][:_WITNESSES]


def _conclude(visit: Visit) -> None:
    is_lost = visit.unreadable >= _IN_A_ROW
    if visit.works and not is_lost:
        return _site_works(visit)
    if visit.gone:
        log.warning("%s: %s pages led nowhere, and no other one", visit.key, len(visit.gone))
    while visit.gone:
        _show_as_it_is(visit, visit.gone.pop())
    if is_lost:
        raise SiteChangedError(_LOST)


def _give_up(visit: Visit, listing: Listing, error: Exception) -> None:
    """One odd page must neither stop the others, nor come back at every pass."""
    log.error("%s: this page can't be read: %s", visit.key, listing.url, exc_info=error)
    _show_as_it_is(visit, listing)
    _count_unreadable(visit, visit.unreadable + 1)
    visit.puzzled = True


def _count_unreadable(visit: Visit, in_a_row: int) -> None:
    if not in_a_row:
        visit.puzzled = False
    if in_a_row != visit.unreadable:
        visit.unreadable = in_a_row
        visit.kit.store.sources.unreadable(visit.key, in_a_row)


def _close(visit: Visit, listing: Listing) -> None:
    visit.kit.store.listings.close(listing.id, visit.kit.clock.now())


def _show_as_it_is(visit: Visit, listing: Listing) -> None:
    """Marked as opened, with nothing more than what is already known of it."""
    kit = visit.kit
    nothing_new = ListingDraft(
        source=listing.source, external_id=listing.external_id, channel=listing.channel
    )
    saved = kit.store.listings.save(nothing_new, kit.clock.now(), whole_page=True)
    judge_property(kit, saved.listing.property_id)
