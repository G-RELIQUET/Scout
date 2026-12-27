"""How Scout is doing, and the few things that may be asked of its loop."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter

from scout import __version__
from scout.core.agency import Standing
from scout.core.french import about, when
from scout.core.settings import Settings
from scout.core.state import (
    ControlKind,
    LoopSnapshot,
    LoopStatus,
    PauseReason,
    Run,
    RunOutcome,
    SourceState,
    SourceStatus,
    TaskName,
)
from scout.dashboard.api.tools import Id, Tools, Unable, Using
from scout.dashboard.schemas import (
    ControlReceived,
    ControlSent,
    GaugeSent,
    RunSent,
    StatusSent,
    UsageSent,
)
from scout.store import Store

router = APIRouter()
_RESTART = "Pour le relancer, tapez « scout run » dans un terminal."
_SILENT = (
    "Scout ne donne plus de nouvelles. S'il vient de démarrer, attendez une minute. Sinon, lisez"
    " ce que dit la fenêtre où il tourne, puis fermez-la : cette page vous dira comment le"
    " relancer."
)
_LACKS = {
    "search": "Aucune recherche n'est active. Réglez la vôtre dans « Ma recherche ».",
    "site": "Vous avez éteint tous les sites. Rallumez-en au moins un dans « Sources ».",
}
_OUTCOMES = {
    None: "en cours",
    RunOutcome.DONE: "terminé",
    RunOutcome.FAILED: "échec",
    RunOutcome.INTERRUPTED: "interrompu",
    RunOutcome.TOO_LONG: "trop long, arrêté avant la fin",
}


@router.get("/status")
def status(tools: Using) -> StatusSent:
    """Asked every ten seconds by every page: only reads the database and the lock.

    The gauge and the limits are those of the loop (``LoopSnapshot``), not of the file.
    A loop whose lock is held but that gives no more news is said to be in trouble. One
    that no longer runs is « arrêté », whatever its last snapshot says.
    """
    loop = _Loop(tools.clock.now(), tools.loop_is_running(), tools.store.loop.read())
    last, news = loop.last, loop.news
    sites, runs = tools.store.sources.all(), tools.store.runs.latest(10, TaskName.SITES)
    last_ones = list(_last_passes(tools.store))
    since = tools.store.searches.active_since()
    lacks = _lacks(since, sites, tools.store)
    passes = [run for run in runs if since and run.started_at >= since]
    limits = settings_in_use(tools, last).claude
    sentence = _sentence(loop, lacks)
    found = _problems(loop, sites, last_ones, tools.store.searches.changed_at())
    problems = list(dict.fromkeys(found))
    return StatusSent(
        version=__version__,
        demo=tools.demo is not None,
        alive=loop.runs,
        status=loop.status,
        sentence=sentence,
        pause_reason=news.pause_reason if news else None,
        resume_at=news.resume_at if news else None,
        lacks=lacks,
        searching=bool(news) and TaskName.SITES in news.working_on,
        reading=bool(news) and TaskName.READING in news.working_on,
        starting=bool(news and since) and (_is_due(news) or _is_asked_to_look(tools)),
        looked=any(run.outcome is RunOutcome.DONE for run in passes),
        judged_at=tools.store.controls.last_answered(ControlKind.SEARCH_CHANGED),
        next_pass_at=news.next_pass_at if news else None,
        seen_at=last.heartbeat_at if last else None,
        gauge=_gauge(last),
        usage=_usage(tools),
        five_hour_max_percent=limits.five_hour_max_percent,
        weekly_max_percent=limits.weekly_max_percent,
        problems=[problem for problem in problems if problem not in sentence],
        sites=[site.info.label for site in sites if site.enabled],
        unread=[site.info.label for site in sites if site.enabled and site.problem],
        resting=[
            site.info.label
            for site in sites
            if site.enabled and site.problem and site.status is SourceStatus.PAUSED
        ],
        runs=[_run(run, loop) for run in runs],
    )


@router.post("/controls", status_code=202)
def ask(tools: Using, wanted: ControlReceived) -> ControlSent:
    """Left for the loop, which answers within ten seconds. 409 when it doesn't run.

    None of them lifts the stop at 80 %: the answer of the loop says so.
    """
    if not tools.loop_is_running():
        raise Unable(409, f"Scout est arrêté. {_RESTART}")
    control = tools.store.controls.ask(ControlKind(wanted.kind), tools.clock.now())
    return ControlSent(id=control, answer=None)


@router.get("/controls/{control_id}")
def answer(tools: Using, control_id: Id) -> ControlSent:
    """404 when there is no such request."""
    control = tools.store.controls.get(control_id)
    if control is None:
        raise Unable(404, "Cette demande n'existe plus. Refaites-la si besoin.")
    return ControlSent(id=control.id, answer=control.answer)


def settings_in_use(tools: Tools, last: LoopSnapshot | None) -> Settings:
    """Those that the loop read when it started: ``scout.yaml`` may have changed since."""
    return (last and last.settings) or tools.settings


@dataclass(frozen=True, slots=True)
class _Loop:
    """Its lock never lies. What it last said of itself may no longer be true."""

    now: datetime
    runs: bool
    last: LoopSnapshot | None

    @property
    def news(self) -> LoopSnapshot | None:
        """What it said, as long as it holds."""
        return self.last if self.runs and self.last and self.last.is_alive(self.now) else None

    @property
    def is_silent(self) -> bool:
        """A goodbye is no silence: a new loop has just started, and has yet to speak."""
        said_goodbye = self.last is None or self.last.status is LoopStatus.STOPPED
        return self.runs and self.news is None and not said_goodbye

    @property
    def status(self) -> LoopStatus | None:
        if self.news:
            return self.news.status
        if self.runs:
            return LoopStatus.RUNNING
        return LoopStatus.STOPPED if self.last else None


def _is_due(news: LoopSnapshot) -> bool:
    """Its next pass waits for nothing more than the gauge."""
    return news.next_pass_at is not None and news.next_pass_at <= news.heartbeat_at


def _is_asked_to_look(tools: Tools) -> bool:
    """The loop hears within ten seconds that a search has changed, and may ask for a pass."""
    leads_to_a_pass = (ControlKind.SEARCH_CHANGED, ControlKind.RUN_NOW)
    return any(control.kind in leads_to_a_pass for control in tools.store.controls.waiting())


def _lacks(
    since: datetime | None, sites: list[SourceState], store: Store
) -> Literal["search", "site"] | None:
    """What leaves Scout with nothing to do, although it runs."""
    if since is None:
        return "search"
    if sites and not any(site.enabled for site in sites) and not _has_an_agency(store):
        return "site"
    return None


def _has_an_agency(store: Store) -> bool:
    """One that Scout reads, or whose site it has yet to discover."""
    return store.agencies.are_wanted() and any(
        one.state.enabled and one.look.standing in (Standing.READ, Standing.NEW)
        for one in store.agencies.all()
    )


def _sentence(loop: _Loop, lacks: str | None) -> str:
    if loop.news:
        return _activity(loop.news, loop.now, lacks)
    if loop.last is None and not loop.runs:
        return (
            "Scout n'a encore jamais été lancé."
            " Pour le lancer, tapez « scout run » dans un terminal."
        )
    if loop.runs and not loop.is_silent:
        return "Scout démarre."
    seen = when(loop.last.heartbeat_at, loop.now)
    if loop.is_silent:
        return f"Scout est en marche, mais ne donne plus de nouvelles depuis {seen}."
    if loop.last.status is LoopStatus.STOPPED:
        return f"Scout s'est arrêté {seen}. {_RESTART}"
    return f"Scout s'est arrêté sans prévenir. Dernier signe de vie : {seen}. {_RESTART}"


def _activity(news: LoopSnapshot, now: datetime, lacks: str | None) -> str:
    if news.pause_reason is PauseReason.USER:
        return "Scout est en pause, à votre demande. Il reprendra quand vous le lui demanderez."
    if news.status is LoopStatus.PAUSED:
        limit = "hebdomadaire" if news.pause_reason is PauseReason.WEEKLY_LIMIT else "de 5 heures"
        resume = when(news.resume_at, now) if news.resume_at else "dès qu'elle sera remise à zéro"
        return (
            f"Scout est en pause. La limite {limit} de votre abonnement Claude est presque"
            f" atteinte, et Scout vous laisse ce qui reste. Il reprendra {resume}."
        )
    if lacks:
        return f"Scout est en marche, mais ne cherche rien. {_LACKS[lacks]}"
    if TaskName.SITES in news.working_on:
        return "Scout est en marche. Il cherche de nouvelles annonces en ce moment."
    if TaskName.AGENCIES in news.working_on:
        return "Scout est en marche. Il fait le tour des agences locales en ce moment."
    if TaskName.READING in news.working_on:
        return "Scout est en marche. Il fait lire des annonces à Claude en ce moment."
    if news.next_pass_at:
        return f"Scout est en marche. Il retournera voir les sites {when(news.next_pass_at, now)}."
    return "Scout est en marche."


def _gauge(last: LoopSnapshot | None) -> GaugeSent | None:
    if last is None or last.gauge is None:
        return None
    return GaugeSent.model_validate(last.gauge, from_attributes=True)


def _usage(tools: Tools) -> UsageSent:
    week = tools.clock.now() - timedelta(days=7)
    calls = tools.store.brain_calls.since(week)
    return UsageSent(
        read=tools.store.listings.read_since(week),
        questions=len(calls),
        tokens=sum((call.input_tokens or 0) + (call.output_tokens or 0) for call in calls),
    )


def _problems(
    loop: _Loop, sites: list[SourceState], last_ones: list[Run], changed_at: datetime | None
) -> list[str]:
    found = [_SILENT] if loop.is_silent else []
    if loop.news and loop.news.brain_problem:
        found.append(loop.news.brain_problem)
    if loop.news:
        found += _last_words(sites, last_ones, changed_at)
    return found + [
        _describe_trouble(site, loop.now) for site in sites if site.enabled and site.problem
    ]


def _last_passes(store: Store) -> Iterator[Run]:
    """The last one of each task. A reading that went wrong is past once nothing waits for
    Claude any more: the next one, days later maybe, will have other listings to read."""
    for task in TaskName:
        for run in store.runs.latest(1, task):
            is_past = task is TaskName.READING and run.report.errors
            if not is_past or store.waits_for_claude():
                yield run


def _last_words(
    sites: list[SourceState], last_ones: list[Run], changed_at: datetime | None
) -> Iterator[str]:
    """What the last pass of each task says of itself, until the next one begins.

    What it says of a site is left out: the site says it too, in fresher words. A pass
    that went to its end only complains of a search, which may have changed since.
    """
    labels = tuple(f"{site.info.label} : " for site in sites)
    for run in last_ones:
        is_past = run.outcome is RunOutcome.DONE and changed_at and changed_at > run.started_at
        if not is_past:
            yield from (error for error in run.report.errors if not error.startswith(labels))


def _describe_trouble(site: SourceState, now: datetime) -> str:
    words = about(site.info.label, site.problem)
    if site.paused_until and site.paused_until > now:
        words += f" Reprise {when(site.paused_until, now)}."
    return words


def _run(run: Run, loop: _Loop) -> RunSent:
    # A crash leaves a pass open until the next start.
    outcome = run.outcome or (None if loop.runs else RunOutcome.INTERRUPTED)
    report = run.report
    return RunSent(
        started_at=run.started_at,
        finished_at=run.finished_at,
        outcome=outcome,
        label=_OUTCOMES[outcome],
        found=report.found,
        new=report.new,
        opened=report.opened,
        joined=report.joined,
        errors=list(report.errors),
    )
