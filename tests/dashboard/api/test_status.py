"""How Scout is doing, in one sentence, and what may be asked of its loop."""

from dataclasses import replace
from datetime import timedelta

import pytest

from scout import __version__
from scout.core.agency import Agency, Look, Standing
from scout.core.errors import TRIES_AGAIN
from scout.core.french import percent, when
from scout.core.listing import Kind
from scout.core.mailbox import Mailbox, MailboxStatus
from scout.core.scope import Scope
from scout.core.settings import ClaudeSettings, SearchSettings, Settings
from scout.core.state import (
    BrainCall,
    ControlKind,
    Gauge,
    LoopSnapshot,
    LoopStatus,
    PauseReason,
    RunOutcome,
    RunReport,
    SourceInfo,
    SourceStatus,
    TaskName,
    Window,
)
from scout.store.database import Database
from tests.fakes import START, a_listing, a_search

SECOND, MINUTE, HOUR = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1)
RESTART = "Pour le relancer, tapez « scout start » dans un terminal."
MAILBOX = Mailbox(address="mes-alertes@gmail.com", server="imap.gmail.com")
LIMIT = (
    "Scout est en pause. Votre abonnement Claude a atteint {} de sa limite {}, et Scout vous"
    " laisse le reste. Il reprendra {}."
)


@pytest.fixture
def status(client):
    def ask() -> dict:
        response = client.get("/api/status")
        assert response.status_code == 200, response.text
        return response.json()

    return ask


@pytest.fixture
def loop(store, outside, search_id):
    """What the loop, running or not, last said of itself. It has a search to work for."""

    def said(runs: bool = True, **news) -> LoopSnapshot:
        outside.loop_runs = runs
        basis = {"status": LoopStatus.RUNNING, "started_at": START, "heartbeat_at": START}
        snapshot = LoopSnapshot(**basis | news)
        store.loop.save(snapshot)
        return snapshot

    return said


@pytest.fixture
def site(store):
    """Invented sites, by their names."""
    store.sources.register(
        SourceInfo(key=label.lower(), label=label, home="https://x.example", kinds=frozenset(Kind))
        for label in ("Atlas", "Boréal", "Comète")
    )
    return lambda name, problem: store.sources.failed(
        name, START, SourceStatus.UNREACHABLE, problem
    )


@pytest.fixture
def ran(store):
    """A pass that has ended, with what it says."""

    def end(*errors: str, outcome=RunOutcome.DONE, task=TaskName.SITES, at=START) -> None:
        run = store.runs.start(task, at)
        store.runs.finish(run, outcome, RunReport(errors=errors), at + MINUTE)

    return end


# --- One sentence ---------------------------------------------------------------


def test_the_page_says_all_that_is_known_of_a_running_loop(status, loop):
    loop(
        next_pass_at=START + HOUR,
        gauge=Gauge(
            five_hour=Window(34, START + 2 * HOUR),
            weekly=Window(12),
            read_at=START - MINUTE,
            weekly_by_model={"sonnet": Window(3)},
        ),
    )
    assert status() == {
        "version": __version__,
        "newer": None,
        "demo": False,
        "alive": True,
        "mute": False,
        "status": "running",
        "sentence": (
            f"Scout est en marche. Il retournera voir les sites {when(START + HOUR, START)}."
        ),
        "pause_reason": None,
        "resume_at": None,
        "lacks": None,
        "starting": False,
        "looked": False,
        "searching": False,
        "reading": False,
        "judged_at": None,
        "last_pass_at": None,
        "next_pass_at": "2026-12-23T10:00:00Z",
        "next": f"Scout retournera voir les sites {when(START + HOUR, START)}.",
        "seen_at": "2026-12-23T09:00:00Z",
        "gauge": {
            "five_hour": {"percent": 34, "resets_at": "2026-12-23T11:00:00Z"},
            "weekly": {"percent": 12, "resets_at": None},
            "read_at": "2026-12-23T08:59:00Z",
        },
        "usage": {"read": 0, "questions": 0, "tokens": 0},
        "five_hour_max_percent": 70,
        "weekly_max_percent": 60,
        "brain_problem": None,
        "problems": [],
        "sites": [],
        "unread": [],
        "resting": [],
        "new_drops": 0,
        "runs": [],
    }


