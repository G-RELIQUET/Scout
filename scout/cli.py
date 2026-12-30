"""The ``scout`` command."""

import argparse
import asyncio
import codecs
import io
import json
import logging
import os
import sys
import unicodedata
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NoReturn

from scout import __version__, start
from scout.brain.guard import Guard, Permission, Ruling
from scout.brain.runtime import Account, Claude
from scout.core.agency import AgencyState, Standing
from scout.core.autostart import Autostart
from scout.core.clock import Clock, SystemClock
from scout.core.codec import to_plain
from scout.core.errors import BrainError, ClaudeMissingError, ClaudeSignedOutError, ScoutError
from scout.core.french import about, duration, number, percent, when, without_promise
from scout.core.lock import is_held
from scout.core.logs import start_logging
from scout.core.mailbox import MailboxState, MailboxStatus
from scout.core.paths import Home, find_home, prepare
from scout.core.settings import ClaudeSettings, load_settings
from scout.core.state import (
    LoopSnapshot,
    LoopStatus,
    PauseReason,
    Run,
    RunOutcome,
    SourceState,
    TaskName,
    Window,
)
from scout.search.service import serve
from scout.store import Store

logger = logging.getLogger(__name__)

_HELP = """\
Scout cherche votre logement à votre place, avec votre abonnement Claude.

  scout start      lance Scout et ouvre votre tableau de bord
  scout stop       arrête Scout
  scout autostart  démarre Scout avec l'ordinateur : « on » pour oui, « off » pour non
  scout status     dit où en est Scout et ce qu'il y a à corriger
  scout login      ouvre la connexion officielle à Claude
  scout demo       montre Scout avec des annonces inventées
  scout --version  donne la version de Scout

Pour aider quelqu'un ou écrire un programme :

  scout run              lance la recherche seule, dans cette fenêtre
  scout dashboard        lance le tableau de bord seul, dans cette fenêtre
  scout run --verbose    note plus de détails dans le journal
  scout status --json    donne le même état, lisible par un programme
  scout demo --blank     commence sans recherche, comme au premier jour
"""


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command and return its exit code.

    ``scout start``
        Both halves in the background, then the page. See ``scout.start``.
    ``scout stop``
        End them.
    ``scout autostart on`` or ``off``
        With the computer or not, from the next session on. See ``scout.core.autostart``.
        Alone, it says which of the two it is, and changes nothing.
    ``scout run``
        Hold the lock and work until Ctrl-C or a stop signal, which are normal
        ends. ``--verbose`` logs more.
    ``scout status``
        Whether the loop is alive, paused or stopped, and until when; the real
        gauge, read on the spot, with its reset times; the limits the loop obeys;
        the sites and those in trouble; how the mailbox kept for the alerts is doing, but
        never its address; the last pass of each task; what the user has to fix.
        Works while the loop runs, and before its first run. ``--json`` prints the
        same for programs::

            {"version", "newer", "home", "loop": {"alive", "snapshot"}, "claude": {"found",
             "signed_in", "plan"}, "gauge", "permission", "limits", "sites",
             "agencies": {"near", "read"},
             "mailbox": null or {"status", "problem", "read_at"},
             "last_runs", "problems"}

    ``scout login``
        Open the official Claude sign-in, then say whether it worked.
    ``scout dashboard``
        Answer the pages until Ctrl-C, and open the browser. Beside the loop, or alone.
    ``scout demo``
        The same, with a loop that only finds invented listings. Leaves no trace.
    ``scout --version``

    Text is French, « vous », without jargon. Exit codes: 0 done, 1 an expected
    problem (the message of the ``ScoutError`` on stderr, never a traceback),
    2 a command that does not exist. Output stays readable on a Windows console
    that does not speak UTF-8.
    """
    _replace_missing_letters()
    try:
        asked = _parser().parse_args(argv)
    except SystemExit as end:  # --version, --help, or a command that does not exist
        return int(end.code or 0)
    home = find_home({"SCOUT_HOME": asked.home} if getattr(asked, "home", None) else None)
    try:
        return asked.command(home, asked)
    except ScoutError as error:
        logger.warning("Expected problem", exc_info=True)  # the cause is for the log only
        print(error, file=sys.stderr)
    except KeyboardInterrupt:
        print("Interrompu.", file=sys.stderr)
    except Exception:
        with suppress(ScoutError):  # maybe the very first command: no folder yet
            prepare(home)
        start_logging(home)
        logger.exception("Unexpected error")
        print(_describe_crash(home), file=sys.stderr)
    return 1


def _describe_crash(home: Home) -> str:
    text = "Scout s'est arrêté sur une erreur imprévue."
    log = home.logs / "scout.log"
    if log.exists():  # else ``start_logging`` has just said why
        text += f" Le détail est dans « {log} » : montrez ce journal à la personne qui vous aide."
    return text


# --- Commands ---------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    """``argparse`` only speaks English: it reads the command line, and says nothing."""

    def format_help(self) -> str:
        return _HELP

    def error(self, message: str) -> NoReturn:
        self.exit(2, f"Scout ne connaît pas cette commande.\n\n{_HELP}")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser()
    parser.add_argument("--version", action="version", version=f"Scout {__version__}")
    parser.set_defaults(command=_help)
    commands = parser.add_subparsers()
    start = commands.add_parser("start")
    start.add_argument("--watch", action="store_true")  # what runs in the background
    start.add_argument("--asked", action="store_true")  # by ``scout start``, not the computer
    start.add_argument("--home")
    start.set_defaults(command=_start)
    commands.add_parser("stop").set_defaults(command=_stop)
    autostart = commands.add_parser("autostart")
    autostart.add_argument("wanted", nargs="?", choices=("on", "off"))
    autostart.set_defaults(command=_autostart)
    run = commands.add_parser("run")
    run.add_argument("--verbose", action="store_true")
    run.add_argument("--watched", action="store_true")
    run.set_defaults(command=_run)
    status = commands.add_parser("status")
    status.add_argument("--json", action="store_true")
    status.set_defaults(command=_status)
    commands.add_parser("login").set_defaults(command=_login)
    dashboard = commands.add_parser("dashboard")
    dashboard.add_argument("--watched", action="store_true")
    dashboard.set_defaults(command=_dashboard)
    demo = commands.add_parser("demo")
    demo.add_argument("--blank", action="store_true")
    demo.set_defaults(command=_demo)
    return parser


def _help(home: Home, asked: argparse.Namespace) -> int:
    print(_HELP, end="")
    return 0


def _start(home: Home, asked: argparse.Namespace) -> int:
    from scout.dashboard import app  # heavy: the other commands do without it

    prepare(home)
    if asked.watch:
        start_logging(home, name="start.log")
        app.treat_stop_signals_as_ctrl_c()
        with suppress(KeyboardInterrupt):
            start.watch(home, asked=asked.asked)
        return 0
    load_settings(home.settings_file)  # what is wrong there is said here, not in the background
    start.start(home, _show, reopen=lambda: app.reopen(home, _show))
    return 0


def _stop(home: Home, asked: argparse.Namespace) -> int:
    start.stop(home, _show)
    return 0


def _autostart(home: Home, asked: argparse.Namespace) -> int:
    if asked.wanted == "on":
        Autostart(home).turn_on()
        _show("Scout démarrera avec l'ordinateur. Pour changer d'avis : scout autostart off")
    elif asked.wanted is None:
        if Autostart(home).is_on():
            _show("Scout démarre avec l'ordinateur. Pour l'éviter : scout autostart off")
        else:
            _show("Scout ne démarre pas avec l'ordinateur. Pour le vouloir : scout autostart on")
    else:
        Autostart(home).turn_off()
        _show("Scout ne démarrera plus avec l'ordinateur.")
    return 0


def _run(home: Home, asked: argparse.Namespace) -> int:
    prepare(home)
    settings = load_settings(home.settings_file)
    if asked.watched:
        start.when_alone()
    start_logging(home, verbose=asked.verbose)
    logger.info("Scout %s, Python %s, %s", __version__, sys.version.split()[0], sys.platform)
    with suppress(KeyboardInterrupt):
        serve(home, settings, _say)
    _say("Scout est arrêté.")
    return 0


def _dashboard(home: Home, asked: argparse.Namespace) -> int:
    from scout.dashboard import app  # heavy: the other commands do without it

    prepare(home)
    settings = load_settings(home.settings_file)
    start_logging(home, name="dashboard.log")
    with suppress(KeyboardInterrupt):
        if asked.watched:  # nobody reads what it says, and ``scout start`` opens the page
            start.when_alone()
            app.serve(home, settings, _show, open_browser=lambda address: True)
        else:
            app.serve(home, settings, _show)
    return 0


def _demo(home: Home, asked: argparse.Namespace) -> int:
    from scout import demo  # heavy too

    with suppress(KeyboardInterrupt):
        demo.run(_show, blank=asked.blank)
    _show("La démonstration est finie, et ses données sont effacées.")
    return 0


def _say(sentence: str) -> None:
    logger.info("Said: %s", sentence)
    _show(sentence)


def _show(sentence: str) -> None:
    """At once, even into a file. A closed window is no reason to end badly.

    Not in the log: what the dashboard says holds a ticket.
    """
    try:
        print(sentence, flush=True)
    except OSError:
        sys.stdout = None  # ``print`` keeps quiet from now on, and so does Python when it ends


def _login(home: Home, asked: argparse.Namespace) -> int:
    prepare(home)
    start_logging(home)
    print(
        "Scout ouvre la connexion officielle à Claude. Suivez ses indications.\n"
        "Le compte choisi sera aussi celui de Claude Code sur cet ordinateur.",
        flush=True,
    )
    account = asyncio.run(Claude(home.empty, seen=home.claude).sign_in())
    if not account.signed_in:
        raise ClaudeSignedOutError(
            "La connexion à Claude n'a pas abouti. Pour réessayer : scout login"
        )
    if account.plan is None:
        raise BrainError(
            "Vous êtes connecté, mais ce compte n'a pas d'abonnement Claude, et Scout en a "
            "besoin. Pour choisir un autre compte : scout login"
        )
    print(f"Claude : {_describe_account(account)}")
    return 0


def _status(home: Home, asked: argparse.Namespace) -> int:
    findings = _look(home)
    if asked.json:
        # Accents are escaped: the other program may expect another encoding than the console's.
        print(json.dumps(to_plain(_for_programs(findings)), indent=2))
    else:
        lines = _for_people(findings)
        print("\n".join(lines if findings.goes_on else map(without_promise, lines)))
    return 0


# --- What ``scout status`` looks at -----------------------------------------------


@dataclass(kw_only=True)
class _Findings:
    """None means that Scout could not find out."""

    home: Home
    now: datetime
    alive: bool | None = None
    snapshot: LoopSnapshot | None = None
    sites: list[SourceState] | None = None
    agencies: list[AgencyState] = field(default_factory=list)  # near the searches
    mailbox: MailboxState | None = None  # none is connected
    newer: str | None = None  # a version that was published since this one
    last_runs: list[Run] | None = None
    chosen: dict[str, int] = field(default_factory=dict)  # the limits set on the page
    limits: ClaudeSettings | None = None
    claude_found: bool = True
    account: Account | None = None
    ruling: Ruling | None = None
    problems: list[str] = field(default_factory=list)  # French: what the user has to fix

    @property
    def news(self) -> LoopSnapshot | None:
        """What the running loop says of itself, unless it has gone silent."""
        snapshot = self.snapshot
        return snapshot if self.alive and snapshot and snapshot.is_alive(self.now) else None

    @property
    def goes_on(self) -> bool:
        """Neither stopped, silent nor paused: Scout tries again by itself what has failed."""
        return self.news is not None and self.news.status is LoopStatus.RUNNING

    def note(self, problem: str | None) -> None:
        if problem and problem not in self.problems:
            self.problems.append(problem)

    @contextmanager
    def noting_problems(self) -> Iterator[None]:
        """One part that fails never hides the others."""
        try:
            yield
        except ScoutError as error:
            self.note(str(error))


def _look(home: Home) -> _Findings:
    """Creates nothing and changes nothing, even before the first run."""
    clock = SystemClock()
    findings = _Findings(home=home, now=clock.now())
    _look_at_the_loop(findings)
    with findings.noting_problems():
        for problem in start.what_is_wrong(home):
            findings.note(problem)
    _look_at_the_settings(findings)
    asyncio.run(_look_at_claude(findings, clock))
    complaint = findings.news and findings.news.brain_problem
    if complaint and complaint not in findings.problems:  # started from elsewhere, or solved since
        findings.note(f"Scout signalait ce problème il y a moins de cinq minutes. {complaint}")
    return findings


def _look_at_the_loop(findings: _Findings) -> None:
    store = None
    with findings.noting_problems():
        findings.alive = is_held(findings.home.lock)
        store = Store.existing(findings.home.database)
        if store is None:  # never run, or starting for the first time at this very moment
            findings.sites, findings.last_runs = [], []
    if store is None:
        return
    with findings.noting_problems():  # before the state, which the loop writes first
        findings.last_runs = _last_passes(store)
    with findings.noting_problems():
        findings.snapshot = store.loop.read()
        if findings.alive and findings.news is None:
            findings.note(
                "Scout est en marche, mais ne donne plus de nouvelles. S'il vient de démarrer, "
                "attendez une minute. Sinon, relancez-le : scout stop, puis scout start"
            )
    with findings.noting_problems():
        findings.sites = store.sources.all()
        if store.agencies.are_wanted():
            findings.agencies = store.agencies.all()
    with findings.noting_problems():
        findings.mailbox = box = store.mailbox.state()
        if box and box.problem and box.status is MailboxStatus.REFUSED:
            findings.note(about("Boîte aux alertes", box.problem))
    with findings.noting_problems():
        findings.newer = store.updates.after(__version__)
    with findings.noting_problems():
        findings.chosen = store.limits.chosen()


def _last_passes(store: Store) -> list[Run]:
    """The last one of each task, the most recent first: some have one every minute."""
    last = [run for task in TaskName for run in store.runs.latest(1, task)]
    return sorted(last, key=lambda run: run.started_at, reverse=True)


def _look_at_the_settings(findings: _Findings) -> None:
    """The loop reads ``scout.yaml`` when it starts: what it obeys may not be what is written."""
    written = None
    with findings.noting_problems():
        written = load_settings(findings.home.settings_file)
    obeyed = (findings.news and findings.news.settings) or written
    if obeyed is None:
        return
    findings.limits = replace(obeyed.claude, **findings.chosen)
    if written and (written.claude, written.search) != (obeyed.claude, obeyed.search):
        findings.note(
            "Le fichier « scout.yaml » a changé, et Scout suit les réglages lus à son lancement. "
            "Pour qu'il suive les nouveaux, relancez-le : scout stop, puis scout start"
        )


async def _look_at_claude(findings: _Findings, clock: Clock) -> None:
    with _empty_folder(findings.home) as folder:
        claude = Claude(folder, seen=findings.home.claude)
        try:
            findings.account = await claude.account()
        except ScoutError as error:
            findings.claude_found = not isinstance(error, ClaudeMissingError)
            findings.note(str(error))
        with findings.noting_problems():
            guard = Guard(claude, findings.limits or ClaudeSettings(), clock)
            findings.ruling = await guard.check()
            findings.note(findings.ruling.problem)


@contextmanager
def _empty_folder(home: Home) -> Iterator[Path]:
    """Where ``claude`` runs from. Before the first run, a temporary one: no trace is left."""
    if os.access(home.empty, os.X_OK):
        yield home.empty
    else:
        with TemporaryDirectory(prefix="scout-", ignore_cleanup_errors=True) as folder:
            yield Path(folder)


# --- How it is shown --------------------------------------------------------------


def _for_programs(findings: _Findings) -> dict[str, object]:
    account, ruling, limits = findings.account, findings.ruling, findings.limits
    box = findings.mailbox
    return {
        "version": __version__,
        "newer": findings.newer,
        "home": str(findings.home.root),
        "loop": {"alive": findings.alive, "snapshot": findings.snapshot},
        "claude": {
            "found": findings.claude_found,
            "signed_in": account and account.signed_in,
            "plan": account and account.plan,
        },
        "gauge": ruling and ruling.gauge,
        "permission": limits and ruling and ruling.permission,
        "limits": limits
        and {
            "five_hour_max_percent": limits.five_hour_max_percent,
            "weekly_max_percent": limits.weekly_max_percent,
        },
        "sites": findings.sites,
        "agencies": {"near": len(findings.agencies), "read": _readable(findings)},
        "mailbox": box and {"status": box.status, "problem": box.problem, "read_at": box.read_at},
        "last_runs": findings.last_runs,
        "problems": findings.problems
        if findings.goes_on
        else [without_promise(one) for one in findings.problems],
    }


def _for_people(findings: _Findings) -> Iterator[str]:
    yield f"Scout {__version__}"
    if findings.newer:
        yield f"Nouvelle version : {findings.newer}. Pour l'installer, écrivez à Claude Code :"
        yield "  « Mets à jour Scout depuis https://github.com/G-RELIQUET/Scout »"
    yield f"État : {_describe_loop(findings)}"
    if not findings.claude_found:
        yield "Claude : absent de cet ordinateur"
    elif findings.account:
        yield f"Claude : {_describe_account(findings.account)}"
    else:
        yield "Claude : inconnu"
    yield from _describe_limits(findings)
    yield from _describe_sites(findings)
    yield from _describe_agencies(findings)
    yield from _describe_mailbox(findings)
    yield from _describe_runs(findings)
    yield f"Données : {findings.home.data}"
    for problem in findings.problems:
        yield f"À corriger : {problem}"


_PAUSES = {
    PauseReason.FIVE_HOUR_LIMIT: ", limite de 5 heures atteinte",
    PauseReason.WEEKLY_LIMIT: ", limite de la semaine atteinte",
    PauseReason.USER: " à votre demande",
    None: "",
}


def _describe_loop(findings: _Findings) -> str:
    snapshot, news, now = findings.snapshot, findings.news, findings.now
    if findings.alive is None:
        return "inconnu"
    if snapshot is None:
        return "en marche" if findings.alive else "arrêté. Pour le lancer : scout start"
    last = when(snapshot.heartbeat_at, now)
    if not findings.alive:
        if snapshot.status is LoopStatus.STOPPED:
            return f"arrêté {last}. Pour le relancer : scout start"
        return f"arrêté sans prévenir, dernier signe de vie {last}. Pour le relancer : scout start"
    if news is None:
        return f"en marche, mais sans nouvelles depuis {last}"
    if news.status is LoopStatus.PAUSED:
        resume = f". Reprise {when(news.resume_at, now)}" if news.resume_at else ""
        return f"en pause{_PAUSES[news.pause_reason]}{resume}"
    if TaskName.SITES in news.working_on:
        return "en marche, recherche en cours"
    if TaskName.AGENCIES in news.working_on:
        return "en marche, tour des agences locales en cours"
    if TaskName.MAILBOX in news.working_on:
        return "en marche, lecture de vos alertes en cours"
    if TaskName.CAPTURES in news.working_on:
        return "en marche, lecture de vos envois en cours"
    if TaskName.READING in news.working_on:
        return "en marche, lecture des annonces en cours"
    if TaskName.PUBLIC in news.working_on:
        return "en marche, services publics interrogés en ce moment"
    if news.next_pass_at:
        return f"en marche, prochain passage {when(news.next_pass_at, now)}"
    return "en marche"


def _describe_account(account: Account) -> str:
    if not account.signed_in:
        return "déconnecté. Pour le connecter : scout login"
    if account.plan is None:
        return "connecté, mais sans abonnement Claude"
    return f"connecté, abonnement {account.plan.capitalize()}"


def _describe_limits(findings: _Findings) -> Iterator[str]:
    ruling, limits = findings.ruling, findings.limits
    if ruling is None or ruling.gauge is None:
        return
    gauge = ruling.gauge
    windows = {"de 5 heures": gauge.five_hour, "de la semaine": gauge.weekly}
    if limits:  # the week of one model: only shown when it is what stops Scout
        windows |= {
            f"de la semaine pour {model.capitalize()}": window
            for model, window in gauge.weekly_by_model.items()
            if (model in limits.reading_model or model in limits.scoring_model)
            and window.percent >= limits.weekly_max_percent
        }
    for name, window in windows.items():
        yield f"Limite {name} : {_describe_window(window, findings.now)}"
    if limits:
        stop = f"Scout s'arrête à {percent(limits.five_hour_max_percent)}"
        if limits.weekly_max_percent != limits.five_hour_max_percent:
            stop += f" sur 5 heures et à {percent(limits.weekly_max_percent)} sur la semaine"
        yield f"{stop}{' : limite atteinte' if ruling.permission is Permission.STOP else ''}."


def _describe_window(window: Window, now: datetime) -> str:
    used = f"{percent(window.percent)} utilisé{_s(window.percent)}"
    if window.resets_at is None:
        return f"{used}, heure de remise à zéro non précisée"
    return f"{used}, remise à zéro {when(window.resets_at, now)}"


def _describe_sites(findings: _Findings) -> Iterator[str]:
    """How many are read, and what is wrong with the others."""
    if findings.sites is None:
        yield "Sites : inconnus"
    if not findings.sites:
        return
    read = [site for site in findings.sites if site.enabled]
    surveys = [site.surveyed_at for site in read if site.surveyed_at]
    last = f", dernière visite {when(max(surveys), findings.now)}" if surveys else ""
    yield f"Sites : {len(read)} suivi{_s(len(read))} sur {len(findings.sites)}{last}"
    for site in read:
        if site.problem:
            until = site.paused_until
            is_ahead = until is not None and until > findings.now
            resume = f" Reprise {when(until, findings.now)}." if is_ahead else ""
            yield f"  {about(site.info.label, site.problem)}{resume}"


def _describe_agencies(findings: _Findings) -> Iterator[str]:
    near, many = len(findings.agencies), _readable(findings)
    if near:
        yield f"Agences locales : {many} lue{_s(many)} sur {near} autour de votre recherche"


def _readable(findings: _Findings) -> int:
    return sum(
        one.look.standing is Standing.READ and one.state.enabled for one in findings.agencies
    )


def _describe_mailbox(findings: _Findings) -> Iterator[str]:
    """Never its address: this text is made to be sent to whoever helps."""
    box = findings.mailbox
    if box is None:
        return
    read = (
        f"dernière lecture {when(box.read_at, findings.now)}" if box.read_at else "pas encore lue"
    )
    yield f"Boîte aux alertes : {read}"
    if box.problem and box.status is not MailboxStatus.REFUSED:  # else it is to be fixed
        yield f"  {box.problem}"


_OUTCOMES = {
    RunOutcome.DONE: "terminé",
    RunOutcome.FAILED: "échec",
    RunOutcome.INTERRUPTED: "interrompu",
    RunOutcome.TOO_LONG: "trop long, arrêté avant la fin",
}


_TASKS = {
    TaskName.SITES: "sites",
    TaskName.AGENCIES: "agences locales",
    TaskName.READING: "lecture par Claude",
    TaskName.MAILBOX: "boîte aux alertes",
    TaskName.CAPTURES: "annonces envoyées",
    TaskName.PUBLIC: "services publics",
    TaskName.NOTICES: "notifications",
    TaskName.UPDATES: "nouvelle version de Scout",
}


def _describe_runs(findings: _Findings) -> Iterator[str]:
    if not findings.last_runs:
        yield f"Derniers passages : {'inconnus' if findings.last_runs is None else 'aucun'}"
        return
    yield "Derniers passages :"
    for run in findings.last_runs:
        name = _TASKS.get(run.task, run.task)
        yield f"  {name}, {when(run.started_at, findings.now)} : {_describe_run(run, findings)}"
        for error in run.report.errors:
            yield f"    {error}"


def _describe_run(run: Run, findings: _Findings) -> str:
    if run.outcome is None:
        text = "en cours" if findings.alive else "interrompu"
    else:
        text = _OUTCOMES[run.outcome]
    if run.outcome is RunOutcome.DONE and run.finished_at:
        text += f" en {duration(run.finished_at - run.started_at)}"
    found, new, joined = run.report.found, run.report.new, run.report.joined
    if found:
        text += f", {number(found)} annonce{_s(found)} trouvée{_s(found)}"
        text += f", {number(new)} nouvelle{_s(new)}"
    if joined:
        text += f", {number(joined)} d'un bien déjà connu"
    return text


def _s(count: int) -> str:
    return "s" if count > 1 else ""


# --- Consoles without UTF-8 -------------------------------------------------------


def _replace_missing_letters() -> None:
    """Printing never fails, whatever letters the console knows."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="scout.simpler")


_CLOSEST = str.maketrans({"€": "EUR", "’": "'", "«": '"', "»": '"'})


def _simpler(error: UnicodeError) -> tuple[str, int]:
    """« é » becomes « e », and a narrow space an ordinary one."""
    if not isinstance(error, UnicodeEncodeError):
        raise error
    missing = error.object[error.start : error.end].translate(_CLOSEST)
    letters = [c for c in unicodedata.normalize("NFKD", missing) if not unicodedata.combining(c)]
    return "".join(letters).encode("ascii", "replace").decode("ascii"), error.end


codecs.register_error("scout.simpler", _simpler)
