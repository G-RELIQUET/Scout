"""What the command says of Claude, on invented listings. The real one is never asked."""

import asyncio
import io
import json
import re
import signal
import sys
from dataclasses import replace
from datetime import timedelta
from functools import partial
from pathlib import Path

import pytest

from scout.brain.runtime import SIGNED_OUT, Claude
from scout.brain.schemas import UNUSABLE
from scout.core.errors import (
    BrainError,
    BrainReplyError,
    BudgetReachedError,
    ClaudeSignedOutError,
)
from scout.core.listing import Condition, EnergyClass, Heating
from scout.core.paths import find_home, prepare
from scout.core.state import BrainCall
from scout.store import Store
from tests.brain.fake_claude import (
    COMMAND,
    OFFLINE,
    SPENT,
    FakeClaude,
    result,
    usage_output,
    usage_report,
)
from tests.eval import reading
from tests.eval.cases import Case, load, save
from tests.fakes import START, FakeBrain, FakeClock

HOUSE = Case(
    id="maison",
    title="Maison de ville",
    description="Maison de 95 m² : 3 chambres, jardin, chauffage au gaz. Coup de cœur assuré.",
    says={
        "living_area": 95.0,
        "bedrooms": 3,
        "garden": True,
        "heating": frozenset({Heating.GAS}),
    },
    checked=True,
)
FLAT = Case(
    id="appartement",
    title="Appartement 4 pièces",
    description="Au 2e étage avec ascenseur, deux chambres et un balcon. Classe énergie D.",
    fields={"rooms": 4, "floor": 3, "energy_class": EnergyClass.D},
    says={"bedrooms": 2, "lift": True},
    open=frozenset({"outdoor_spaces"}),
    checked=True,
)
STUDIO = Case(
    id="studio",
    title="Studio",
    description="Studio refait à neuf, au calme.",
    says={"condition": Condition.RENOVATED},
    checked=True,
)
MORE = [
    Case(
        id=f"villa-{n}",
        title=f"Villa {n}",
        description=f"Villa {n} avec piscine.",
        says={"pool": True},
        checked=True,
    )
    for n in range(10)
]

RIGHT = {
    "maison": {
        "living_area": (95, "Maison de 95 m²"),
        "bedrooms": (3, "3 chambres"),
        "garden": (True, "jardin"),
        "heating": (["gas"], "chauffage au gaz"),
    },
    "appartement": {"bedrooms": (2, "deux chambres"), "lift": (True, "avec ascenseur")},
    "studio": {"condition": ("renovated", "refait à neuf")},
    **{case.id: {"pool": (True, "avec piscine")} for case in MORE},
}
"""What Claude has to say: each fact with the words that prove it."""


def but(**listings):
    """``RIGHT``, except for these facts of some listings. None: Claude leaves it out."""
    said = dict(RIGHT)
    for name, changes in listings.items():
        facts = RIGHT[name] | changes
        said[name] = {fact: one for fact, one in facts.items() if one is not None}
    return said


FOUR = (4, "3 chambres, jardin")
"""Wrong, and nothing in Scout can tell: the words may well speak of four rooms."""
ONE_ROOM_MORE = but(maison={"bedrooms": FOUR})
VIEW = (["open"], "jardin")
"""Nothing says so, but no home is discarded for its view: any words will do."""


A_CALL = BrainCall(
    task="read_listing",
    model="claude-haiku-5-5",
    input_tokens=900,
    output_tokens=300,
    duration_ms=1500,
    succeeded=True,
)