@pytest.mark.parametrize(
    ("news", "sentence"),
    [
        ({}, "Scout est en marche."),
        (
            {"working_on": ("reading", "sites"), "next_pass_at": START + HOUR},
            "Scout est en marche. Il cherche de nouvelles annonces en ce moment.",
        ),
        (
            {"working_on": ("reading",), "next_pass_at": START + HOUR},
            "Scout est en marche. Il fait lire des annonces à Claude en ce moment.",
        ),
        (
            {"working_on": ("reading", "agencies"), "next_pass_at": START + HOUR},
            "Scout est en marche. Il fait le tour des agences locales en ce moment.",
        ),
        (
            {"working_on": ("reading", "mailbox"), "next_pass_at": START + HOUR},
            "Scout est en marche. Il lit vos alertes en ce moment.",
        ),
        (
            {"working_on": ("reading", "captures"), "next_pass_at": START + HOUR},
            "Scout est en marche. Il lit ce que vous venez de lui envoyer.",
        ),
        (
            {"working_on": ("public",), "next_pass_at": START + HOUR},
            "Scout est en marche. Il interroge les services publics en ce moment.",
        ),
        (
            {"working_on": ("public", "reading"), "next_pass_at": START + HOUR},
            "Scout est en marche. Il fait lire des annonces à Claude en ce moment.",
        ),
        (
            {"working_on": ("autre",), "next_pass_at": START + HOUR},
            f"Scout est en marche. Il retournera voir les sites {when(START + HOUR, START)}.",
        ),
        (
            {"status": LoopStatus.PAUSED, "pause_reason": PauseReason.USER},
            "Scout est en pause, à votre demande. Il reprendra quand vous le lui demanderez.",
        ),
        (
            {
                "status": LoopStatus.PAUSED,
                "pause_reason": PauseReason.FIVE_HOUR_LIMIT,
                "resume_at": START + HOUR,
                "stops_at": 55,
            },
            LIMIT.format(percent(55), "de 5 heures", when(START + HOUR, START)),
        ),
        (
            {
                "status": LoopStatus.PAUSED,
                "pause_reason": PauseReason.WEEKLY_LIMIT,
                "stops_at": 80,
            },
            LIMIT.format(percent(80), "de la semaine", "dès qu'elle sera remise à zéro"),
        ),
    ],
)
def test_a_running_loop_says_what_it_does(status, loop, news, sentence):
    snapshot = loop(**news)
    answer = status()
    assert (answer["alive"], answer["status"]) == (True, snapshot.status)
    assert (answer["sentence"], answer["problems"]) == (sentence, [])
    assert answer["pause_reason"] == snapshot.pause_reason
    assert answer["searching"] is ("sites" in snapshot.working_on)
    assert answer["reading"] is ("reading" in snapshot.working_on)
    paused = "2026-12-23T10:00:00Z" if snapshot.resume_at else None
    assert answer["resume_at"] == paused


