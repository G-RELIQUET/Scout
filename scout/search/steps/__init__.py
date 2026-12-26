"""One pass over the sites: survey, sort, open, judge, follow.

Steps 1, 2, 3, 4 and 9 of docs/architecture.md. They only save what is certain, as
soon as it is, so that a pass may be cut at any ``await``: the next one starts
again from the database, without losing a listing nor opening a page twice.
Steps 5 and 8, which need Claude, are a pass of their own: see ``reading``.
"""

import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime

from scout.core.errors import (
    PageClosedError,
    ScoutError,
    SiteBrokenError,
    SiteChangedError,
    SiteRefusedError,
    SiteUnreachableError,
    SourceError,
)
from scout.core.french import about
from scout.core.state import RunReport, SourceState, SourceStatus
from scout.search.rules import nowhere, scope_of
from scout.search.sources.base import Source, Target
from scout.search.steps.discover import survey
from scout.search.steps.judging import judge_again
from scout.search.steps.kit import DAY, Doors, Judge, Kit, Visit, aside
from scout.search.steps.pages import open_pages
from scout.search.steps.reading import Reader, ReadingPass

__all__ = ["Doors", "Judge", "Kit", "Reader", "ReadingPass", "collect", "judge_again"]

log = logging.getLogger(__name__)

_CLOSED_LIST = (
    "Ce site demande aux programmes comme Scout de ne pas lire sa liste d'annonces."
    " Scout s'en abstient, et reviendra voir demain."
)
_BUG = (
    "Un défaut de Scout l'empêche de lire ce site."
    " Mettez Scout à jour ; si le problème dure, signalez-le."
)


async def collect(kit: Kit, sources: Sequence[Source], web: Doors) -> RunReport:
    """One whole pass, for the active searches.

    Every site at once, and in each one: survey, then pages, then the next pass. A site
    that is disabled or paused is left alone. A site in trouble never stops the others:
    its state is saved, and its sentence goes into ``RunReport.errors``.

    Survey
    - The target is what the active searches ask for (``rules.scope_of``).
    - A listing never seen is saved from its address. It is ``starting_stock`` unless
      the last complete survey would have shown it (``store.sources.coverage``).
    - A listing already known is marked ``still_online``, and saved again only when its
      address has changed.
    - A listing of the target that is online in the database and missing from the
      survey is withdrawn. One outside the target is left as it is: nobody looked for it.
    - Not believed: a list in which Scout can place less than half as many listings as
      in the last one accepted, for 24 hours, and one in which it can't place half of
      the listings, for ever. ``CHANGED``, and nothing is withdrawn.

    Pages
    - Never opened first, except those that every active search already discards from
      their address. News ahead, then in turn the listings to follow and the starting
      stock.
    - To follow: ``store.listings.to_follow``, once a day at most. And once a week, those
      that only their price discards, by a tenth at most: they are the next to come down.
    - A fifth of the daily limit is kept for the news of the rest of the day: neither
      the starting stock nor the follow-up may use it.
    - A page read is saved whole, and its property judged at once: the user sees it
      without waiting for the end of the pass.
    - A page that says « sold »: its listing is withdrawn, and closed for ``CLOSED_FOR``
      even when the site leaves it in its list. In the same way, a page that is no
      longer there or that leads elsewhere, but only once another page of the same pass
      shows its listing. A site out of order sends them all to the same place, and
      must not empty what the user follows: until then, the listing is shown as it is.
    - A search changed meanwhile counts at once. When it looks where this pass did not,
      the turn ends there: the next pass surveys the site again.
    - A page that can't be read, or that ``robots.txt`` closes: the listing is marked as
      opened with what its address says, so that it is shown, and not asked for again
      at every pass.
    - Five pages in a row that can't be read or lead nowhere, in as many passes as it
      takes: ``CHANGED``, until one shows its listing. Each pass tries a single one.
    - A page that never comes: shown in the same way when the next one does, or when the
      site said that this one is broken. Two in a row, or a silence at the last one:
      ``UNREACHABLE``, and they are asked for again.
    - The daily limit is no trouble: the rest waits, and nothing is said.

    State of the site
    - ``surveyed`` as soon as the survey is saved, ``worked`` at the end of a whole turn.
    - ``SiteRefusedError`` is already recorded by the door. ``SiteUnreachableError`` is
      ``UNREACHABLE``, ``SiteChangedError`` is ``CHANGED``. A list closed by ``robots.txt``
      is a refusal, for 24 hours.
    - Any other error of a source is a bug: logged with its detail, and ``CHANGED``.

    At the end, ``judge_again``. No active search: nothing is done, and the report says
    that a search has to be set. In the same way, it names each search whose settings
    leave it no town at all. Not one site answers: ``SiteUnreachableError``, whose message
    speaks of the user's own connection.
    """
    searches = await aside(kit.store.searches.all, active_only=True)
    if not searches:
        return RunReport(
            errors=("Aucune recherche n'est active. Réglez la vôtre dans « Ma recherche ».",)
        )
    target = Target(await aside(scope_of, searches, kit.towns), kit.towns)
    lost = nowhere(searches, target.scope)
    if len(lost) == len(searches):
        return RunReport(errors=tuple(lost))
    states = {state.info.key: state for state in await aside(kit.store.sources.all)}
    visits = [
        Visit(
            kit=kit,
            source=source,
            fetch=web.site(source.info),
            target=target,
            unreadable=states[source.info.key].unreadable,
        )
        for source in sources
        if is_welcome(states[source.info.key], kit.clock.now())
    ]
    # Even cut, ``gather`` waits for every site. An error that comes out is no fault of theirs.
    answers = await asyncio.gather(*map(_go_round, visits), return_exceptions=True)
    for answer in answers:
        if isinstance(answer, BaseException):
            raise answer
    await judge_again(kit)
    if visits and not any(answers):
        raise SiteUnreachableError(
            "Aucun site ne répond. Vérifiez votre connexion Internet."
            " Scout réessaiera au prochain passage."
        )
    return RunReport(
        found=sum(visit.found for visit in visits),
        new=sum(visit.new for visit in visits),
        opened=sum(visit.opened for visit in visits),
        errors=(
            *lost,
            *(about(v.source.info.label, v.problem) for v in visits if v.problem is not None),
        ),
    )


def is_welcome(state: SourceState, now: datetime) -> bool:
    """Whether a pass goes there: the user left it on, and the site didn't ask for a rest."""
    return state.enabled and (state.paused_until is None or state.paused_until <= now)


async def _go_round(visit: Visit) -> bool:
    """The whole turn of one site, whose troubles stay its own. False when it never answered."""
    try:
        await survey(visit)
        await open_pages(visit)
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
