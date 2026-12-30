"""The commands, with stand-ins for Claude, the database and the loop."""

import io
import json
import logging
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from scout import __version__, cli, demo
from scout.brain.guard import Guard, Permission, Ruling
from scout.brain.runtime import Account, Claude
from scout.core.agency import Agency, Look, Standing
from scout.core.autostart import Autostart
from scout.core.clock import SystemClock
from scout.core.errors import (
    TRIES_AGAIN,
    AlreadyRunningError,
    BrainReplyError,
    ClaudeMissingError,
    DashboardError,
    StoreError,
)
from scout.core.french import percent, when
from scout.core.lock import FolderLock, is_held
from scout.core.mailbox import MailboxStatus, mailbox_of
from scout.core.paths import Home, prepare
from scout.core.scope import Scope
from scout.core.settings import ClaudeSettings, Settings
from scout.core.state import (
    Gauge,
    LoopSnapshot,
    LoopStatus,
    PauseReason,
    Run,
    RunOutcome,
    RunReport,
    SourceInfo,
    SourceStatus,
    TaskName,
    Window,
)
from scout.dashboard import app
from scout.store import Store
from scout.store.loop_state import LoopState
from scout.store.runs import Runs
from tests.fakes import START

SOON = START + timedelta(hours=4)
FRIDAY = START + timedelta(days=2)
GAUGE = Gauge(five_hour=Window(12, SOON), weekly=Window(7, FRIDAY), read_at=START)
RUNNING = LoopSnapshot(status=LoopStatus.RUNNING, started_at=START, heartbeat_at=START)
MISSING = "Claude Code n'est pas installé. Installez-le."


@pytest.fixture
def home(private_home) -> Home:
    return Home(private_home)


@pytest.fixture
def world(monkeypatch, home):
    """What the other parts answer. An exception is raised instead."""
    world = SimpleNamespace(
        account=Account(signed_in=True, plan="max"),
        ruling=Ruling(permission=Permission.GO, gauge=GAUGE),
        held=None,  # the lock of the loop. None: what the snapshot would make one believe
        snapshot=None,
        runs=[],
        served=None,  # what ``serve`` raises
        calls=[],
    )

    def answer(name: str):
        value = getattr(world, name)
        if isinstance(value, BaseException):
            raise value
        return value

    class FakeClaude(Claude):
        def __init__(self, folder: Path, *, seen: Path) -> None:
            assert seen == home.claude
            super().__init__(folder, seen=seen)
            self.folder = folder

        async def account(self) -> Account:
            world.calls.append(("claude", self.folder, list(self.folder.iterdir())))
            return answer("account")

        async def sign_in(self) -> Account:
            world.calls.append(("sign in", self.folder, list(self.folder.iterdir())))
            return answer("account")

    class FakeGuard(Guard):
        def __init__(self, claude, settings, clock) -> None:
            super().__init__(claude, settings, clock)
            world.calls.append(("guard", settings))

        async def check(self) -> Ruling:
            return answer("ruling")

    def serve(home: Home, settings: Settings, say: Callable[[str], object]) -> None:
        world.calls.append(("serve", home, settings))
        answer("served")
        say("Scout est en marche.")

    def is_held(path: Path) -> bool:
        assert path == home.lock
        if world.held is None:
            return isinstance(world.snapshot, LoopSnapshot) and world.snapshot.is_alive(START)
        return answer("held")

    monkeypatch.setattr(cli, "Claude", FakeClaude)
    monkeypatch.setattr(cli, "Guard", FakeGuard)
    monkeypatch.setattr(cli, "serve", serve)
    monkeypatch.setattr(cli, "is_held", is_held)
    monkeypatch.setattr(LoopState, "read", lambda self: answer("snapshot"))

    def latest(self, limit: int = 20, task: str | None = None) -> list[Run]:
        return [run for run in answer("runs") if task in (None, run.task)][:limit]

    monkeypatch.setattr(Runs, "latest", latest)
    monkeypatch.setattr(SystemClock, "now", lambda self: START)
    yield world
    scout = logging.getLogger("scout")
    for handler in [h for h in scout.handlers if isinstance(h, logging.FileHandler)]:
        scout.removeHandler(handler)
        handler.close()
    scout.setLevel(logging.NOTSET)


@pytest.fixture
def ran_before(home):
    """The loop has already run here. The stand-ins never open this file."""
    prepare(home)
    Store.open(home.database)


def write_settings(home: Home, text: str) -> None:
    home.root.mkdir(parents=True, exist_ok=True)
    home.settings_file.write_text(text, encoding="utf-8")


def show(capsys, *command: str) -> list[str]:
    """Lines printed by ``scout status``, which always succeeds and complains to nobody."""
    assert cli.main(["status", *command]) == 0
    out, err = capsys.readouterr()
    assert err == ""
    return out.splitlines()


def show_json(capsys) -> dict:
    return json.loads("\n".join(show(capsys, "--json")))


def line(lines: list[str], start: str) -> str:
    (found,) = (line.removeprefix(start) for line in lines if line.startswith(start))
    return found


# --- scout status -----------------------------------------------------------------


def test_status_before_the_first_run(world, home, capsys):
    assert show(capsys) == [
        f"Scout {__version__}",
        "État : arrêté. Pour le lancer : scout start",
        "Claude : connecté, abonnement Max",
        f"Limite de 5 heures : {percent(12)} utilisés, remise à zéro {when(SOON, START)}",
        f"Limite de la semaine : {percent(7)} utilisés, remise à zéro {when(FRIDAY, START)}",
        f"Scout s'arrête à {percent(80)}.",
        "Derniers passages : aucun",
        f"Données : {home.data}",
    ]