def test_a_loop_with_nothing_to_look_for_says_why(status, loop, store, site, search_id):
    loop(next_pass_at=START + HOUR, working_on=("sites",))
    assert status()["lacks"] is None, "before its first pass, Scout knows of no site"
    site("atlas", "Ce site ne répond pas.")
    for key in ("atlas", "boréal", "comète"):
        assert status()["lacks"] is None
        store.sources.enable(key, False)
    assert status()["lacks"] == "site", "no local agency near this search"
    home = "https://quai.example/"
    quai = Agency(site="quai.example", name="Quai", home=home, offices=(), town="Nantes")
    store.agencies.follow([quai], Scope())
    assert status()["lacks"] is None, "an agency to discover"
    for standing, lacks in ((Standing.READ, None), (Standing.REFUSED, "site")):
        store.agencies.looked("quai.example", Look(standing=standing), START)
        assert status()["lacks"] == lacks, standing
    store.agencies.looked("quai.example", Look(standing=Standing.READ), START)
    store.agencies.want(False)
    store.mailbox.connect(MAILBOX, START)
    assert status()["lacks"] is None, "the alerts bring what the sites would"
    store.mailbox.failed(MAILBOX, MailboxStatus.REFUSED, "Mot de passe refusé.", START)
    assert status()["lacks"] == "site", "and Scout no longer opens this mailbox"
    store.mailbox.disconnect()
    idle = "Scout est en marche, mais ne cherche rien. "
    answer = status()
    assert (answer["lacks"], answer["problems"]) == ("site", [])
    assert answer["sentence"] == (
        f"{idle}Vous avez éteint tous les sites. Rallumez-en au moins un dans « Sources »."
    )
    store.searches.save(replace(a_search(), id=search_id, active=False), START)
    answer = status()
    assert (answer["lacks"], answer["problems"]) == ("search", [])
    assert answer["sentence"] == (
        f"{idle}Aucune recherche n'est active. Réglez la vôtre dans « Ma recherche »."
    )
    loop(status=LoopStatus.PAUSED, pause_reason=PauseReason.USER)
    assert status()["sentence"].startswith("Scout est en pause, à votre demande.")


def test_without_a_site_scout_says_when_it_reads_the_alerts(status, loop, store, site):
    """It would promise to go back to sites that the user has turned off."""
    site("atlas", "Ce site ne répond pas.")
    store.mailbox.connect(MAILBOX, START)
    loop(next_pass_at=START + HOUR)
    assert "retournera voir les sites" in status()["next"], "one site is enough"
    for key in ("atlas", "boréal", "comète"):
        store.sources.enable(key, False)
    assert status()["next"] == "Scout lira vos alertes dans un instant."
    store.mailbox.answered(MAILBOX, START)
    soon = when(START + 10 * MINUTE, START)
    assert status()["next"] == f"Scout lira vos alertes {soon}."
    assert status()["sentence"] == f"Scout est en marche. Il lira vos alertes {soon}."
    hourly = Settings(search=SearchSettings(mailbox_minutes=60))
    loop(next_pass_at=START + 2 * HOUR, settings=hourly)
    assert status()["next"] == f"Scout lira vos alertes {when(START + HOUR, START)}."
    loop(status=LoopStatus.PAUSED, pause_reason=PauseReason.FIVE_HOUR_LIMIT)
    assert status()["next"] is None
    loop()
    assert status()["next"] is None, "nothing begins while the gauge can't be read"
    loop(next_pass_at=START + HOUR)
    store.mailbox.failed(MAILBOX, MailboxStatus.REFUSED, "Mot de passe refusé.", START)
    assert status()["next"] is None
    quai = Agency(site="quai.example", name="Quai", home="https://quai.example/", offices=())
    store.agencies.follow([quai], Scope())
    assert status()["next"] == "Scout visite les agences locales deux fois par jour."


def test_what_the_first_sentence_says_is_not_a_problem_too(status, loop, ran, store, search_id):
    """The last pass had nothing to look for, and says it in the same words."""
    said = "Aucune recherche n'est active. Réglez la vôtre dans « Ma recherche »."
    store.searches.save(replace(a_search(), id=search_id, active=False), START)
    loop()
    ran(said, "Votre disque est plein.", at=START + HOUR)
    answer = status()
    assert said in answer["sentence"]
    assert answer["problems"] == ["Votre disque est plein."]


def test_scout_says_that_it_never_ran(status):
    answer = status()
    assert (answer["alive"], answer["status"], answer["seen_at"]) == (False, None, None)
    assert answer["sentence"] == (
        "Scout n'a encore jamais été lancé. Pour le lancer, tapez « scout start » dans un terminal."
    )
    assert (answer["gauge"], answer["five_hour_max_percent"]) == (None, 70)
    assert (answer["problems"], answer["runs"]) == ([], [])


