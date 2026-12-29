"""Puts the loop together and runs it. The only place that knows every part."""

import asyncio
import logging
import signal
from collections.abc import Callable, Coroutine, Sequence
from contextlib import suppress
from datetime import timedelta
from functools import partial
from types import FrameType
from typing import Any

from scout import notify
from scout.brain.calls import Asks, Brain
from scout.brain.compare_listings import compare_listings
from scout.brain.guard import Guard
from scout.brain.read_alert import read_cards
from scout.brain.read_listing import read_listings
from scout.brain.read_page import read_page
from scout.brain.runtime import Claude
from scout.brain.score_listing import weigh_listings
from scout.core.clock import Clock, SystemClock
from scout.core.errors import StoreError
from scout.core.geo import load_towns
from scout.core.lock import FolderLock
from scout.core.paths import Home
from scout.core.scope import Scope
from scout.core.secrets import Keychain
from scout.core.settings import ClaudeSettings, Settings
from scout.core.state import Control, ControlKind, PauseReason, TaskName
from scout.search.enrich import SERVICES
from scout.search.fetch import Web
from scout.search.group import compare
from scout.search.local import READERS
from scout.search.local.directory import load_agencies
from scout.search.loop import TICK, Handler, Loop, Task
from scout.search.mail.imap import open_folder
from scout.search.rules import judge
from scout.search.sources import SOURCES
from scout.search.sources.base import Source
from scout.search.sources.city_page import TownSource
from scout.search.steps import (
    AgencyTour,
    CapturePass,
    Doors,
    Kit,
    MailboxPass,
    PublicPass,
    Reader,
    ReadingPass,
    Reception,
    aside,
    collect,
    forget_trips,
    is_welcome,
    judge_again,
    judge_property,
    look_for,
)
from scout.search.steps.telling import TellingPass
from scout.search.steps.updating import GITHUB, UpdatePass
from scout.store import Store

log = logging.getLogger(__name__)

# Ctrl-C, a service manager, a closed terminal, a closed Windows console. Windows
# may not wait for the goodbye: the lock, freed with the process, still tells the truth.
STOP_SIGNALS = ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK")


def serve(home: Home, settings: Settings, say: Callable[[str], object]) -> None:
    """Hold the lock, open the database, run the loop until it is asked to stop.

    ``say`` gives the user a French sentence: that Scout has started, once nothing
    stands in the way any more, then what no saved state can show. Ctrl-C and the
    system's stop signal are normal ends. ``ScoutError`` for what the user can fix,
    ``AlreadyRunningError`` included.
    """
    lock = FolderLock(home.lock)
    with lock:
        loop, web = assemble(home, settings, SystemClock(), say=say, still_ours=lock.is_in_place)
        _on_stop_signal(loop.request_stop)
        say("Scout est en marche tant que cette fenêtre reste ouverte. Pour l'arrêter : Ctrl-C.")
        say("Votre recherche et vos annonces, dans une autre fenêtre : scout dashboard")
        _run(_work(loop, web))
        if not lock.is_in_place():
            raise StoreError(
                f"Le dossier de Scout « {home.data} » a été déplacé, remplacé ou supprimé."
                " Scout s'est arrêté pour ne rien abîmer. Remettez ce dossier à sa place, puis"
                " relancez Scout. Sans lui, Scout repartira de zéro."
            )


def assemble(
    home: Home,
    settings: Settings,
    clock: Clock,
    *,
    say: Callable[[str], object],
    still_ours: Callable[[], bool],
) -> tuple[Loop, Web]:
    """All the parts that the user gets, around the database of this folder."""
    store = Store.open(home.database)
    store.sources.register(
        (source.info for source in SOURCES),
        (GITHUB, *(site for service in SERVICES for site in service.sites)),
    )
    store.matches.one_more_try()
    kit = Kit(store=store, towns=load_towns(), clock=clock, judge=judge, compare=compare)
    web = Web(store, home.cache, settings.search, clock)
    claude = Claude(home.empty, seen=home.claude)
    guard = Guard(claude, settings.claude, clock, limits=store.limits.applied)
    brain = Brain(claude, guard, store.brain_calls, clock)
    every = timedelta(minutes=settings.search.mailbox_minutes)
    mailbox = MailboxPass(kit, Keychain(), open_folder, every=every)
    loop = Loop(
        store,
        guard,
        tasks(
            settings,
            kit,
            SOURCES,
            web,
            reader(brain, settings.claude),
            Reception(kit, SOURCES, READERS),
            tour=AgencyTour(kit, web, READERS, load_agencies),
            mailbox=mailbox,
            public=PublicPass(kit, web, SERVICES),
            telling=TellingPass(kit, notify.show),
            updating=UpdatePass(kit, web),
        ),
        clock,
        handlers(kit, SOURCES, mailbox),
        settings=settings,
        say=say,
        still_ours=still_ours,
    )
    return loop, web