def test_status_leaves_no_trace_and_runs_claude_from_an_empty_folder(world, home, capsys):
    show(capsys)
    (_, folder, content), _ = world.calls
    assert content == []
    assert not folder.exists()  # a temporary one, gone by now
    assert not home.root.exists()


def test_status_uses_the_folder_kept_for_claude_once_it_is_there(world, home, ran_before, capsys):
    before, content = sorted(home.root.rglob("*")), home.database.read_bytes()
    show(capsys)
    assert world.calls[0] == ("claude", home.empty, [])
    assert sorted(home.root.rglob("*")) == before
    assert home.database.read_bytes() == content


@pytest.mark.parametrize(
    ("snapshot", "text"),
    [
        (None, "arrêté. Pour le lancer : scout start"),
        (RUNNING, "en marche"),
        (
            replace(RUNNING, next_pass_at=SOON),
            f"en marche, prochain passage {when(SOON, START)}",
        ),
        (
            replace(RUNNING, next_pass_at=SOON, working_on=("sites", "boîte")),
            "en marche, recherche en cours",
        ),
        (
            replace(RUNNING, next_pass_at=SOON, working_on=("reading", "agencies")),
            "en marche, tour des agences locales en cours",
        ),
        (
            replace(RUNNING, next_pass_at=SOON, working_on=("reading",)),
            "en marche, lecture des annonces en cours",
        ),
        (
            replace(
                RUNNING,
                status=LoopStatus.PAUSED,
                pause_reason=PauseReason.FIVE_HOUR_LIMIT,
                resume_at=SOON,
            ),
            f"en pause, limite de 5 heures atteinte. Reprise {when(SOON, START)}",
        ),
        (
            replace(RUNNING, status=LoopStatus.PAUSED, pause_reason=PauseReason.WEEKLY_LIMIT),
            "en pause, limite de la semaine atteinte",
        ),
        (
            replace(RUNNING, status=LoopStatus.PAUSED, pause_reason=PauseReason.USER),
            "en pause à votre demande",
        ),
        (
            replace(RUNNING, status=LoopStatus.STOPPED),
            f"arrêté {when(START, START)}. Pour le relancer : scout start",
        ),
        (
            replace(RUNNING, heartbeat_at=START - timedelta(hours=20)),
            "arrêté sans prévenir, dernier signe de vie "
            f"{when(START - timedelta(hours=20), START)}. Pour le relancer : scout start",
        ),
    ],
)
def test_status_says_what_the_loop_is_doing(world, ran_before, capsys, snapshot, text):
    world.snapshot = snapshot
    lines = show(capsys)
    assert line(lines, "État : ") == text
    assert not [text for text in lines if text.startswith("À corriger")]


@pytest.mark.parametrize("status", [LoopStatus.RUNNING, LoopStatus.STOPPED])
def test_status_of_a_loop_that_gives_no_news(world, ran_before, capsys, status):
    """Its disk is full: it works all the same, and only its window says so."""
    last = START - timedelta(hours=20)
    settings = Settings(ClaudeSettings(five_hour_max_percent=50))
    world.held = True
    world.snapshot = replace(
        RUNNING, status=status, heartbeat_at=last, brain_problem="Oublié.", settings=settings
    )
    lines = show(capsys)
    assert line(lines, "État : ") == f"en marche, mais sans nouvelles depuis {when(last, START)}"
    assert "relancez-le : scout stop, puis scout start" in line(lines, "À corriger : ")
    assert f"Scout s'arrête à {percent(80)}." in lines  # its settings may be older than it
    assert show_json(capsys)["loop"]["alive"] is True


def test_status_of_a_loop_that_has_just_started(world, ran_before, capsys):
    world.held = True
    lines = show(capsys)
    assert line(lines, "État : ") == "en marche"
    assert "attendez une minute" in line(lines, "À corriger : ")


@pytest.mark.parametrize("file_is_there", [False, True])
def test_status_while_the_first_run_creates_its_database(world, home, capsys, file_is_there):
    prepare(home)
    if file_is_there:
        home.database.touch()
    world.held = True
    world.snapshot = world.runs = StoreError("no such table")
    data = show_json(capsys)
    assert data["loop"] == {"alive": True, "snapshot": None}
    assert (data["last_runs"], data["problems"]) == ([], [])


def test_status_believes_the_lock_more_than_the_last_sign_of_life(world, ran_before, capsys):
    world.held = False  # killed a few seconds ago
    settings = Settings(ClaudeSettings(five_hour_max_percent=50))
    world.snapshot = replace(RUNNING, brain_problem="Oublié.", settings=settings)
    assert line(show(capsys), "État : ").startswith("arrêté sans prévenir")
    data = show_json(capsys)
    assert data["loop"]["alive"] is False
    assert data["limits"]["five_hour_max_percent"] == 80  # those of the next start
    assert data["problems"] == []


def test_status_says_that_a_newer_version_is_out(world, home, ran_before, capsys):
    assert show_json(capsys)["newer"] is None
    Store.existing(home.database).updates.keep("99.1", START)
    assert show_json(capsys)["newer"] == "99.1"
    lines = show(capsys)
    at = lines.index("Nouvelle version : 99.1. Pour l'installer, écrivez à Claude Code :")
    assert "Mets à jour Scout depuis https://github.com/G-RELIQUET/Scout" in lines[at + 1]