PROMISES = {
    "working_on": ("sites", "reading"),
    "next_pass_at": START + HOUR,
    "resume_at": START + HOUR,
    "pause_reason": PauseReason.FIVE_HOUR_LIMIT,
    "brain_problem": "Claude est déconnecté.",
}
"""What a loop said, and will not do since it no longer runs."""


@pytest.mark.parametrize(
    ("last", "sentence"),
    [
        (LoopStatus.STOPPED, f"Scout s'est arrêté {{}}. {RESTART}"),
        (
            LoopStatus.RUNNING,
            f"Scout s'est arrêté sans prévenir. Dernier signe de vie : {{}}. {RESTART}",
        ),
        (
            LoopStatus.PAUSED,
            f"Scout s'est arrêté sans prévenir. Dernier signe de vie : {{}}. {RESTART}",
        ),
    ],
)
def test_a_loop_that_no_longer_runs_keeps_none_of_its_promises(status, loop, last, sentence):
    loop(runs=False, status=last, gauge=Gauge(Window(34), Window(12), START), **PROMISES)
    answer = status()
    assert (answer["alive"], answer["status"]) == (False, "stopped")
    assert answer["sentence"] == sentence.format(when(START, START))
    assert (answer["pause_reason"], answer["resume_at"], answer["next_pass_at"]) == (None,) * 3
    assert (answer["searching"], answer["reading"], answer["problems"]) == (False, False, [])
    assert (answer["seen_at"], answer["gauge"]["five_hour"]["percent"]) == (
        "2026-12-23T09:00:00Z",
        34,
    )


def test_a_loop_that_runs_without_a_word_is_in_trouble(status, loop, clock, site):
    site("atlas", "Ce site ne répond pas.")
    loop(**PROMISES)
    clock.computer_sleeps(2 * MINUTE)
    answer = status()
    assert (answer["alive"], answer["mute"], answer["status"]) == (True, True, "running")
    assert (PROMISES["brain_problem"], answer["brain_problem"]) == ("Claude est déconnecté.", None)
    assert answer["sentence"] == (
        "Scout est en marche, mais ne donne plus de nouvelles depuis"
        f" {when(START, START + 2 * MINUTE)}."
    )
    assert (answer["resume_at"], answer["next_pass_at"]) == (None, None)
    assert (answer["searching"], answer["reading"]) == (False, False)
    silence, other = answer["problems"]
    assert silence.startswith("Scout ne donne plus de nouvelles. S'il vient de démarrer,")
    assert other == "Atlas : ce site ne répond pas."


def test_a_loop_that_starts_is_not_in_trouble(status, loop, outside, clock):
    outside.loop_runs = True
    assert (status()["status"], status()["sentence"]) == ("running", "Scout démarre.")
    loop(status=LoopStatus.STOPPED)  # the goodbye of the one before
    clock.computer_sleeps(24 * HOUR)
    answer = status()
    assert (answer["status"], answer["sentence"]) == ("running", "Scout démarre.")
    assert answer["problems"] == []


def test_the_limits_shown_are_those_that_the_loop_follows(status, loop):
    loop(settings=Settings(claude=ClaudeSettings(five_hour_max_percent=50)))
    answer = status()
    assert (answer["five_hour_max_percent"], answer["weekly_max_percent"]) == (50, 80)


# --- What the user has to fix ---------------------------------------------------


def test_the_problem_of_claude_comes_before_those_of_the_sites(status, loop, site, store):
    site("comète", "Ce site ne répond pas.")
    site("atlas", "Ce site a changé, et Scout ne sait plus le lire.")
    site("boréal", "Ce site ne répond pas.")
    store.sources.enable("boréal", False)
    loop(brain_problem="Claude est déconnecté.")
    assert status()["brain_problem"] == "Claude est déconnecté."
    assert status()["problems"] == [
        "Claude est déconnecté.",
        "Atlas : ce site a changé, et Scout ne sait plus le lire.",
        "Comète : ce site ne répond pas.",
    ]


