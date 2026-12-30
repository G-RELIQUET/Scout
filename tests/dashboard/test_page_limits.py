"""How far Scout may go into the plan, chosen on the page « État », in a real browser."""

from datetime import timedelta

import pytest

from scout.core.settings import ClaudeSettings, Settings
from scout.core.state import ControlKind, Gauge, LoopSnapshot, LoopStatus, Window
from tests.dashboard.pages import served, until
from tests.fakes import START

FIVE_HOURS = "Limite de 5 heures : arrêter Scout à"
WEEK = "Limite de la semaine : arrêter Scout à"
GAUGE = Gauge(Window(60, START + timedelta(hours=2)), Window(30, START + timedelta(days=3)), START)

FIELD = """[...document.querySelectorAll('.stops label')].find((one) =>
    one.firstChild.textContent.replace(/\\s/g, ' ') === '%s').querySelector('select')"""
VALUES = "[...document.querySelectorAll('.stops select')].map((one) => Number(one.value))"


def choose(page, label: str, *percents: int) -> None:
    """Several at once: what the arrows of a keyboard do on the way to the last one."""
    page.run(
        f"""{{
          const box = {FIELD % label};
          for (const value of {list(percents)}) {{
            box.value = value;
            box.dispatchEvent(new Event("change"));
          }}
        }}"""
    )


def kept(store, **percents: int) -> None:
    until(lambda: store.limits.chosen() == percents, f"never kept {percents}")


@pytest.fixture
def state(page, store):
    """Opens « État », with a loop that runs on these limits of ``scout.yaml``."""
    now = {"status": LoopStatus.RUNNING, "started_at": START, "heartbeat_at": START}
    claude = ClaudeSettings(five_hour_max_percent=80, weekly_max_percent=72)
    store.loop.save(LoopSnapshot(**now, gauge=GAUGE, settings=Settings(claude=claude)))

    def opened(address: str) -> None:
        page.go(address)
        page.wait_for("Nouveautés")
        page.go(address.split("/#")[0] + "/etat")
        page.wait_for("Quand Scout s'arrête")

    return opened


def test_each_limit_has_its_own_percentage(page, store, state):
    with served(store) as address:
        state(address)
        assert page.run(VALUES) == [80, 72]  # one that is not in the list is shown too
        assert "Scout s'arrête à 80 %" in page.text(".gauges .limit:nth-child(1)")
        assert "Limite de la semaine" in page.text(".gauges .limit:nth-child(2)")
        choose(page, WEEK, 50)
        page.wait_for("C'est enregistré.")
        kept(store, weekly_max_percent=50)
        page.wait_for("Scout s'arrête à 50 %", ".gauges .limit:nth-child(2)")
        assert [one.kind for one in store.controls.waiting()] == [ControlKind.LIMITS_CHANGED]
        choose(page, FIVE_HOURS, 60)
        page.wait_for("Votre consommation est déjà au-dessus : Scout se met en pause.")
        kept(store, five_hour_max_percent=60, weekly_max_percent=50)
        state(address)
        assert page.run(VALUES) == [60, 50]


def test_the_percentages_come_with_the_page(page, store, state):
    """Not after it: the top bar asks for the state of Scout too, and may have it later."""
    source = """{
      const { fetch } = window;
      let first = true;
      window.fetch = (path, about) => {
        if (path !== "/api/status" || !first) return fetch(path, about);
        first = false;
        return new Promise(() => {});
      };
    }"""
    script = page.ask("Page.addScriptToEvaluateOnNewDocument", source=source)["identifier"]
    try:
        with served(store) as address:
            state(address)
            assert page.text(".state") == "…"
            assert page.run(VALUES) == [80, 72]
    finally:
        page.ask("Page.removeScriptToEvaluateOnNewDocument", identifier=script)


def test_only_the_last_choice_counts(page, store, state):
    with served(store) as address:
        state(address)
        choose(page, FIVE_HOURS, 75, 70, 65)
        kept(store, five_hour_max_percent=65)
        page.wait_for("Scout s'arrête à 65 %", ".gauges .limit:nth-child(1)")
        assert page.run(VALUES) == [65, 72]


def test_a_status_from_before_the_choice_does_not_take_it_back(page, store, state):
    with served(store) as address:
        state(address)
        page.run(
            """{
              const { fetch } = window, held = new Promise((go) => { window.release = go; });
              window.fetch = async (path, about) => {
                if (about?.method === "PUT") await held;
                return fetch(path, about);
              };
            }"""
        )
        choose(page, FIVE_HOURS, 90)
        page.run("import('/static/base.js').then((base) => base.refreshStatus())")
        assert page.run(VALUES) == [90, 72]
        page.run("release()")
        kept(store, five_hour_max_percent=90)
        page.wait_for("C'est enregistré.")
        assert page.run(VALUES) == [90, 72]


def test_nor_does_one_that_answers_after_it(page, store, state):
    with served(store) as address:
        state(address)
        page.run(
            """{
              const { fetch } = window, held = new Promise((go) => { window.release = go; });
              let first = true;
              window.fetch = async (path, about) => {
                if (path !== "/api/status") return fetch(path, about);
                if (!first) return new Promise(() => {});
                first = false;
                const answer = await fetch(path, about);
                await held;
                return answer;
              };
              window.old = import('/static/base.js').then((base) => base.refreshStatus());
              null; // not waited for here
            }"""
        )
        choose(page, FIVE_HOURS, 90)
        page.wait_for("C'est enregistré.")
        page.run("release()")
        page.run("window.old")  # it has been shown everywhere
        assert page.run(VALUES) == [90, 72]


def test_a_choice_that_is_not_saved_is_taken_back(page, store, state):
    with served(store) as address:
        state(address)
        page.run("window.fetch = async () => { throw new TypeError(); }")
        choose(page, FIVE_HOURS, 90)
        page.wait_for("Le tableau de bord ne répond plus.", "body")
        page.wait(f"({VALUES})[0] === 80")
    assert store.limits.chosen() == {}


def test_what_another_tab_chooses_is_shown(page, store, state):
    with served(store) as address:
        state(address)
        store.limits.choose(weekly_max_percent=35)
        page.run("import('/static/base.js').then((base) => base.refreshStatus())")
        page.wait(f"({VALUES})[1] === 35")