class Said(FakeBrain):
    """Claude, that says of each listing what ``turns`` hold, question after question. The last
    turn lasts. An error in its place is raised, a signal is sent to the whole program."""

    def __init__(self):
        super().__init__()
        self.turns = [RIGHT]
        self.cost = A_CALL

    async def ask(self, task, prompt, *, model, **options):
        turn = self.turns.pop(0) if len(self.turns) > 1 else self.turns[0]
        if isinstance(turn, signal.Signals):
            signal.raise_signal(turn)
            await asyncio.sleep(60)
        answers = not isinstance(turn, BaseException)
        self.answers = [_answer(prompt, turn) if answers else turn]
        if answers or isinstance(turn, BrainReplyError):  # a useless answer costs as much
            call = replace(self.cost, model=f"claude-{model}-5-5", succeeded=answers)
            self.calls.record(call, self.clock.now())
        return await super().ask(task, prompt, model=model, **options)

    @property
    def sizes(self):
        """How many listings each question was about."""
        return [question["prompt"].count("=== Fin") for question in self.asked]


def _answer(prompt, said):
    shown = re.findall(r"=== Annonce (\d+) \(\w+\) ===\n(.*?)\n=== Fin", prompt, re.S)
    names = {case.description: case.id for case in (HOUSE, FLAT, STUDIO, *MORE)}
    listings = []
    for number, text in shown:
        facts = said.get(names.get(text.splitlines()[-1]), {})
        if facts is not None:  # else the whole listing is left out
            told = {
                name: {"value": value, "quote": words} for name, (value, words) in facts.items()
            }
            listings.append({"number": int(number), "facts": told})
    return {"listings": listings}


