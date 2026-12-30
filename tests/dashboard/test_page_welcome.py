"""« Premiers pas », in a real browser: each step is checked by itself once it is done."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from scout.core.autostart import Autostart
from scout.core.mailbox import Mailbox, MailboxStatus
from scout.core.paths import Home
from scout.core.settings import ClaudeSettings, Settings
from scout.core.state import Gauge, LoopSnapshot, LoopStatus, Window
from tests.dashboard.pages import at_work, demonstration, served, until
from tests.fakes import START, a_search

NOW = "document.dispatchEvent(new Event('visibilitychange'))"  # everything is asked for at once
DONE = "[...document.querySelectorAll('.steps > li')].map((one) => 'done' in one.dataset)"
MAIN = "[...document.querySelectorAll('main .button.main')].map((one) => one.text)"
GAUGE = Gauge(five_hour=Window(34), weekly=Window(12), read_at=START)
BOX = Mailbox(address="mes.alertes@exemple.fr", server="i.exemple.fr")


HOLD_THE_MAILBOX = """
    const real = window.fetch;
    window.fetch = async (...asked) => {
      const answer = await real(...asked);
      if (!String(asked[0]).includes("/mailbox") || window.release) return answer;
      await new Promise((go) => { window.release = go; });
      setTimeout(() => { window.released = true; }, 50);
      return answer;
    };