def test_status_says_what_the_loop_complains_about(world, ran_before, capsys):
    """Started from elsewhere, it may not find what is found from here."""
    missing = "Claude Code est introuvable sur cet ordinateur."
    world.snapshot = replace(RUNNING, brain_problem=missing)
    (problem,) = show_json(capsys)["problems"]
    assert problem.endswith(missing) and "minutes" in problem
    world.ruling = Ruling(permission=Permission.NO_CLAUDE, problem=missing)
    assert show_json(capsys)["problems"] == [missing]  # seen from here too: said once


def test_status_never_shows_a_pass_more_recent_than_the_state(
    world, ran_before, monkeypatch, capsys
):
    """The loop writes its state, then that the pass has ended: here, in the middle of the look."""
    world.snapshot = replace(RUNNING, next_pass_at=START)
    world.runs = [Run(1, "sites", START)]

    def read(self: LoopState) -> LoopSnapshot:
        world.runs = [Run(1, "sites", START, START, RunOutcome.DONE)]
        return world.snapshot

    monkeypatch.setattr(LoopState, "read", read)
    [last] = show_json(capsys)["last_runs"]
    assert last["outcome"] is None


def test_status_lists_the_last_pass_of_each_task(world, ran_before, capsys):
    """The mailbox is read every few minutes: its passes would hide all the others."""
    world.snapshot = RUNNING
    begun = [START - timedelta(hours=2 * n) for n in range(7)]
    failed = RunReport(errors=("Le site exemple ne répond pas.",))
    world.runs = [
        Run(7, "sites", begun[0]),
        Run(6, "agencies", begun[1], begun[1] + timedelta(minutes=5), RunOutcome.DONE,
            RunReport(found=1250, new=1, joined=3)),
        Run(5, "mailbox", begun[2], begun[2] + timedelta(minutes=1), RunOutcome.FAILED, failed),
        Run(5, "mailbox", begun[2], begun[2], RunOutcome.DONE),  # nor this one
        Run(4, "reading", begun[3], begun[3] + timedelta(hours=1), RunOutcome.TOO_LONG,
            RunReport(found=2)),
        Run(3, "captures", begun[4], begun[4] + timedelta(days=3), RunOutcome.INTERRUPTED),
        Run(2, "sites", begun[5], begun[5], RunOutcome.DONE),  # not the last one
    ]  # fmt: skip
    lines = show(capsys)
    start = lines.index("Derniers passages :")
    assert lines[start + 1 : -1] == [
        f"  sites, {when(begun[0], START)} : en cours",
        f"  agences locales, {when(begun[1], START)} : terminé en 5\u00a0minutes, "
        "1\u202f250 annonces trouvées, 1 nouvelle, 3 d'un bien déjà connu",
        f"  boîte aux alertes, {when(begun[2], START)} : échec",
        "    Le site exemple ne répond pas.",
        f"  lecture par Claude, {when(begun[3], START)} : trop long, arrêté avant la fin, "
        "2 annonces trouvées, 0 nouvelle",
        f"  annonces envoyées, {when(begun[4], START)} : interrompu",
    ]


@pytest.mark.parametrize("task", TaskName)
def test_status_names_every_task_in_french(world, ran_before, capsys, task):
    world.runs = [Run(1, task, START, START, RunOutcome.DONE)]
    lines = show(capsys)
    assert (
        lines[lines.index("Derniers passages :") + 1].split(",")[0].strip()
        == {
            TaskName.SITES: "sites",
            TaskName.AGENCIES: "agences locales",
            TaskName.READING: "lecture par Claude",
            TaskName.MAILBOX: "boîte aux alertes",
            TaskName.CAPTURES: "annonces envoyées",
            TaskName.PUBLIC: "services publics",
            TaskName.NOTICES: "notifications",
            TaskName.UPDATES: "nouvelle version de Scout",
        }[task]
    )
    world.snapshot = RUNNING
    next_pass = line(show(capsys), "État : ")
    world.snapshot = replace(RUNNING, working_on=(task,))
    assert (
        line(show(capsys), "État : ")
        == {
            TaskName.SITES: "en marche, recherche en cours",
            TaskName.AGENCIES: "en marche, tour des agences locales en cours",
            TaskName.READING: "en marche, lecture des annonces en cours",
            TaskName.MAILBOX: "en marche, lecture de vos alertes en cours",
            TaskName.CAPTURES: "en marche, lecture de vos envois en cours",
            TaskName.PUBLIC: "en marche, services publics interrogés en ce moment",
            TaskName.NOTICES: next_pass,  # over in a second: nobody needs to know
            TaskName.UPDATES: next_pass,
        }[task]
    )


def test_status_says_how_the_mailbox_is_doing(world, home, ran_before, capsys):
    """Never where it is: this text ends up in a ticket that everybody reads."""
    assert "aux alertes" not in "\n".join(show(capsys))
    assert show_json(capsys)["mailbox"] is None
    kept, box = Store.open(home.database).mailbox, mailbox_of("mes-alertes@gmail.com")
    kept.connect(box, START)
    assert "Boîte aux alertes : pas encore lue" in show(capsys)
    read_at = START - timedelta(hours=3)
    kept.answered(box, read_at)
    read = f"Boîte aux alertes : dernière lecture {when(read_at, START)}"
    assert read in show(capsys)
    asleep = "Cette boîte ne répond pas."
    kept.failed(box, MailboxStatus.UNREACHABLE, asleep, START)  # Scout will try again
    lines = show(capsys)
    assert lines[lines.index(read) + 1] == f"  {asleep}"
    assert not [text for text in lines if text.startswith("À corriger")]
    data = show_json(capsys)
    assert data["mailbox"] == {
        "status": "unreachable",
        "problem": asleep,
        "read_at": "2026-12-23T06:00:00Z",
    }
    assert data["problems"] == []
    kept.failed(box, MailboxStatus.REFUSED, "Ce mot de passe est refusé.", START)
    lines = show(capsys)
    problem = "Boîte aux alertes : ce mot de passe est refusé."
    assert line(lines, "À corriger : ") == problem
    assert sum("refusé" in text for text in lines) == 1
    assert show_json(capsys)["problems"] == [problem]
    said = "\n".join([*lines, json.dumps(show_json(capsys))])
    assert "mes-alertes" not in said and "gmail" not in said