@pytest.fixture
def clock(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(reading, "SystemClock", lambda: clock)
    return clock


@pytest.fixture
def brain(monkeypatch):
    brain = Said()

    def instead(claude, guard, calls, clock):
        brain.calls, brain.clock = calls, clock
        return brain

    monkeypatch.setattr(reading, "Brain", instead)
    return brain


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "set"
    for case in (HOUSE, FLAT, STUDIO):
        save(case, folder)
    return folder


@pytest.fixture
def run(brain, folder, clock, capsys):
    """Runs the command, which has to end with this ``code``. Gives what it shows."""

    def run(*arguments, code=None):
        clock.computer_sleeps(timedelta(hours=1))  # no two trials at the same moment
        end = None
        try:
            reading.main(arguments, folder)
        except SystemExit as stop:
            end = stop.code
        assert end == code
        return usual_spaces(capsys.readouterr().out)

    return run


def usual_spaces(text):
    return text.replace("\u202f", " ").replace("\u00a0", " ")


# --- The answers --------------------------------------------------------------------------


def test_what_claude_says_is_held_against_the_texts(brain, run, folder):
    brain.turns = [
        but(
            maison={"bedrooms": FOUR, "garden": None, "views": VIEW},
            appartement={"lift": None, "outdoor_spaces": (["balcony"], "un balcon")},
        )
    ]
    shown = re.sub(r"consigne \w{8}|(?<=gardé : ).*", "…", run())
    assert shown == (
        """\
3 annonces lues par claude-haiku-5-5 (effort low, …).

Faits justes : 4 sur les 6 donnés, soit 66,6 %. Objectif de 95 % : non atteint.
Sur d'autres annonces, on peut compter sur 29,9 % au moins : ce jeu n'en prouve pas plus.
Faits trouvés : 4 sur les 7 que disent les textes, soit 57,1 %.
Faits refusés par Scout, faute de preuve dans l'annonce : 0.
Annonces oubliées par Claude : 0.

Erreurs, le fait le plus souvent concerné d'abord :
  Chambres : 1 sur 2
    maison : attendu 3, Claude dit 4. « 3 chambres, jardin »
  Vue : 1 sur 1
    maison : le texte n'en dit rien, Claude dit dégagée. « jardin »

Oublis, que Scout montrerait « non précisé » :
  Ascenseur : 1, dans appartement
  Jardin : 1, dans maison

Par annonce : 300 tokens envoyés, 100 reçus, 0,5 s. En tout : 1 question.

Essai gardé : …
"""
    )
    assert load(folder) == [FLAT, HOUSE, STUDIO]


def test_all_right_is_said_too(run):
    shown = run()
    assert "Faits justes : 7 sur les 7 donnés, soit 100 %. Objectif de 95 % : atteint." in shown
    assert "Aucune erreur." in shown
    assert "Oublis" not in shown


def test_a_fact_without_its_proof_is_refused(brain, run):
    brain.turns = [but(maison={"garden": (True, "grand jardin arboré")})]
    shown = run()
    assert "Faits refusés par Scout, faute de preuve dans l'annonce : 1." in shown
    assert "Jardin : 1, dans maison" in shown


def test_a_listing_left_out_is_not_marked(brain, run):
    """Its facts are not missed, but the goal is not reached either: it is on the whole set."""
    brain.turns = [RIGHT | {"studio": None}]
    shown = run()
    assert brain.sizes == [3, 1, 1], "asked about alone, then an invented one to try Claude"
    assert "2 annonces lues" in shown
    assert "soit 100 %. Objectif de 95 % : à juger sur le jeu entier." in shown
    assert "Annonces oubliées par Claude : 1." in shown
    assert "Faits trouvés : 6 sur les 6" in shown


def test_a_listing_left_out_among_others_is_asked_about_again(brain, run):
    brain.turns = [RIGHT | {"studio": None}, RIGHT]
    shown = run()
    assert brain.sizes == [3, 1]
    assert "3 annonces lues" in shown
    assert "Objectif de 95 % : atteint." in shown


def test_a_claude_that_says_nothing_of_any_listing_is_in_trouble(brain, run, monkeypatch):
    monkeypatch.setattr("tests.eval.test_reading._answer", lambda prompt, said: {"listings": []})
    run(
        code="Claude ne donne pas de réponse utilisable. Réessayez plus tard. Si vous avez"
        " choisi un modèle, vérifiez son nom."
    )
    assert brain.sizes == [3, 1, 1]


def test_no_fact_at_all_has_no_mark(brain, run):
    brain.turns = [{name: {} for name in RIGHT}]
    shown = run()
    assert "Claude n'a donné aucun fait." in shown
    assert "Faits trouvés : 0 sur les 7" in shown


@pytest.mark.parametrize(
    ("share", "words"),
    [(0.9496, "94,9 %"), (0.95, "95 %"), (0.29, "29 %"), (0.9999, "99,9 %"), (1.0, "100 %")],
)
def test_a_share_is_never_rounded_up(share, words):
    assert usual_spaces(reading._share(share)) == words


@pytest.mark.parametrize(
    ("fact", "value", "words"),
    [
        ("garden", False, "non"),
        ("heating", frozenset({Heating.GAS}), "gaz"),
        ("heating", frozenset({Heating.GAS, Heating.WOOD, Heating.OTHER}), "autre, bois et gaz"),
        ("heating", frozenset(), "aucun"),
        ("condition", Condition.TO_REFRESH, "à rafraîchir"),
        ("year_built", 1930, "1930"),
        ("living_area", 1095.5, "1 095,5 m²"),
        ("rooms", 5, "5"),
        ("lift", None, "rien"),
    ],
)
def test_a_value_is_said_in_words(fact, value, words):
    assert usual_spaces(reading._said(fact, value)) == words


# --- What is read ---------------------------------------------------------------------------


def test_what_nobody_has_checked_is_left_aside(brain, run, folder):
    save(replace(STUDIO, checked=False), folder)
    shown = run()
    assert STUDIO.description not in brain.asked[0]["prompt"]
    assert "2 annonces lues" in shown
    assert "Annonces laissées de côté, faute de vérification : 1." in shown


def test_it_counts_when_asked_for_and_this_is_said(run, folder):
    save(replace(STUDIO, checked=False), folder)
    shown = run("--unchecked")
    assert "3 annonces lues" in shown
    assert "laissées de côté" not in shown
    assert "Attention, annonces que personne n'a vérifiées : 1." in shown
    assert "Objectif de 95 % : à juger sur des annonces vérifiées." in shown


@pytest.mark.parametrize(
    ("cases", "arguments", "way_out"),
    [
        ([], [], "python -m tests.eval.sheet make 50"),
        ([], ["--unchecked"], "python -m tests.eval.sheet make 50"),
        ([replace(HOUSE, checked=False)], [], "--unchecked"),
        ([HOUSE], ["--fields"], "Aucune page"),
    ],
)
def test_nothing_to_read_is_a_sentence(brain, tmp_path, cases, arguments, way_out):
    for case in cases:
        save(case, tmp_path)
    with pytest.raises(SystemExit, match=way_out):
        reading.main(arguments, tmp_path)
    assert brain.asked == []


def test_the_sites_are_mixed_and_always_in_the_same_order():
    cases = [
        Case(id=f"{site}-{n}", title="", description="", checked=True)
        for site in ("iad", "orpi")
        for n in range(20)
    ]
    chosen = partial(reading.chosen, unchecked=False, fields=False)
    assert chosen(cases[::-1]) == chosen(cases)
    assert chosen(cases[1:]) == [case for case in chosen(cases) if case is not cases[0]]
    assert {case.id.partition("-")[0] for case in chosen(cases)[:8]} == {"iad", "orpi"}


# --- How it is asked ------------------------------------------------------------------------


def test_the_model_and_the_effort_can_be_chosen(brain, run):
    shown = run("--model", "sonnet", "--effort", "high")
    assert "par claude-sonnet-5-5 (effort high, " in shown
    assert (brain.asked[0]["model"], brain.asked[0]["effort"]) == ("sonnet", "high")


def test_they_are_those_of_scout_otherwise(brain, run, private_home):
    private_home.mkdir()
    find_home().settings_file.write_text("claude:\n  reading_model: opus\n", encoding="utf-8")
    assert "par claude-opus-5-5 (effort low, " in run()
    assert (brain.asked[0]["model"], brain.asked[0]["effort"]) == ("opus", "low")


@pytest.mark.parametrize("wrong", [["--times", "0"], ["--effort", "huge"], ["--fields"]])
def test_a_wrong_option_is_refused(brain, run, wrong):
    run("--unchecked", *wrong, code=2)
    assert brain.asked == []


def test_a_useless_answer_is_asked_for_again_one_by_one(brain, run):
    brain.turns = [BrainReplyError(UNUSABLE), RIGHT]
    shown = run()
    assert brain.sizes == [3, 1, 1, 1]
    assert "Faits justes : 7 sur les 7 donnés" in shown
    assert "Réponses inutilisables : 1." in shown
    assert "Par annonce : 1 200 tokens envoyés, 400 reçus, 2 s. En tout : 4 questions." in shown


def test_a_listing_that_fails_alone_is_forgotten(brain, run):
    useless = BrainReplyError(UNUSABLE)
    brain.turns = [useless, useless, RIGHT]  # the third question is only there to try Claude
    shown = run()
    assert brain.sizes == [3, 1, 1, 1, 1]
    assert reading.CONTROL.description in brain.asked[2]["prompt"]
    assert "2 annonces lues" in shown
    assert "Annonces oubliées par Claude : 1." in shown
    assert "Réponses inutilisables : 2." in shown


def test_tokens_that_nobody_knows_are_said_to_be_missing(brain, run):
    brain.cost = replace(A_CALL, input_tokens=None, output_tokens=None)
    assert "Questions dont les tokens sont inconnus, et manquent ici : 1." in run()


# --- With the real guard, and a stand-in for the « claude » command ---------------------------


@pytest.fixture
def command(monkeypatch, tmp_path, clock):
    """It has read the studio, and nothing else."""
    fake = FakeClaude(tmp_path / "claude")
    monkeypatch.setenv("FAKE_CLAUDE", str(fake.folder))
    monkeypatch.setattr(reading, "Claude", partial(Claude, command=COMMAND))
    facts = {"condition": {"value": "renovated", "quote": "refait à neuf"}}
    answer = {"listings": [{"number": 1, "facts": facts}]}
    spent = {"claude-haiku-5-5": SPENT}
    fake.prints("ask", result("…", structured_output=answer, modelUsage=spent, duration_ms=1027))
    return fake


@pytest.fixture
def studio(tmp_path):
    save(STUDIO, tmp_path / "set")
    return tmp_path / "set"


def test_the_tokens_are_read_in_a_database_of_its_own(command, studio, capsys):
    home = find_home()
    prepare(home)
    Store.open(home.database).brain_calls.record(A_CALL, START)
    before = home.database.read_bytes()
    reading.main([], studio)
    shown = usual_spaces(capsys.readouterr().out)
    assert "Faits justes : 1 sur les 1 donnés, soit 100 %." in shown
    assert "Par annonce : 1 477 tokens envoyés, 75 reçus, 1 s. En tout : 1 question." in shown
    assert home.database.read_bytes() == before
    (question,) = command.received("ask")
    assert not Path(question["folder"]).parent.exists()  # where that database was


def test_the_limit_of_the_model_chosen_counts(command, studio):
    command.prints("usage", usage_output(usage_report(opus=95)))
    reading.main([], studio)
    with pytest.raises(SystemExit, match="limite que Scout respecte"):
        reading.main(["--model", "opus"], studio)
    assert len(command.received("ask")) == 1


@pytest.mark.parametrize(("minutes", "questions"), [(2, 1), (99, 0)])
def test_a_gauge_out_of_reach_is_waited_for(
    command, studio, clock, monkeypatch, capsys, minutes, questions
):
    async def sleep(seconds):
        waits.append(seconds)
        if len(waits) == minutes:
            command.prints("usage", usage_output(usage_report()))

    waits = []
    monkeypatch.setattr(clock, "sleep", sleep)
    command.prints("usage", usage_output(OFFLINE))
    if questions:
        reading.main([], studio)
    else:
        with pytest.raises(SystemExit, match="Réessayez plus tard"):
            reading.main([], studio)
    assert waits == [60] * min(minutes, 10)
    assert len(command.received("ask")) == questions
    assert "nouvel essai dans une minute" in capsys.readouterr().err


def test_an_account_signed_out_is_not(command, studio, clock, monkeypatch):
    monkeypatch.setattr(clock, "sleep", lambda seconds: pytest.fail("it waits in vain"))
    command.signs_out()
    with pytest.raises(SystemExit, match="scout login"):
        reading.main([], studio)


# --- Cut short ------------------------------------------------------------------------------

STOPS = [
    (BudgetReachedError("Il reprendra tout seul."), "limite que Scout respecte"),
    (ClaudeSignedOutError(SIGNED_OUT), "scout login"),
    (BrainError("Trop lent. Scout réessaiera tout seul."), "Trop lent. Réessayez plus tard."),
    (BrainReplyError(UNUSABLE), "ne donne pas de réponse utilisable. Réessayez plus tard."),
    (signal.SIGINT, "Vous avez arrêté la lecture."),
]


@pytest.mark.parametrize(("stop", "reason"), STOPS)
def test_what_was_read_before_a_stop_is_shown_as_a_part(brain, run, folder, stop, reason):
    for case in MORE:
        save(case, folder)
    brain.turns = [RIGHT, stop]
    shown = run(code=1)
    assert brain.sizes[0] == 8
    first, second, *_ = shown.splitlines()
    assert first.startswith("Résultat partiel : 8 lectures sur 13, par claude-haiku-5-5")
    assert reason in second
    assert "Objectif de 95 % : à juger sur le jeu entier." in shown
    assert len(list((folder / "runs").iterdir())) == 1


@pytest.mark.parametrize(("stop", "reason"), STOPS)
def test_a_stop_before_any_answer_is_a_sentence(brain, folder, stop, reason):
    brain.turns = [stop]
    with pytest.raises(SystemExit, match=reason):
        reading.main([], folder)
    assert not (folder / "runs").exists()


# --- Reading again --------------------------------------------------------------------------


def test_each_reading_has_its_share(brain, run):
    brain.turns = [RIGHT, ONE_ROOM_MORE, ONE_ROOM_MORE]
    shown = run("--times", "3")
    assert "3 annonces lues 3 fois par " in shown
    assert "Faits justes : 19 sur les 21 donnés, soit 90,4 %." in shown
    assert "D'une lecture à l'autre : 100 %, 85,7 %, 85,7 %." in shown
    assert "Chambres : 2 sur 6\n    maison : attendu 3, Claude dit 4 (2 fois). «" in shown
    assert "Par annonce : 300 tokens envoyés" in shown


def test_reading_again_proves_nothing_more_of_other_listings(run):
    def sure(shown):
        return next(line for line in shown.splitlines() if line.startswith("Sur d'autres"))

    assert sure(run("--times", "5")) == sure(run())


# --- Since the trial before -----------------------------------------------------------------


def test_each_trial_is_kept_with_its_settings(run, folder):
    run("--effort", "medium")
    (file,) = (folder / "runs").iterdir()
    kept = json.loads(file.read_text(encoding="utf-8"))
    assert (kept["model"], kept["effort"]) == ("claude-haiku-5-5", "medium")
    assert re.fullmatch(r"[0-9a-f]{8}", kept["instructions"])


def test_the_next_one_says_what_has_changed(brain, run):
    brain.turns = [but(maison={"bedrooms": FOUR, "views": VIEW})]
    assert "Depuis" not in run()
    good = ("good", "refait à neuf")
    brain.turns = [but(studio={"condition": good}, appartement={"lift": None})]
    since = run("--effort", "medium").partition("Depuis l'essai fait ")[2]
    first, _, others = since.partition("\n")
    assert first.endswith(" avec l'effort low, sur 3 annonces communes :")
    assert others.startswith(
        """\
  Avant : 75 % de faits justes, 85,7 % trouvés, 100 tokens reçus par annonce.
  Maintenant : 83,3 % de faits justes, 71,4 % trouvés, 100 tokens reçus par annonce.
  Faits devenus justes : 2
    maison, Chambres : attendu 3, avant 4, maintenant 3
    maison, Vue : le texte n'en dit rien, avant dégagée, maintenant rien
  Faits devenus faux : 1
    studio, État et travaux : attendu refait, avant refait, maintenant bon état
  Faits désormais oubliés : 1
    appartement, Ascenseur : attendu oui, avant oui, maintenant rien
  Claude ne répond pas deux fois pareil"""
    )


def test_only_the_last_one_with_other_settings_is_compared(run):
    run()
    assert "Depuis" not in run()
    assert "avec l'effort low, sur" in run("--effort", "medium")
    assert "Depuis" not in run("--effort", "max", "--fields")  # it measures something else
    assert "avec l'effort medium, sur" in run("--effort", "high")
    assert "avec le modèle claude-haiku-5-5, sur" in run("--effort", "high", "--model", "opus")


def test_another_instruction_is_another_setting(run, monkeypatch):
    run()
    monkeypatch.setattr("scout.brain.read_listing.instructions", lambda name: "Lis mieux.")
    assert re.search(r"avec la consigne \w{8}, sur 3 annonces communes", run())


def test_a_correction_made_since_is_no_change_of_claude(brain, run, folder):
    brain.turns = [ONE_ROOM_MORE]
    assert "Objectif de 95 % : non atteint." in run()
    save(replace(HOUSE, says=HOUSE.says | {"bedrooms": 4}), folder)
    shown = run("--effort", "medium")
    assert "Avant : 100 % de faits justes" in shown
    assert "Faits devenus justes : 0" in shown


def test_only_the_listings_of_both_are_compared(brain, run, folder):
    run()
    (folder / "studio.json").unlink()
    save(MORE[0], folder)
    brain.turns = [but(studio={"condition": None})]
    shown = run("--effort", "medium")
    assert "sur 2 annonces communes :" in shown
    assert "Faits désormais oubliés : 0" in shown


def test_two_trials_without_a_common_listing_are_not_compared(run, folder):
    run()
    for file in folder.glob("*.json"):
        file.unlink()
    save(MORE[0], folder)
    assert "Depuis" not in run("--effort", "medium")


def test_the_same_fact_in_other_words_has_not_changed(brain, run):
    run()
    brain.turns = [but(maison={"garden": (True, "3 chambres, jardin")})]
    shown = run("--effort", "medium")
    assert "Faits devenus justes : 0\n  Faits devenus faux : 0" in shown
    assert "deux fois pareil" not in shown


@pytest.mark.parametrize(
    ("turns", "wrong_before"),
    [([RIGHT, ONE_ROOM_MORE, RIGHT], 0), ([ONE_ROOM_MORE, RIGHT], 1)],  # on a tie, the worst
)
def test_a_fact_is_what_claude_mostly_says(brain, run, turns, wrong_before):
    brain.turns = turns
    run("--times", str(len(turns)))
    brain.turns = [RIGHT]
    assert f"Faits devenus justes : {wrong_before}" in run("--effort", "medium")


def test_a_trial_of_another_version_is_left_aside(run, folder, clock, capsys):
    run()
    clock.computer_sleeps(timedelta(hours=1))
    (folder / "runs" / "2027-01-01.json").write_text('{"model": "haiku"}', encoding="utf-8")
    reading.main(["--effort", "medium"], folder)
    shown = capsys.readouterr()
    assert "avec l'effort low" in shown.out
    assert "laissé de côté : 2027-01-01.json" in shown.err


# --- Against the pages ----------------------------------------------------------------------


def test_the_pages_can_be_the_judge(brain, run):
    seen = {
        "rooms": (4, "4 pièces"),
        "floor": (2, "Au 2e étage"),
        "energy_class": ("D", "Classe énergie D"),
    }
    brain.turns = [but(appartement=seen)]
    shown = run("--fields")
    (question,) = brain.asked
    assert brain.sizes == [1]  # the other pages give nothing that Claude looks for
    assert "déjà connu" not in question["prompt"]
    assert "4 pièces" not in question["prompt"]  # the title, that sites write from their fields
    assert "Claude et la page disent la même chose 1 fois sur 2, soit 50 %." in shown
    assert "Ce n'est qu'un accord : un site se trompe aussi." in shown
    assert "Faits refusés par Scout, faute de preuve dans l'annonce : 1." in shown
    assert "Étage : 1 sur 1\n    appartement : la page dit 3, Claude dit 2. «" in shown
    assert "Ascenseur" not in shown  # the page says nothing of it
    assert "Objectif" not in shown


def test_two_agreements_are_compared(brain, run):
    brain.turns = [but(appartement={"floor": (2, "Au 2e étage")})]
    run("--fields")
    brain.turns = [but(appartement={"floor": (3, "Au 2e étage")})]
    shown = run("--fields", "--effort", "medium")
    assert "Avant : d'accord avec les pages à 0 %" in shown
    assert "Désaccords disparus : 1\n    appartement, Étage : la page dit 3, avant 2," in shown
    assert "Nouveaux désaccords : 0" in shown


# --- The console ----------------------------------------------------------------------------


def test_a_console_that_lacks_some_letters_shows_the_rest(brain, clock, folder, monkeypatch):
    """Sent to a file on Windows, the narrow space of « 95 % » has no letter of its own."""
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", console)
    reading.main([], folder)
    console.flush()
    assert "Objectif de 95?% : atteint." in console.buffer.getvalue().decode("cp1252")