def test_the_sites_that_could_not_be_read_are_named(status, loop, site, store):
    """An empty list says nothing of them: the page must not blame the search."""
    site("comète", "Ce site ne répond pas.")
    site("atlas", "Ce site a changé, et Scout ne sait plus le lire.")
    loop()
    answer = status()
    assert (answer["sites"], answer["unread"]) == (
        ["Atlas", "Boréal", "Comète"],
        ["Atlas", "Comète"],
    )
    store.sources.enable("atlas", False)
    assert (status()["sites"], status()["unread"]) == (["Boréal", "Comète"], ["Comète"])


def test_a_site_that_refuses_is_not_a_breakdown(status, loop, site, store):
    """Scout leaves it alone, and there is nothing to mend: the page says it calmly."""
    site("comète", "Ce site ne répond pas.")
    for refused in ("atlas", "boréal"):
        store.sources.refused(refused, START, START + 24 * HOUR, "Ce site a refusé une page.")
    loop()
    answer = status()
    assert answer["unread"] == ["Atlas", "Boréal", "Comète"]
    assert answer["resting"] == ["Atlas", "Boréal"]
    store.sources.enable("boréal", False)
    assert status()["resting"] == ["Atlas"]


def test_an_empty_list_is_not_the_answer_before_the_first_pass(status, loop, ran, store, client):
    """What a page says of an empty list hangs on it: nothing found, or nobody looked yet."""

    def state() -> tuple[bool, bool]:
        answer = status()
        return answer["starting"], answer["looked"]

    assert state() == (False, False), "nobody will look: Scout is not running"
    loop(next_pass_at=START)
    assert state() == (True, False), "a pass is about to start"
    loop(next_pass_at=START + HOUR)
    assert state() == (False, False), "nobody has looked, and nobody will before an hour"
    ran(at=START - HOUR)
    assert state() == (False, False), "a pass made before there was a search counts for nothing"
    ran(outcome=RunOutcome.FAILED, at=START)
    assert state() == (False, False)
    ran(at=START + MINUTE)
    assert state() == (False, True)
    run = client.post("/api/controls", json={"kind": "run_now"}).json()["id"]
    assert state() == (True, True)
    store.controls.answer(run, "C'est parti.", START + HOUR)
    assert state() == (False, True)
    store.controls.ask(ControlKind.PAUSE, START)
    assert state() == (False, True), "a pause leads to no pass"


def test_a_modified_search_will_be_looked_for_at_once(status, loop, ran, client, store, search_id):
    loop()
    ran()
    wanted = a_search(name="La même, renommée").to_plain()
    assert client.put(f"/api/searches/{search_id}", json=wanted).status_code == 200
    answer = status()
    assert (answer["starting"], answer["looked"]) == (True, True)
    assert answer["judged_at"] is None, "a list on the screen is still right"
    [heard] = store.controls.waiting()
    store.controls.answer(heard.id, "C'est noté.", START + MINUTE)
    assert status()["judged_at"] == "2026-12-23T09:01:00Z"


def test_a_reading_that_failed_is_past_once_nothing_is_left_to_read(
    status, loop, ran, add, read_by_claude, store, search_id
):
    """The next one may only begin in days: until then, there is nothing to mend."""
    home = add()
    loop()
    ran("Claude n'a pas répondu.", outcome=RunOutcome.FAILED, task=TaskName.READING)
    assert status()["problems"] == ["Claude n'a pas répondu."]
    read_by_claude(home)
    assert status()["problems"] == ["Claude n'a pas répondu."], "it is still to be weighed"
    told = store.board.estate(home).listings, store.matches.of(home)[search_id].judgments
    assert store.matches.weighed(search_id, *told, None, START)
    assert status()["problems"] == []
    ran("Votre disque est plein.")
    assert status()["problems"] == ["Votre disque est plein."], "the sites are always looked at"