@pytest.mark.parametrize(
    ("change", "promises"),
    [
        ({}, 4),
        ({"status": LoopStatus.PAUSED, "pause_reason": PauseReason.USER}, 0),
        ({"status": LoopStatus.PAUSED, "pause_reason": PauseReason.FIVE_HOUR_LIMIT}, 0),
        ({"status": LoopStatus.STOPPED}, 0),
        ({"heartbeat_at": START - timedelta(hours=1)}, 0),
    ],
)
def test_status_only_promises_what_a_running_scout_will_do(
    world, home, ran_before, capsys, change, promises
):
    store, box = Store.open(home.database), mailbox_of("mes-alertes@gmail.com")
    store.sources.register(
        [SourceInfo(key="a", label="Agence A", home="https://a.example", kinds=frozenset())]
    )
    lost = f"Ce site ne répond pas. {TRIES_AGAIN}"
    store.sources.failed("a", START, SourceStatus.UNREACHABLE, lost)
    store.mailbox.connect(box, START)
    asleep = f"Cette boîte ne répond pas. {TRIES_AGAIN} Si cela dure, ouvrez-la."
    store.mailbox.failed(box, MailboxStatus.UNREACHABLE, asleep, START)
    world.runs = [Run(1, "mailbox", START, START, RunOutcome.DONE, RunReport(errors=(asleep,)))]
    unread = f"Jauge illisible. {TRIES_AGAIN}"
    world.ruling = Ruling(permission=Permission.NO_CLAUDE, problem=unread)
    world.snapshot = replace(RUNNING, **change)
    said, for_programs = "\n".join(show(capsys)), show_json(capsys)
    assert said.count(TRIES_AGAIN) == promises
    told = [one for one in for_programs["problems"] if TRIES_AGAIN in one]
    assert bool(told) is bool(promises), "Claude reads them to the user"
    for problem in (
        "Agence A : ce site ne répond pas.",
        "Cette boîte ne répond pas.",
        "illisible.",
    ):
        assert problem in said


def test_status_counts_the_local_agencies(world, home, ran_before, capsys):
    agencies = Store.open(home.database).agencies
    near = [
        Agency(site=f"{name}.example", name=name, home=f"https://{name}.example/", offices=())
        for name in ("quai", "pont", "place")
    ]
    agencies.follow(near, Scope())
    assert "Agences locales : 0 lue sur 3 autour de votre recherche" in show(capsys)
    for one in near[:2]:
        agencies.looked(one.site, Look(standing=Standing.READ, reader="netty"), START)
    assert "Agences locales : 2 lues sur 3 autour de votre recherche" in show(capsys)
    assert show_json(capsys)["agencies"] == {"near": 3, "read": 2}
    agencies.want(False)
    assert "Agences locales" not in "\n".join(show(capsys))


def test_status_shows_the_sites_and_what_is_wrong_with_them(world, home, ran_before, capsys):
    sources = Store.open(home.database).sources
    infos = [
        SourceInfo(key=key, label=label, home=f"https://{key}.example", kinds=frozenset())
        for key, label in (("a", "Agence A"), ("b", "Agence B"), ("c", "Agence C"))
    ]
    sources.register(infos)
    assert "Sites : 3 suivis sur 3" in show(capsys)

    sources.surveyed("a", START, listed=1200, unplaced=0, coverage=Scope())
    sources.refused("b", START, SOON, "Ce site a refusé l'accès à Scout.")
    sources.closed("c", START, SOON, "Ce site est fermé.")
    assert f"  Agence C : ce site est fermé. Reprise {when(SOON, START)}." in show(capsys)
    sources.worked("c", START)
    sources.failed("c", START, SourceStatus.UNREACHABLE, "Ce site ne répond pas.")
    lines = show(capsys)
    at = lines.index(f"Sites : 3 suivis sur 3, dernière visite {when(START, START)}")
    assert lines[at + 1 : at + 3] == [
        f"  Agence B : ce site a refusé l'accès à Scout. Reprise {when(SOON, START)}.",
        "  Agence C : ce site ne répond pas.",
    ]

    # The pause is over, and Scout has not run since.
    sources.refused("b", START, START, "Ce site a refusé l'accès à Scout.")
    assert "  Agence B : ce site a refusé l'accès à Scout." in show(capsys)

    sources.enable("b", False)  # the user's choice is no longer a problem
    assert "Agence B" not in "\n".join(show(capsys))
    sites = {site["info"]["key"]: site for site in show_json(capsys)["sites"]}
    assert sites["b"]["enabled"] is False
    assert (sites["b"]["status"], sites["c"]["status"]) == ("paused", "unreachable")


def test_a_pass_cut_by_a_crash_is_not_said_to_be_running(world, ran_before, capsys):
    world.snapshot = replace(RUNNING, heartbeat_at=START - timedelta(hours=1))
    world.runs = [Run(1, "sites", START - timedelta(hours=1))]
    assert line(show(capsys), "  sites, ").endswith(" : interrompu")


