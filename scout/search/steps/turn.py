"""The whole turn of one site: its list, then its pages. What goes wrong there stays there."""

import logging
from datetime import datetime

from scout.core.errors import (
    DailyLimitError,
    PageClosedError,
    ScoutError,
    SiteBrokenError,
    SiteChangedError,
    SiteRefusedError,
    SiteUnreachableError,
    SourceError,
)
from scout.core.state import SourceState, SourceStatus
from scout.search.sources.city_page import TownSource
from scout.search.steps.by_town import survey_by_town
from scout.search.steps.discover import survey
from scout.search.steps.kit import DAY, Visit, aside
from scout.search.steps.pages import open_pages

log = logging.getLogger(__name__)

_CLOSED_LIST = (
    "Ce site demande aux programmes comme Scout de ne pas lire sa liste d'annonces."
    " Scout s'en abstient, et reviendra voir demain."
)
_BUG = (
    "Un défaut de Scout l'empêche de lire ce site."
    " Mettez Scout à jour ; si le problème dure, signalez-le."
)


def is_welcome(state: SourceState, now: datetime) -> bool:
    """Whether a pass goes there: the user left it on, and the site didn't ask for a rest."""
    return state.enabled and (state.paused_until is None or state.paused_until <= now)


async def go_round(visit: Visit) -> bool | None:
    """Survey a site, open its pages, and save its state. False when it never answered, None
    when it was asked nothing.

    Its troubles stay its own: they are saved, and ``visit.problem`` tells the user.
    """
    try:
        is_surveyed = await _survey(visit)
        await open_pages(visit)
        if is_surveyed:
            await aside(visit.kit.store.sources.worked, visit.key, visit.kit.clock.now())
    except SourceError as error:
        log.warning("%s: %s", visit.key, error, exc_info=True)
        await aside(_record, visit, error)
        silent = isinstance(error, SiteUnreachableError) and not isinstance(error, SiteBrokenError)
        return visit.answered or not silent
    except ScoutError:  # the database, or a search that can't be read
        raise
    except Exception:
        log.exception("%s: unexpected error", visit.key)
        await aside(_record, visit, SiteChangedError(_BUG))
        return True
    return visit.answered or visit.opened > 0 or None


async def _survey(visit: Visit) -> bool:
    """False when its list has to wait for tomorrow. That is no trouble, and the pages of the
    listings that it gave before are opened all the same."""
    try:
        if isinstance(visit.source, TownSource):
            await survey_by_town(visit, visit.source)
        else:
            await survey(visit, visit.source)
    except DailyLimitError as error:
        log.info("%s: %s", visit.key, error)
        return False
    return True


def _record(visit: Visit, error: SourceError) -> None:
    """Save the state of a site in trouble, and what the user is told."""
    sources, key, now = visit.kit.store.sources, visit.key, visit.kit.clock.now()
    visit.problem = str(error)
    match error:
        case SiteRefusedError():
            pass  # already done by the door, which knows until when
        case PageClosedError():  # the list itself: a listing closed on its own stops nothing
            visit.problem = _CLOSED_LIST
            sources.refused(key, now, now + DAY, visit.problem)
        case SiteUnreachableError():
            sources.failed(key, now, SourceStatus.UNREACHABLE, visit.problem)
        case _:
            sources.failed(key, now, SourceStatus.CHANGED, visit.problem)