def test_the_last_pass_says_what_is_wrong_with_it(status, loop, site, ran, store, add):
    add()  # for Claude to read
    site("atlas", "Ce site ne répond pas.")
    site_problem = "Atlas : ce site ne répond pas."
    loop(brain_problem="Claude est déconnecté.")
    ran("Aucun site ne répond.", outcome=RunOutcome.FAILED)
    ran("La recherche « Mer » ne couvre aucune commune.", "Atlas : Son souci d'alors.")
    ran("Claude n'a pas répondu.", outcome=RunOutcome.FAILED, task=TaskName.READING)
    assert status()["problems"] == [
        "Claude est déconnecté.",
        "La recherche « Mer » ne couvre aucune commune.",
        "Claude n'a pas répondu.",
        site_problem,
    ]
    store.runs.start(TaskName.SITES, START + HOUR)  # it may do better: nobody knows yet
    assert status()["problems"] == [
        "Claude est déconnecté.",
        "Claude n'a pas répondu.",
        site_problem,
    ]
    loop(runs=False)
    assert status()["problems"] == [site_problem]


def test_the_trouble_of_the_mailbox_is_said_once_and_until_it_is_mended(status, loop, ran, store):
    problem = "Cette boîte a refusé le mot de passe."
    store.mailbox.connect(MAILBOX, START)
    store.mailbox.failed(MAILBOX, MailboxStatus.REFUSED, problem, START)
    loop()
    ran(problem, task=TaskName.MAILBOX)
    assert status()["problems"] == ["Boîte aux alertes : cette boîte a refusé le mot de passe."]
    store.mailbox.connect(MAILBOX, START + MINUTE)  # with another password
    assert status()["problems"] == [], "whatever the last pass said"


def test_only_a_scout_that_goes_on_promises_to_try_again(status, loop, ran, store, site, clock):
    site("atlas", f"Ce site ne répond pas. {TRIES_AGAIN}")
    lost = f"Votre messagerie ne répond pas. {TRIES_AGAIN} Si cela dure, ouvrez-la."
    store.mailbox.connect(MAILBOX, START)
    store.mailbox.failed(MAILBOX, MailboxStatus.UNREACHABLE, lost, START)
    ran(f"Votre disque est occupé. {TRIES_AGAIN}")
    loop()
    assert [one.count(TRIES_AGAIN) for one in status()["problems"]] == [1, 1, 1]
    alone = [
        "Atlas : ce site ne répond pas.",
        "Boîte aux alertes : votre messagerie ne répond pas. Si cela dure, ouvrez-la.",
    ]
    for reason in (PauseReason.USER, PauseReason.FIVE_HOUR_LIMIT):
        loop(status=LoopStatus.PAUSED, pause_reason=reason)
        assert status()["problems"] == ["Votre disque est occupé.", *alone]
    loop(runs=False)
    assert status()["problems"] == alone
    loop()
    clock.computer_sleeps(2 * MINUTE)
    silence, *others = status()["problems"]
    assert (silence[:32], others) == ("Scout ne donne plus de nouvelles", alone)


def test_the_trouble_of_a_public_service_is_said_until_it_ends(status, loop, ran, store):
    closed = f"Ce service est fermé pour le moment. {TRIES_AGAIN}"
    sites = [
        SourceInfo(key=key, label=label, home=f"https://{key}.example", kinds=frozenset())
        for key, label in (("risks", "Risques"), ("trips", "Trajets (IGN)"))
    ]
    store.sources.register([], sites)
    for site in sites:
        store.sources.failed(site.key, START, SourceStatus.UNREACHABLE, closed)
    loop(status=LoopStatus.PAUSED, pause_reason=PauseReason.USER)
    told = [f"{site.label} : ce service est fermé pour le moment." for site in reversed(sites)]
    assert status()["problems"] == told, "it promises nothing before the end of the pause"
    loop()
    ran(f"Risques : {closed}", task=TaskName.PUBLIC)
    told = [f"{one} {TRIES_AGAIN}" for one in told]
    assert status()["problems"] == told
    store.sources.enable("trips", enabled=False)
    assert status()["problems"] == told[1:]
    store.sources.worked("risks", START)
    assert status()["problems"] == [], "whatever the last pass said"