@pytest.mark.parametrize(
    ("account", "text", "in_json"),
    [
        (
            ClaudeMissingError(MISSING),
            "absent de cet ordinateur",
            {"found": False, "signed_in": None, "plan": None},
        ),
        (
            Account(signed_in=False),
            "déconnecté. Pour le connecter : scout login",
            {"found": True, "signed_in": False, "plan": None},
        ),
        (
            Account(signed_in=True),
            "connecté, mais sans abonnement Claude",
            {"found": True, "signed_in": True, "plan": None},
        ),
        (
            BrainReplyError("Claude n'a pas répondu. Réessayez."),
            "inconnu",
            {"found": True, "signed_in": None, "plan": None},
        ),
    ],
)
def test_status_without_claude_still_shows_the_rest(world, capsys, account, text, in_json):
    problem = str(account) if isinstance(account, Exception) else "Reconnectez-vous."
    world.account = account
    world.ruling = Ruling(permission=Permission.NO_CLAUDE, problem=problem)
    lines = show(capsys)
    assert line(lines, "Claude : ") == text
    assert line(lines, "À corriger : ") == problem  # once, though two parts complain
    assert line(lines, "Derniers passages : ") == "aucun"
    assert not [text for text in lines if text.startswith("Limite")]

    data = show_json(capsys)
    assert data["loop"] == {"alive": False, "snapshot": None}
    assert data["claude"] == in_json
    assert (data["gauge"], data["permission"], data["problems"]) == (None, "no_claude", [problem])


def test_status_when_one_part_fails_alone(world, capsys):
    world.account = BrainReplyError("Le compte est inconnu.")
    lines = show(capsys)
    assert line(lines, "À corriger : ") == "Le compte est inconnu."
    assert line(lines, "Limite de 5 heures : ").startswith(percent(12))

    world.account = Account(signed_in=True, plan="max")
    world.ruling = StoreError("La jauge est inconnue.")
    lines = show(capsys)
    assert line(lines, "Claude : ") == "connecté, abonnement Max"
    assert not [text for text in lines if text.startswith(("Limite", "Scout s'arrête"))]
    data = show_json(capsys)
    assert (data["gauge"], data["permission"]) == (None, None)
    assert data["problems"] == ["La jauge est inconnue."]


@pytest.mark.parametrize(
    ("held", "text"), [(True, "en marche"), (False, "arrêté. Pour le lancer : scout start")]
)
def test_status_with_an_unreadable_database_still_shows_the_rest(
    world, ran_before, capsys, held, text
):
    world.held = held
    world.snapshot = world.runs = StoreError("La base est abîmée. Restaurez une copie.")
    lines = show(capsys)
    assert line(lines, "État : ") == text
    assert line(lines, "Derniers passages : ") == "inconnus"
    assert line(lines, "À corriger : ") == "La base est abîmée. Restaurez une copie."
    assert line(lines, "Claude : ") == "connecté, abonnement Max"

    data = show_json(capsys)
    assert (data["loop"], data["last_runs"]) == ({"alive": held, "snapshot": None}, None)


def test_status_when_nobody_can_tell_if_the_loop_runs(world, ran_before, capsys):
    world.held = StoreError("Scout ne peut pas utiliser son dossier.")
    lines = show(capsys)
    assert line(lines, "État : ") == "inconnu"
    assert line(lines, "À corriger : ") == "Scout ne peut pas utiliser son dossier."
    assert show_json(capsys)["loop"]["alive"] is None


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="nothing is closed to this user"
)
def test_status_when_the_data_belong_to_someone_else(monkeypatch, world, home, ran_before, capsys):
    monkeypatch.setattr(cli, "is_held", is_held)  # the real one
    home.data.chmod(0)  # as after « sudo scout run »
    try:
        lines = show(capsys)
    finally:
        home.data.chmod(0o700)
    assert line(lines, "État : ") == "inconnu"
    assert line(lines, "Derniers passages : ") == "inconnus"
    assert str(home.data) in line(lines, "À corriger : ")


def test_status_with_wrong_settings_still_shows_the_rest(world, home, capsys):
    gauge = replace(GAUGE, weekly_by_model={"haiku": Window(99, FRIDAY)})
    world.ruling = Ruling(permission=Permission.STOP, gauge=gauge)
    write_settings(home, "claude:\n  five_hour_max_percents: 60\n")
    lines = show(capsys)
    assert "« five_hour_max_percent »" in line(lines, "À corriger : ")
    assert line(lines, "Limite de 5 heures : ").startswith(percent(12))
    assert not [text for text in lines if text.startswith("Scout s'arrête")]
    assert ("guard", ClaudeSettings()) in world.calls

    data = show_json(capsys)
    assert (data["limits"], data["permission"]) == (None, None)
    assert data["gauge"]["five_hour"]["percent"] == 12


def test_status_reads_the_gauge_with_the_limits_of_the_user(world, home, capsys):
    write_settings(home, "claude:\n  five_hour_max_percent: 60\n")
    expected = f"Scout s'arrête à {percent(60)} sur 5 heures et à {percent(80)} sur la semaine."
    assert expected in show(capsys)
    assert ("guard", ClaudeSettings(five_hour_max_percent=60)) in world.calls


def test_status_follows_what_was_chosen_on_the_page(world, home, capsys):
    """It comes before the file, and the other limit stays the one of the file."""
    write_settings(home, "claude:\n  five_hour_max_percent: 60\n  weekly_max_percent: 70\n")
    home.data.mkdir(parents=True)
    Store.open(home.database).limits.choose(five_hour_max_percent=90)
    expected = f"Scout s'arrête à {percent(90)} sur 5 heures et à {percent(70)} sur la semaine."
    assert expected in show(capsys)
    limits = ClaudeSettings(five_hour_max_percent=90, weekly_max_percent=70)
    assert ("guard", limits) in world.calls