def reader(brain: Asks, settings: ClaudeSettings) -> Reader:
    """The questions of the reading pass, each to the model that the settings give it."""
    return Reader(
        read=partial(read_listings, brain, model=settings.reading_model),
        compare=partial(compare_listings, brain, model=settings.reading_model),
        weigh=partial(weigh_listings, brain, model=settings.scoring_model),
        page=partial(read_page, brain, model=settings.reading_model),
        cards=partial(read_cards, brain, model=settings.reading_model),
    )


def tasks(
    settings: Settings,
    kit: Kit,
    sources: Sequence[Source | TownSource],
    web: Doors,
    reader: Reader,
    reception: Reception,
    *,
    tour: AgencyTour | None = None,
    mailbox: MailboxPass | None = None,
    public: PublicPass | None = None,
    telling: TellingPass | None = None,
    updating: UpdatePass | None = None,
) -> tuple[Task, ...]:
    """What the loop does. Without a ``tour``, the local agencies are left alone. Without a
    ``mailbox``, so are the alerts. Without ``public``, nothing is asked of the public
    services. Without ``telling``, nothing shows outside of the dashboard. Without
    ``updating``, nobody looks for a newer Scout.
    """
    reading, captures = ReadingPass(kit, reader, reception), CapturePass(kit, reception)
    found = [
        Task(
            name=TaskName.SITES,
            label="Visite des sites",
            every=timedelta(minutes=settings.search.interval_minutes),
            at_most=timedelta(hours=2),
            run=partial(collect, kit, sources, web),
        ),
        Task(  # the user is waiting for these two in front of their screen
            name=TaskName.CAPTURES,
            label="Lecture de vos envois",
            every=TICK,
            at_most=timedelta(minutes=10),
            run=captures.run,
            wanted=captures.wanted,
        ),
        Task(
            name=TaskName.READING,
            label="Lecture des annonces",
            every=2 * TICK,
            at_most=timedelta(hours=1),
            run=reading.run,
            needs_claude=True,
            wanted=reading.wanted,
            wind_down=reading.wind_down,
        ),
    ]
    if tour is not None:
        found.append(
            Task(
                name=TaskName.AGENCIES,
                label="Tour des agences locales",
                every=timedelta(minutes=1),
                at_most=timedelta(hours=2),
                run=tour.run,
                wanted=tour.wanted,
            )
        )
    if mailbox is not None:
        found.append(
            Task(
                name=TaskName.MAILBOX,
                label="Lecture des alertes",
                every=timedelta(minutes=1),
                at_most=timedelta(minutes=30),
                run=mailbox.run,
                wanted=mailbox.wanted,
            )
        )
    if public is not None:
        found.append(
            Task(
                name=TaskName.PUBLIC,
                label="Données publiques",
                every=2 * TICK,  # a search may wait for its trips, and the user for it
                at_most=timedelta(hours=1),
                run=public.run,
                wanted=public.wanted,
            )
        )
    if telling is not None:
        found.append(
            Task(
                name=TaskName.NOTICES,
                label="Notifications",
                every=timedelta(minutes=1),
                at_most=timedelta(minutes=2),
                run=telling.run,
                wanted=telling.wanted,
            )
        )
    if updating is not None:
        found.append(
            Task(
                name=TaskName.UPDATES,
                label="Nouvelle version",
                every=timedelta(minutes=15),
                at_most=timedelta(minutes=5),
                run=updating.run,
                wanted=updating.wanted,
            )
        )
    return tuple(found)