def test_a_refused_notice_is_a_problem_until_the_notices_are_turned_off(status, loop, ran, store):
    loop()
    store.notices.enable(True, START)
    ran("Cet ordinateur n'a pas laissé Scout prévenir.", task=TaskName.NOTICES)
    (problem,) = status()["problems"]
    assert problem.startswith("Cet ordinateur n'a pas laissé Scout prévenir.")
    store.notices.enable(False, START)
    assert status()["problems"] == []


def test_a_refused_notice_is_past_once_a_trial_has_shown(status, loop, ran, store):
    """Allowed in the settings of the computer, then turned off and on again in « État »."""
    loop()
    store.notices.enable(True, START)
    ran("Cet ordinateur n'a pas laissé Scout prévenir.", task=TaskName.NOTICES)
    assert status()["problems"]
    store.notices.enable(False, START + HOUR)
    store.notices.enable(True, START + HOUR)
    assert status()["problems"] == []


def test_a_search_changed_since_is_no_longer_the_problem_of_the_last_pass(
    status, loop, ran, store, search_id
):
    def change(after: timedelta) -> None:
        store.searches.save(replace(a_search(), id=search_id), START + after)

    loop()
    change(HOUR)
    ran("La recherche « Mer » ne couvre aucune commune.", at=START + HOUR)
    assert len(status()["problems"]) == 1
    change(HOUR + SECOND)
    assert status()["problems"] == []
    ran("Aucun site ne répond.", outcome=RunOutcome.FAILED, at=START + 2 * HOUR)
    change(3 * HOUR)  # which has nothing to do with it
    assert status()["problems"] == ["Aucun site ne répond."]


def test_a_pass_may_end_before_there_is_any_search(status, loop, ran, store, search_id):
    store.searches.delete(search_id)
    loop()
    ran()
    ran("Aucun site ne répond.", at=START + HOUR)
    assert status()["problems"] == ["Aucun site ne répond."]


def test_a_site_left_alone_says_until_when(status, site, store, clock):
    store.sources.refused("atlas", START, START + 24 * HOUR, "Ce site a refusé une page.")
    until = when(START + 24 * HOUR, START)
    assert status()["problems"] == [f"Atlas : ce site a refusé une page. Reprise {until}."]
    clock.computer_sleeps(48 * HOUR)
    assert status()["problems"] == ["Atlas : ce site a refusé une page."]


def test_the_state_only_reads(status, loop, site, monkeypatch):
    loop()
    monkeypatch.setattr(Database, "write", lambda self: pytest.fail("the state wrote something"))
    assert status()["alive"] is True


# --- The last passes ------------------------------------------------------------


def test_the_last_ten_passes_over_the_sites_come_the_most_recent_first(status, loop, store):
    report = RunReport(found=12, new=3, opened=5, joined=2, errors=("Atlas ne répond pas.",))
    for minute in range(12):
        run = store.runs.start("sites", START + minute * MINUTE)
        store.runs.finish(run, RunOutcome.DONE, report, START + minute * MINUTE + 30 * SECOND)
        store.runs.start("reading", START + minute * MINUTE + 40 * SECOND)
    loop()
    runs = status()["runs"]
    assert len(runs) == 10
    assert runs[0] == {
        "started_at": "2026-12-23T09:11:00Z",
        "finished_at": "2026-12-23T09:11:30Z",
        "outcome": "done",
        "label": "terminé",
        "found": 12,
        "new": 3,
        "opened": 5,
        "joined": 2,
        "errors": ["Atlas ne répond pas."],
    }


@pytest.mark.parametrize("task", TaskName)
def test_the_end_of_a_pass_is_told_whatever_it_did(status, store, task):
    """What it brought may not be in its report: a list on the screen has to look again."""
    run = store.runs.start(task, START)
    assert status()["last_pass_at"] is None, "it goes on"
    store.runs.finish(run, RunOutcome.INTERRUPTED, RunReport(), START + HOUR)
    store.runs.start(task, START + 2 * HOUR)
    assert status()["last_pass_at"] == "2026-12-23T10:00:00Z"