@pytest.mark.parametrize(
    ("written", "warned"),
    [
        ("claude:\n  five_hour_max_percent: 60\n", True),
        ("search:\n  interval_minutes: 240\n", True),
        ("[[[", False),  # another problem says so already
        ("dashboard:\n  port: 6000\n", False),  # the loop has nothing to do with it
        ("", False),
    ],
)
def test_status_shows_the_limits_the_loop_obeys(world, home, ran_before, capsys, written, warned):
    """It has read ``scout.yaml`` once, when it started."""
    write_settings(home, written)
    world.snapshot = replace(RUNNING, settings=Settings())
    lines = show(capsys)
    assert f"Scout s'arrête à {percent(80)}." in lines
    assert ("guard", ClaudeSettings()) in world.calls
    assert ("à son lancement" in "".join(lines)) is warned


@pytest.mark.parametrize(
    ("reached", "used", "other"), [("Sonnet", 85, "Haiku"), ("Haiku", 80, "Sonnet")]
)
def test_status_shows_which_limit_is_reached(world, home, capsys, reached, used, other):
    write_settings(home, "claude:\n  scoring_model: sonnet\n")
    gauge = replace(
        GAUGE,
        five_hour=Window(0),
        weekly_by_model={
            reached.lower(): Window(used, FRIDAY),
            other.lower(): Window(79, FRIDAY),
            "fable": Window(99, FRIDAY),  # not used by Scout
        },
    )
    world.ruling = Ruling(
        permission=Permission.STOP, gauge=gauge, pause_reason=PauseReason.WEEKLY_LIMIT
    )
    lines = show(capsys)
    assert line(lines, "Limite de 5 heures : ") == (
        f"{percent(0)} utilisé, heure de remise à zéro non précisée"
    )
    week = line(lines, f"Limite de la semaine pour {reached} : ")
    assert week.startswith(f"{percent(used)} utilisés")
    assert not [text for text in lines if "Fable" in text or other in text]
    assert f"Scout s'arrête à {percent(80)} : limite atteinte." in lines


def test_status_for_programs(world, home, ran_before, capsys):
    world.snapshot = replace(RUNNING, next_pass_at=SOON)
    world.runs = [Run(1, "sites", START, START, RunOutcome.DONE, RunReport(found=2))]
    world.ruling = Ruling(permission=Permission.GO, gauge=GAUGE, problem="À corriger l'été.")
    text = "\n".join(show(capsys, "--json"))
    data = json.loads(text)
    assert list(data) == [
        "version",
        "newer",
        "home",
        "loop",
        "claude",
        "gauge",
        "permission",
        "limits",
        "sites",
        "agencies",
        "mailbox",
        "last_runs",
        "problems",
    ]
    assert data["version"] == __version__
    assert data["home"] == str(home.root)
    assert data["loop"]["alive"] is True
    assert data["loop"]["snapshot"]["next_pass_at"] == "2026-12-23T13:00:00Z"
    assert data["claude"] == {"found": True, "signed_in": True, "plan": "max"}
    assert data["gauge"]["weekly"] == {"percent": 7, "resets_at": "2026-12-25T09:00:00Z"}
    assert data["permission"] == "go"
    assert data["limits"] == {"five_hour_max_percent": 80, "weekly_max_percent": 80}
    assert data["last_runs"][0]["outcome"] == "done"


# --- scout run --------------------------------------------------------------------


def test_run_prepares_then_hands_over_to_the_loop(world, home, capsys):
    write_settings(home, "search:\n  interval_minutes: 240\n")
    assert cli.main(["run"]) == 0
    ((_, used, settings),) = world.calls
    assert used == home
    assert settings.search.interval_minutes == 240
    assert home.empty.is_dir()
    assert capsys.readouterr() == ("Scout est en marche.\nScout est arrêté.\n", "")
    assert __version__ in (home.logs / "scout.log").read_text(encoding="utf-8")


def test_a_window_closed_too_soon_does_not_spoil_the_end(world, home, monkeypatch):
    class Gone(io.StringIO):
        def write(self, text: str) -> int:
            raise OSError(5, "Input/output error")

    monkeypatch.setattr(sys, "stdout", Gone())
    assert cli.main(["run"]) == 0
    print("Ce que Python écrirait encore.")  # goes nowhere, and does not fail
    log = (home.logs / "scout.log").read_text(encoding="utf-8")
    assert "Scout est arrêté." in log
    assert "Traceback" not in log


@pytest.mark.parametrize(("options", "level"), [([], logging.INFO), (["--verbose"], logging.DEBUG)])
def test_run_may_log_more(world, options, level):
    assert cli.main(["run", *options]) == 0
    assert logging.getLogger("scout.search").getEffectiveLevel() == level


def test_ctrl_c_is_a_normal_end(world, capsys):
    world.served = KeyboardInterrupt()
    assert cli.main(["run"]) == 0
    assert capsys.readouterr().out.endswith("Scout est arrêté.\n")


@pytest.mark.parametrize(
    "problem",
    [
        AlreadyRunningError("Scout tourne déjà."),
        StoreError("La base est abîmée. Restaurez une copie."),
    ],
)
def test_run_explains_what_stops_it(world, home, capsys, problem):
    problem.__cause__ = OSError("technical words")
    world.served = problem
    assert cli.main(["run"]) == 1
    assert capsys.readouterr() == ("", f"{problem}\n")  # never said to be running
    assert "technical words" in (home.logs / "scout.log").read_text(encoding="utf-8")