"""
"""The first answer about the mailbox waits for ``window.release()``. The others go on."""


@pytest.fixture
def shown() -> list[str]:
    return []


@pytest.fixture
def first_day(page, store, shown, tmp_path) -> Iterator[Callable[[], None]]:
    """Scout runs, and nobody has told it anything yet. Call it to open the page."""
    for search in store.searches.all():
        store.searches.delete(search.id)
    at_work(store)
    with served(store, autostart=at_start(tmp_path), show=shown.append) as address:

        def show() -> None:
            page.go(address)
            page.wait_for("Nouveautés")
            page.go(address.split("/#")[0] + "/bienvenue")
            page.wait_for("Laissez Scout veiller")

        yield show


def at_start(folder: Path) -> Autostart:
    return Autostart(Home(folder / "scout"), "linux", folder / "user")


def says(store, **more: object) -> None:
    """What the loop says of itself."""
    now = {"status": LoopStatus.RUNNING, "started_at": START, "heartbeat_at": START}
    store.loop.save(LoopSnapshot(**now | more))


def test_each_step_is_checked_by_itself(page, store, first_day):
    first_day()
    page.wait_for("Scout vérifie la connexion.")
    assert page.run(DONE) == [False] * 4
    assert page.run(MAIN) == ["Décrire ma recherche"]
    says(store, gauge=GAUGE)
    page.run(NOW)
    page.wait_for("Claude est connecté.")
    assert page.run(DONE) == [True, False, False, False]
    store.searches.save(a_search(), START)
    page.run(NOW)
    page.wait_for("Votre recherche est enregistrée. La première fois")
    assert page.run(DONE) == [True, True, False, False]
    assert page.run(MAIN) == ["Voir les nouveautés"]  # one thing to do next, never two
    assert "Un type de bien, un endroit" not in page.text("main")
    store.mailbox.connect(BOX, START)  # in another tab
    page.run(NOW)
    page.wait_for("Votre boîte aux alertes est branchée.")
    assert page.run(DONE) == [True, True, True, False]


def test_what_is_wrong_with_claude_is_said(page, store, first_day):
    first_day()
    problem = "Personne n'est connecté à Claude. Pour vous connecter : scout login"
    says(store, brain_problem=problem, gauge=GAUGE)  # the last figures, from before
    page.run(NOW)
    page.wait_for(problem)
    assert page.run(DONE)[0] is False


def test_the_switches_work_from_here_too(page, store, first_day, shown):
    first_day()
    page.click("[aria-describedby=about-notices]")
    page.wait_for("Un essai vient de partir.")
    page.wait(f"{DONE}[3]")
    assert "Chacun de ces réglages" in page.text("main")  # nothing moves under the pointer
    assert shown and store.notices.wanted_since()
    assert "nouvelles versions" not in page.text("main")  # that one can wait
    page.click("[aria-describedby=about-notices]")
    until(lambda: not store.notices.wanted_since(), "never turned off")
    page.wait(f"!{DONE}[3]")


def test_what_was_turned_on_before_is_checked(page, store, first_day, tmp_path):
    at_start(tmp_path).turn_on()
    first_day()
    assert page.run(DONE)[3] is True


def test_a_mailbox_that_refuses_scout_is_not_a_step_done(page, store, first_day):
    says(store, gauge=GAUGE)
    store.mailbox.connect(BOX, START)
    store.mailbox.failed(BOX, MailboxStatus.REFUSED, "Votre messagerie refuse Scout.", START)
    first_day()
    page.wait_for("Votre messagerie refuse Scout. Voir ma boîte")
    assert page.run(DONE)[2] is False


def test_the_extension_is_found_from_here(page, store, first_day):
    """Someone who looked for it did not find it: only « Nouveautés » led there."""
    first_day()
    page.wait_for("Envoyez-la en un clic avec l'extension.")
    ways = "[...document.querySelectorAll('.steps > li:nth-child(3) a')].map((one) => one.text)"
    assert page.run(ways) == ["Brancher mes alertes", "Voir l’extension"]
    store.mailbox.connect(BOX, START)  # the step is done, the extension still of use
    page.run(NOW)
    page.wait_for("Votre boîte aux alertes est branchée.")
    assert page.run(ways) == ["La voir", "Voir l’extension"]
    page.click(".steps a[href='/ajouter']")
    page.wait_for("Télécharger l'extension")


def test_a_stopped_scout_promises_nothing(page, store):
    says(store, gauge=GAUGE)
    store.searches.save(a_search(), START)
    with served(store, runs=False) as address:
        page.go(address)
        page.wait_for("Nouveautés")
        page.go(address.split("/#")[0] + "/bienvenue")
        page.wait_for("Scout est arrêté.")
        page.wait_for("Votre recherche est enregistrée.")
        assert "quelques minutes" not in page.text("main")


def test_a_scout_that_gives_no_more_news_is_not_connected(page, store, first_day):
    says(store, gauge=GAUGE, heartbeat_at=START - timedelta(days=2))
    first_day()
    page.wait_for("Scout ne donne plus de nouvelles. Voir quoi faire")
    assert page.run(DONE)[0] is False


def test_a_search_that_the_user_has_stopped_is_not_asked_again(page, store, first_day):
    says(store, gauge=GAUGE)
    store.searches.save(replace(a_search(), active=False), START)
    first_day()
    page.wait_for("Votre recherche est arrêtée. Reprendre ma recherche")
    assert page.run(DONE)[1] is False
    assert page.run(MAIN) == ["Reprendre ma recherche"]


def test_the_limit_is_the_one_of_the_user(page, store, first_day):
    limits = ClaudeSettings(five_hour_max_percent=50, weekly_max_percent=60)
    says(store, settings=Settings(claude=limits))
    first_day()
    asked = "À 50 % de la limite de 5 heures, ou à 60 % de celle de la semaine, il s'arrête"
    assert asked in page.text("main")


def test_the_last_link_keeps_the_keyboard(page, store, first_day):
    first_day()
    page.tab_to("Voir les nouveautés")
    store.searches.save(a_search(), START)
    page.run(NOW)
    page.wait_for("Votre recherche est enregistrée.")
    assert page.run("document.activeElement.text") == "Voir les nouveautés"


def test_a_late_answer_does_not_undo_a_step(page, store, first_day):
    """Asked first, answered last: it speaks of a time when there was no mailbox."""
    says(store, gauge=GAUGE)
    first_day()
    page.run(HOLD_THE_MAILBOX)
    page.run(NOW)
    page.wait("window.release")
    store.mailbox.connect(BOX, START)
    page.run(NOW)
    page.wait_for("Votre boîte aux alertes est branchée.")
    page.run("window.release()")
    page.wait("window.released")
    assert page.run(DONE)[2] is True


def test_a_problem_leaves_the_keyboard_where_it_is(page, store, first_day):
    first_day()
    page.tab_to("Démarrer Scout avec l'ordinateur")
    says(store, gauge=GAUGE)
    page.run(NOW)
    page.wait_for("Claude est connecté.")
    assert page.run("document.activeElement.getAttribute('aria-describedby')") == "about-autostart"


def test_the_demonstration_touches_nothing_of_the_computer(page):
    with demonstration(blank=True) as (address, _):
        page.go(address)
        page.wait_for("Commencer")
        page.go(address.split("/#")[0] + "/bienvenue")
        page.wait_for("Claude est connecté.")
        assert "Laissez Scout veiller" not in page.text("main")