def test_a_long_pass_ends_after_those_that_began_later(status, store, ran):
    long = store.runs.start(TaskName.SITES, START)
    for minute in range(12):
        ran(task=TaskName.MAILBOX, at=START + minute * MINUTE)
    assert status()["last_pass_at"] == "2026-12-23T09:12:00Z"
    store.runs.finish(long, RunOutcome.DONE, RunReport(), START + HOUR)
    assert status()["last_pass_at"] == "2026-12-23T10:00:00Z"


def test_what_claude_did_in_a_week_is_counted(status, store, clock):
    def ask(days: int, read: int | None, written: int | None) -> None:
        call = BrainCall(
            task="read_listing",
            model="haiku",
            input_tokens=read,
            output_tokens=written,
            duration_ms=900,
            succeeded=written is not None,
        )
        store.brain_calls.record(call, START - days * 24 * HOUR)

    ask(8, 1_000_000, 1)
    ask(6, 5_800, 2_400)
    ask(0, 1_200, 300)
    ask(0, None, None)  # it failed, and nobody knows what it cost
    for days in (8, 6, 0):
        listing = store.listings.save(
            a_listing(options={"external_id": f"A{days}"}), START, whole_page=True
        ).listing
        store.listings.read(listing, (), START - days * 24 * HOUR)
    assert status()["usage"] == {"read": 2, "questions": 3, "tokens": 9_700}


@pytest.mark.parametrize(
    ("outcome", "label"),
    [
        (RunOutcome.DONE, "terminé"),
        (RunOutcome.FAILED, "échec"),
        (RunOutcome.INTERRUPTED, "interrompu"),
        (RunOutcome.TOO_LONG, "trop long, arrêté avant la fin"),
    ],
)
def test_each_end_has_its_name(status, store, outcome, label):
    store.runs.finish(store.runs.start("sites", START), outcome, RunReport(), START)
    (run,) = status()["runs"]
    assert (run["outcome"], run["label"]) == (outcome, label)


def test_a_pass_left_open_goes_on_only_if_the_loop_does(status, loop, store):
    store.runs.start("sites", START)
    loop()
    (run,) = status()["runs"]
    assert (run["outcome"], run["label"], run["finished_at"]) == (None, "en cours", None)
    loop(runs=False)
    (run,) = status()["runs"]
    assert (run["outcome"], run["label"]) == ("interrupted", "interrompu")


# --- What may be asked of the loop ----------------------------------------------


@pytest.mark.parametrize("kind", ["pause", "resume", "run_now"])
def test_a_request_is_left_for_the_loop_which_answers_later(client, loop, store, kind):
    loop()
    response = client.post("/api/controls", json={"kind": kind})
    (control,) = store.controls.waiting()
    asked = {"id": control.id, "answer": None}
    assert (response.status_code, response.json(), control.kind) == (202, asked, ControlKind(kind))
    assert client.get(f"/api/controls/{control.id}").json() == asked
    store.controls.answer(control.id, "C'est noté.", START)
    assert client.get(f"/api/controls/{control.id}").json() == asked | {"answer": "C'est noté."}


def test_nothing_is_asked_of_a_loop_that_does_not_run(client, loop, store):
    loop(runs=False)
    response = client.post("/api/controls", json={"kind": "run_now"})
    assert response.status_code == 409
    assert response.json()["message"] == f"Scout est arrêté. {RESTART}"
    assert store.controls.waiting() == []


def test_a_page_may_not_ask_for_anything_else(client, loop, store):
    loop()
    for kind in ("search_changed", "test_mailbox", "stop"):
        assert client.post("/api/controls", json={"kind": kind}).status_code == 422
    assert store.controls.waiting() == []


def test_an_unknown_request_has_no_answer(client):
    response = client.get("/api/controls/42")
    assert response.status_code == 404
    assert response.json()["message"].startswith("Cette demande n'existe plus.")