def test_run_does_not_start_with_wrong_settings(world, home, capsys):
    write_settings(home, "search:\n  interval_minutes: 5\n")
    assert cli.main(["run"]) == 1
    assert world.calls == []
    out, err = capsys.readouterr()
    assert out == ""
    assert "un nombre entier de 30 à 1440" in err


def test_run_does_not_start_when_the_disk_refuses(world, monkeypatch, tmp_path, capsys):
    (tmp_path / "file").touch()
    monkeypatch.setenv("SCOUT_HOME", str(tmp_path / "file" / "scout"))
    assert cli.main(["run"]) == 1
    assert world.calls == []
    assert "Scout ne peut pas préparer son dossier" in capsys.readouterr().err


def test_run_goes_on_without_a_log(world, home, capsys):
    home.data.mkdir(parents=True)
    home.logs.touch()  # a file where the folder should be
    assert cli.main(["run"]) == 0
    assert [name for name, *_ in world.calls] == ["serve"]
    assert "Scout ne peut pas écrire dans son journal" in capsys.readouterr().err


# --- scout start, scout stop ------------------------------------------------------


def test_start_goes_to_the_background_with_the_page_of_this_folder(home, monkeypatch, capsys):
    pages = []
    monkeypatch.setattr(app, "reopen", lambda *arguments: pages.append(arguments[0]) or True)
    monkeypatch.setattr(cli.start, "start", lambda home, say, reopen: say(str((home, reopen()))))
    assert cli.main(["start"]) == 0
    assert capsys.readouterr().out == f"{(home, True)}\n"
    assert pages == [home]


def test_start_says_what_is_wrong_in_the_settings_before_it_leaves(home, monkeypatch, capsys):
    monkeypatch.setattr(cli.start, "start", pytest.fail)
    write_settings(home, "dashboard:\n  port: beaucoup\n")
    assert cli.main(["start"]) == 1
    assert "scout.yaml" in capsys.readouterr().err


def test_the_watcher_works_on_the_folder_it_is_given(world, tmp_path, monkeypatch, capsys):
    """Started with the computer, it knows nothing of the variables of a terminal."""
    seen = []
    monkeypatch.setattr(cli.start, "watch", lambda home, asked: seen.append((home, asked)))
    command = ["start", "--watch", "--home", str(tmp_path / "ailleurs")]
    assert cli.main(command) == 0
    assert cli.main([*command, "--asked"]) == 0
    assert seen == [(Home(tmp_path / "ailleurs"), False), (Home(tmp_path / "ailleurs"), True)]
    assert (tmp_path / "ailleurs" / "data" / "logs" / "start.log").exists()
    assert capsys.readouterr() == ("", "")


def test_status_says_why_the_dashboard_does_not_start(world, home, ran_before, capsys):
    (home.logs / "dashboard.err").write_text("Le port 5757 est déjà pris.", "utf-8")
    with FolderLock(home.watch_lock):
        lines = show(capsys)
    assert "Le port 5757 est déjà pris." in line(lines, "À corriger : ")


def test_stop(home, monkeypatch, capsys):
    monkeypatch.setattr(cli.start, "stop", lambda home, say: say(f"arrêt de {home.root}"))
    assert cli.main(["stop"]) == 0
    assert capsys.readouterr().out == f"arrêt de {home.root}\n"


def test_autostart(home, monkeypatch, tmp_path, capsys):
    at_start = Autostart(home, "linux", tmp_path / "user")
    monkeypatch.setattr(cli, "Autostart", lambda home: at_start)
    assert cli.main(["autostart", "on"]) == 0
    assert at_start.is_on()
    assert "démarrera avec l'ordinateur" in capsys.readouterr().out
    assert cli.main(["autostart"]) == 0
    assert at_start.is_on(), "to ask changes nothing"
    said = capsys.readouterr().out
    assert "Scout démarre avec l'ordinateur" in said and "scout autostart off" in said
    assert cli.main(["autostart", "off"]) == 0
    assert not at_start.is_on()
    assert "ne démarrera plus" in capsys.readouterr().out
    assert cli.main(["autostart"]) == 0
    assert not at_start.is_on()
    said = capsys.readouterr().out
    assert "Scout ne démarre pas avec l'ordinateur" in said and "scout autostart on" in said
    assert cli.main(["autostart", "oui"]) == 2


@pytest.mark.parametrize("command", ["run", "dashboard"])
def test_a_half_listens_to_the_watcher_only_when_it_has_one(world, monkeypatch, command):
    listening, opened = [], []

    def serve(*arguments: object, open_browser: Callable[[str], object] = opened.append) -> None:
        open_browser("http://127.0.0.1:5757/")

    monkeypatch.setattr(app, "serve", serve)
    monkeypatch.setattr(cli.start, "when_alone", lambda: listening.append(command))
    assert cli.main([command]) == 0
    assert listening == []
    opened.clear()
    assert cli.main([command, "--watched"]) == 0
    assert listening == [command]
    assert opened == []  # started with the computer, it opens no window


# --- scout dashboard, scout demo --------------------------------------------------


def test_the_dashboard_has_its_own_log(world, home, monkeypatch, capsys):
    write_settings(home, "dashboard:\n  port: 5999\n")
    seen = []
    monkeypatch.setattr(app, "serve", lambda *arguments: seen.append(arguments))
    assert cli.main(["dashboard"]) == 0
    ((folder, settings, say),) = seen
    assert (folder, settings.dashboard.port) == (home, 5999)
    logging.getLogger("scout.dashboard").info("ready")
    say("http://127.0.0.1:5999/#ticket=secret")
    assert capsys.readouterr().out == "http://127.0.0.1:5999/#ticket=secret\n"
    written = (home.logs / "dashboard.log").read_text("utf-8")
    assert "ready" in written
    assert "ticket" not in written
    assert not (home.logs / "scout.log").exists()  # the loop may be writing there