def handlers(
    kit: Kit, sources: Sequence[Source | TownSource], mailbox: MailboxPass | None = None
) -> dict[ControlKind, Handler]:
    """The requests of the dashboard that the loop doesn't know by itself."""
    found = {
        ControlKind.SEARCH_CHANGED: partial(_search_changed, kit, sources),
        ControlKind.HOMES_CHANGED: partial(_homes_changed, kit),
    }
    return found if mailbox is None else {**found, ControlKind.TEST_MAILBOX: mailbox.test}


async def _search_changed(
    kit: Kit, sources: Sequence[Source | TownSource], control: Control
) -> str:
    """Judge again what is known, then go and look where no site was ever asked."""
    await aside(forget_trips, kit)
    await judge_again(kit)
    searches = kit.store.searches.all(active_only=True)
    if not searches:
        return "C'est noté. Vous n'avez plus de recherche active : Scout ne cherche rien."
    scope, lost, waiting, unknown = look_for(kit, searches)
    if len(lost) == len(searches):
        return " ".join(["C'est noté, mais Scout ne trouvera rien.", *lost])
    if len(lost) + len(waiting) == len(searches):
        return " ".join(["C'est noté.", *waiting, *lost])
    return " ".join([_go_and_look(kit, sources, scope), *waiting, *lost, *unknown])


def _go_and_look(kit: Kit, sources: Sequence[Source | TownSource], wanted: Scope) -> str:
    """Ask for a pass when a site was never asked about all of this. Returns what to say.

    A site that refuses is not waited for: no pass would go there before its pause ends.
    """
    now = kit.clock.now()
    welcome = {state.info.key for state in kit.store.sources.all() if is_welcome(state, now)}
    asked = [source.info.key for source in sources if source.info.key in welcome]
    if not asked and not kit.store.agencies.are_wanted():
        return (
            "C'est noté. Scout a revu les annonces qu'il connaît, mais aucun site ne peut être"
            " visité pour le moment : voyez la page « Sources »."
        )
    if asked and all(kit.store.sources.coverage(key).covers(wanted) for key in asked):
        return "C'est noté. Scout a revu les annonces qu'il connaît avec vos critères."
    snapshot = kit.store.loop.read()
    if snapshot is not None and snapshot.pause_reason is PauseReason.USER:
        return "C'est noté. Scout est en pause : il cherchera quand vous lui direz de reprendre."
    if asked:  # the tour of the agencies sees by itself that a search has moved
        kit.store.controls.ask(ControlKind.RUN_NOW, now)
    if snapshot is not None and snapshot.pause_reason is not None:
        return "C'est noté. Scout est en pause : il cherchera dès qu'elle finira."
    return "C'est noté. Scout part chercher les annonces qui répondent à vos critères."


async def _homes_changed(kit: Kit, control: Control) -> str:
    """Judge again the homes that the user has just changed, each on the listings it has left."""
    for home in control.payload["homes"]:
        await aside(judge_property, kit, home)
    return "C'est noté. Scout a revu ces biens avec vos critères."


async def _work(loop: Loop, web: Web) -> None:
    try:
        await loop.run()
    finally:
        with suppress(TimeoutError):  # a connection that hangs ends with the process
            await asyncio.wait_for(web.close(), 5)


def _run(work: Coroutine[Any, Any, None]) -> None:
    """``asyncio.run``, except that a task deaf to its cancellation is left behind.

    ``Loop.run`` has already waited for it, and ``asyncio.run`` would wait forever.
    """
    events = asyncio.new_event_loop()
    events.set_exception_handler(_log_apart)
    try:
        events.run_until_complete(work)
    finally:
        events.close()


def _log_apart(events: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
    """What went wrong where nobody waits: the default is to complain on the user's screen."""
    log.warning("asyncio: %s", context["message"], exc_info=context.get("exception"))


def _on_stop_signal(stop: Callable[[], None]) -> None:
    """The first signal asks for a clean end, a second one of the same kind forces it."""

    def handle(number: int, frame: FrameType | None) -> None:
        signal.signal(number, signal.SIG_DFL)
        stop()

    for name in STOP_SIGNALS:
        number = getattr(signal, name, None)
        # An ignored signal stays ignored: that is how ``nohup`` keeps a program alive.
        if number is not None and signal.getsignal(number) is not signal.SIG_IGN:
            signal.signal(number, handle)