def test_the_dashboard_explains_what_stops_it(world, monkeypatch, capsys):
    def busy(*arguments: object) -> None:
        raise DashboardError("Le port 5757 est déjà pris.")

    monkeypatch.setattr(app, "serve", busy)
    assert cli.main(["dashboard"]) == 1
    assert capsys.readouterr().err == "Le port 5757 est déjà pris.\n"


@pytest.mark.parametrize(("options", "blank"), [((), False), (("--blank",), True)])
def test_the_demonstration_leaves_the_real_data_alone(world, home, monkeypatch, options, blank):
    seen = []
    monkeypatch.setattr(demo, "run", lambda say, *, blank: seen.append(blank))
    assert cli.main(["demo", *options]) == 0
    assert seen == [blank]
    assert not home.root.exists()


# --- scout login ------------------------------------------------------------------


def test_login(world, home, capsys):
    assert cli.main(["login"]) == 0
    assert world.calls == [("sign in", home.empty, [])]
    out = capsys.readouterr().out
    assert "aussi celui de Claude Code" in out  # chosen for Scout, it changes elsewhere too
    assert out.endswith("Claude : connecté, abonnement Max\n")
    assert (home.logs / "scout.log").exists()


def test_login_needs_neither_the_settings_nor_the_database(world, home, ran_before):
    write_settings(home, "[[[")
    world.snapshot = world.runs = StoreError("La base est abîmée.")
    assert cli.main(["login"]) == 0


@pytest.mark.parametrize(
    ("account", "said"),
    [
        (ClaudeMissingError(MISSING), MISSING),
        (Account(signed_in=False), "n'a pas abouti"),
        (Account(signed_in=True), "n'a pas d'abonnement Claude"),
    ],
)
def test_login_that_fails_says_so(world, capsys, account, said):
    world.account = account
    assert cli.main(["login"]) == 1
    out, err = capsys.readouterr()
    assert said in err
    assert "abonnement Max" not in out


# --- Every command ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("command", "culprit"), [("run", "served"), ("login", "account"), ("status", "ruling")]
)
def test_an_unexpected_error_goes_to_the_log(world, home, capsys, command, culprit):
    setattr(world, culprit, ZeroDivisionError("technical words"))
    assert cli.main([command]) == 1
    log = home.logs / "scout.log"
    said = capsys.readouterr().err
    assert said == (
        f"Scout s'est arrêté sur une erreur imprévue. Le détail est dans « {log} » : "
        "montrez ce journal à la personne qui vous aide.\n"
    )
    logged = log.read_text(encoding="utf-8")
    assert "Traceback" in logged
    assert "ZeroDivisionError: technical words" in logged


def test_an_unexpected_error_without_a_log_is_still_said(world, home, capsys):
    prepare(home)
    home.logs.rmdir()
    home.logs.touch()
    world.ruling = ZeroDivisionError("technical words")
    assert cli.main(["status"]) == 1
    said = capsys.readouterr().err
    assert "Scout ne peut pas" in said
    assert "erreur imprévue" in said
    assert "Le détail est dans" not in said
    assert "technical words" not in said


def test_ctrl_c_stops_any_command_without_a_word_of_english(world, capsys):
    world.ruling = KeyboardInterrupt()
    assert cli.main(["status"]) == 1
    assert capsys.readouterr() == ("", "Interrompu.\n")


@pytest.mark.parametrize("command", [["statut"], ["status", "--jason"], ["run", "vite"]])
def test_an_unknown_command_shows_the_right_ones(command, capsys):
    assert cli.main(command) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("Scout ne connaît pas cette commande.")
    assert "scout status" in err


@pytest.mark.parametrize("command", [[], ["--help"], ["run", "--help"]])
def test_help(command, capsys, home):
    assert cli.main(command) == 0
    out, err = capsys.readouterr()
    assert all(f"scout {name}" in out for name in ("start", "stop", "status", "login", "--version"))
    assert err == ""
    assert not home.root.exists()


def test_the_module_does_the_same_as_the_command():
    done = subprocess.run(
        [sys.executable, "-m", "scout", "--version"],
        cwd=Path(__file__).parents[1],
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    assert (done.stdout, done.stderr) == (f"Scout {__version__}\n", "")


@pytest.mark.parametrize("encoding", ["cp1252", "cp850", "cp437", "ascii"])
def test_a_console_without_utf_8(world, monkeypatch, encoding):
    problem = "Été : 80\u202f%, 350\u202f000\u202f€, l’heure, 東京."
    world.ruling = Ruling(permission=Permission.GO, gauge=GAUGE, problem=problem)

    def shown(*options: str) -> str:
        console = io.TextIOWrapper(io.BytesIO(), encoding=encoding)
        monkeypatch.setattr(sys, "stdout", console)
        assert cli.main(["status", *options]) == 0
        console.flush()
        return console.buffer.getvalue().decode(encoding)

    text = shown()
    assert "12 % utilis" in text
    assert ("350 000 €" in text) == (encoding == "cp1252")
    assert ("350 000 EUR" in text) == (encoding != "cp1252")
    assert ("Été" in text) == (encoding != "ascii")
    assert "??." in text
    for_programs = shown("--json")
    assert for_programs.isascii()
    assert json.loads(for_programs)["problems"] == [problem]
