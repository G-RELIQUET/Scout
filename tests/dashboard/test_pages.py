"""The pages in a real browser: what no reading of their files can tell.

Around them, ``scout demo`` as a visitor gets it: the server, the loop and the database of
every day, on invented listings.
"""

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import httpx2
import pytest
import uvicorn

from scout.core.criteria import Level
from scout.core.decision import Choice, Decision, Refusal
from scout.core.geo import load_towns
from scout.core.listing import Fact, Origin
from scout.core.settings import Settings
from scout.core.state import (
    ControlKind,
    LoopSnapshot,
    LoopStatus,
    PauseReason,
    RunOutcome,
    RunReport,
    SourceInfo,
    SourceStatus,
)
from scout.core.verdict import Finding, Judgment, Outcome, Verdict
from scout.dashboard.api.tools import Tools
from scout.dashboard.app import PAGES, create_app
from scout.dashboard.auth import Keys
from scout.store import Store
from scout.store.database import Database
from tests.browser import Browser, find
from tests.fakes import START, FakeClock, a_listing, a_search

DEMO = (
    "from scout import demo;"
    "demo.run(lambda said: print(said, flush=True), blank={}, open_browser=lambda address: True)"
)


# A pass has ended with something to show.
HAS_FOUND = """
    fetch("/api/status", {
        headers: { Authorization: `Bearer ${localStorage.getItem("scout-key")}` },
    }).then((answer) => answer.json())
      .then(({ runs, working_on }) => runs.some((run) => run.found) && !working_on.length)
"""


@pytest.fixture(scope="module")
def browser(tmp_path_factory) -> Iterator[Browser]:
    program = find()
    if program is None:
        pytest.skip("needs Chrome, Chromium or Edge, on macOS or Linux")
    try:
        browser = Browser(program, tmp_path_factory.mktemp("browser"))
    except TimeoutError:
        pytest.skip("the browser does not start on this computer")
    yield browser
    browser.close()


@pytest.fixture
def page(browser) -> Browser:
    browser.leave()
    browser.said.clear()
    browser.asked.clear()
    browser.size(1280)
    return browser


@contextmanager
def demonstration(blank: bool = False) -> Iterator[tuple[str, subprocess.Popen]]:
    """Its address, with a ticket, and its program."""
    program = subprocess.Popen(
        [sys.executable, "-c", DEMO.format(blank)],
        cwd=Path(__file__).parents[2],
        env={**os.environ, "PYTHONUTF8": "1"},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
    )
    with program:
        try:
            seen = ""
            while not (found := re.search(r"http://127\.0\.0\.1:\d+/#\S+", seen)):
                line = program.stdout.readline()
                assert line, f"the demonstration has not started: {seen}"
                seen += line
            yield found[0], program
        finally:
            program.terminate()


@pytest.fixture(scope="module")
def filled(browser) -> Iterator[str]:
    """Where a demonstration with listings answers. The browser holds its key."""
    with demonstration() as (address, _):
        browser.go(address)
        browser.wait("document.querySelector('.rows > li')")
        yield address.partition("/#")[0]


def open_one(page: Browser, base: str, address: str) -> None:
    """A page of the demonstration. « /bien » alone is that of its first property."""
    if address == "/bien":
        page.go(base)
        address = page.run("document.querySelector('main a[href^=\"/bien\"]').getAttribute('href')")
    page.go(base + address)


@pytest.mark.parametrize("width", [1280, 320])
@pytest.mark.parametrize("address", [*PAGES, "/?tab=stock", "/?tab=discarded"])
def test_every_page_is_drawn(page, filled, address, width):
    page.size(width)
    open_one(page, filled, address)
    assert page.text("h1")
    assert len(page.text()) > 200
    assert page.text("main .notice.alert") == ""
    for part in ("document.documentElement", "document.querySelector('.top nav')"):
        assert page.run(f"{part}.scrollWidth <= {part}.clientWidth"), f"{part} sticks out"
    fonts = "document.fonts.ready.then((fonts) => [...fonts].map((one) => one.status))"
    assert page.run(fonts) == ["loaded"]
    assert page.said == []


@pytest.mark.parametrize("width", [320, 600, 1280])
def test_no_page_is_too_wide_with_other_letters(page, filled, width):
    """Some browsers refuse the letters of a site. These two are much wider than ours."""
    others = """document.documentElement.style.fontFamily = 'Verdana, "DejaVu Sans"'"""
    beyond = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    page.size(width)
    found = {}
    for address in (*PAGES, "/?tab=stock", "/?tab=discarded"):
        open_one(page, filled, address)
        page.run(others)
        found[address] = page.run(beyond)
    assert not any(found.values()), found


# Its own ring, or that of the label which stands for it.
RING = """(() => {
    const on = document.activeElement;
    const drawn = (one) => {
        const { outlineStyle, outlineWidth } = getComputedStyle(one);
        return outlineStyle !== "none" && parseFloat(outlineWidth) >= 2;
    };
    const ringed = [on, on.closest("label")].filter(Boolean).some(drawn);
    return on === document.body || ringed ? "" : on.outerHTML.slice(0, 200);
})()"""


# What floats over the element that the keyboard is on.
REACHED = """(() => {
    const on = document.activeElement;
    const { left, top, width, height } = on.getBoundingClientRect();
    const seen = document.elementFromPoint(left + width / 2, top + height / 2);
    return on.contains(seen) ? "" : `${on.outerHTML.slice(0, 160)} is under ${seen?.className}`;
})()"""


@pytest.mark.parametrize("address", PAGES)
def test_who_uses_the_keyboard_sees_where_it_is(page, filled, address):
    open_one(page, filled, address)
    for _ in range(40):
        page.press("Tab")
        assert page.run(RING) == ""


def test_a_first_day_in_a_narrow_window_and_without_a_mouse(page):
    """Sets a search, sorts ten listings, and finds again those that were kept."""
    with demonstration(blank=True) as (address, _):
        page.size(375, 740)
        page.go(address)
        page.tab_to("Décrire ma recherche")
        page.press("Enter")
        page.wait_for("Quel bien ?")
        page.tab_to("Maison")
        page.press(" ")
        page.tab_to("Ville ou adresse")
        page.write("Nantes", at_once=True)
        page.wait_for("Nantes", "#radius [aria-selected=true]")
        page.press("Enter")
        page.tab_to("Maximum")
        page.write("390000")
        page.press("Enter")
        page.wait_for("C'est noté")
        page.wait(HAS_FOUND, 90)

        page.tab_to("Nouveautés")
        page.press("Enter")
        page.wait_for("Déjà en ligne")
        page.tab_to("Déjà en ligne")
        page.press("Enter")
        page.wait("document.querySelectorAll('.rows > li').length >= 10")
        page.tab_to("Garder :")
        for turn in range(10):
            page.press(*("g" if turn % 2 else "e2"), "j")
        # Gone at once: the last choices leave with the page.
        while page.run("document.querySelectorAll('.estate').length") != 5:
            page.go(address.partition("#")[0] + "suivi")
            page.wait("document.querySelectorAll('.estate').length")
        assert page.said == []


def test_who_types_fast_does_not_get_another_town(page, filled):
    """The proposals for « Nant », a town too, are still there when Enter comes."""
    page.go(filled + "/recherche")
    page.run("""{
        const answer = window.fetch;
        window.fetch = async (address, ...rest) => {
            if (address.endsWith("Nantes")) await new Promise((soon) => setTimeout(soon, 500));
            return answer(address, ...rest);
        };
    }""")
    page.tab_to("Ajouter une ville")
    page.write("Nant")
    page.wait_for("Nant (12230)", "#cities [aria-selected=true]")
    page.write("es", at_once=True)  # else the list for « Nante », where Nantes comes first too
    page.press("Enter")
    page.wait_for("Nantes (44", "#cities [aria-selected=true]")
    assert page.text("#cities .chips") == ""
    page.press("Enter")
    assert page.text("#cities .chips").startswith("Nantes")
    page.go(filled)
    assert page.asked == ["beforeunload"], "nothing is lost before the user has said yes"


def test_a_late_answer_does_not_stop_the_next_question(page, filled):
    """That for « Nant » comes when « Nantes » is typed, and not asked for yet."""
    page.go(filled + "/recherche")
    page.run("""{
        const answer = window.fetch;
        window.fetch = async (address, ...rest) => {
            const told = await answer(address, ...rest);
            if (address.endsWith("Nant")) await new Promise((go) => (window.release = go));
            return told;
        };
    }""")
    page.tab_to("Ajouter une ville")
    page.write("Nant", at_once=True)  # else the list for « Nan », where Nantes is first too
    page.wait("window.release")
    page.run("""{
        document.activeElement.value = "Nantes";
        document.activeElement.dispatchEvent(new Event("input", { bubbles: true }));
        release();
    }""")
    page.wait_for("Nantes (44", "#cities [aria-selected=true]")
    page.press("Enter")
    page.wait_for("Nantes", "#cities .chips")


def test_a_server_that_goes_silent_is_said(page):
    with demonstration() as (address, program):
        page.go(address)
        page.wait("document.querySelector('.rows > li')")
        program.kill()
        page.tab_to("Garder")
        page.press("Enter")
        page.wait_for("Le tableau de bord ne répond plus.", "body")


# --- On a database of its own -----------------------------------------------------


@contextmanager
def served(store: Store) -> Iterator[str]:
    """The dashboard on this database, and its address with a ticket."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
        keys = Keys("k" * 43, FakeClock())
        nowhere = httpx2.Client(transport=httpx2.MockTransport(lambda _: httpx2.Response(500)))
        tools = Tools(
            store=store,
            clock=FakeClock(),
            towns=load_towns(),
            settings=Settings(),
            loop_is_running=lambda: True,
            web=nowhere,
        )
        app = create_app(tools, keys, port)
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", ws="none", log_config=None))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
        thread.start()
        try:
            yield f"http://127.0.0.1:{port}/#ticket={keys.ticket()}"
        finally:
            server.should_exit = True
            thread.join(20)


@pytest.fixture
def store(tmp_path) -> Store:
    """A search, and a loop at work."""
    store = Store.open(tmp_path / "scout.db")
    store.searches.save(a_search(), START)
    store.loop.save(LoopSnapshot(status=LoopStatus.RUNNING, started_at=START, heartbeat_at=START))
    return store


def add_home(
    store: Store, name: str, *reasons: Judgment, hours: int = 0, stock=False, outcome=Outcome.KEPT
) -> int:
    """A house that the search keeps, first seen so many hours after the start."""
    draft = a_listing(options={"external_id": name, "title": f"Maison {name}"})
    seen = START + timedelta(hours=hours)
    home = store.listings.save(draft, seen, starting_stock=stock, whole_page=True)
    [search] = store.searches.all()
    verdict = Verdict(outcome, reasons)
    store.matches.save(search.id, {home.listing.property_id: verdict}, seen)
    return home.listing.property_id


SAVES = "document.querySelector('.save').checkVisibility()"  # the pill that offers to save

ASIDE = """
(() => {
    const news = document.querySelector(".news");
    const left = () => news.getBoundingClientRect().left;
    news.style.animation = "none";
    const place = left();
    news.style.animation = "";
    const [coming] = news.getAnimations();
    coming.pause();
    coming.currentTime = 0;
    return Math.round(left() - place);
})()
"""
"""How far from its place a notice comes in."""


def test_before_any_search_each_page_says_what_comes_first(page, store):
    [search] = store.searches.all()
    store.searches.delete(search.id)
    store.sources.register(
        SourceInfo(key=key, label=key.title(), home=f"https://{key}.example", kinds=frozenset())
        for key in ("atlas", "comète")
    )
    said = {
        "": ("Dites à Scout ce que vous cherchez", ["Décrire ma recherche"]),
        "suivi": ("Vous ne suivez encore aucun bien", ["Décrire ma recherche"]),
        "etat": ("Scout est en marche, mais ne cherche rien.", ["Régler ma recherche"]),
        "sources": (
            "2 sites prêts. Scout les consultera dès que votre recherche sera réglée.",
            [],
        ),
    }
    with served(store) as address:
        page.go(address)
        for place, (words, ways) in said.items():
            page.go(address.partition("#")[0] + place)
            page.wait_for(words)
            shown = "[...document.querySelectorAll('main .button.main')].map((one) => one.text)"
            assert page.run(shown) == ways, place
            assert not page.run("document.querySelector('.tabs')?.checkVisibility()"), place
        store.searches.save(a_search(), START)
        page.run(NOW)
        page.wait_for("Scout consulte 2 sites, sans problème en ce moment.")


@pytest.mark.parametrize("width", [320, 1280])
def test_the_way_to_save_only_shows_when_it_is_of_use(page, store, width):
    """It floats over the form, in the way of who only came to look."""
    page.size(width)
    whole = """(({ left, right, top, bottom }) =>
        left >= 0 && top >= 0 && right <= innerWidth && bottom <= innerHeight
    )(document.querySelector(".save").getBoundingClientRect())"""

    def rewrite(price: str) -> None:
        page.run("document.activeElement.select()")
        page.write(price)

    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "recherche")
        assert not page.run(SAVES)
        page.tab_to("Maximum")
        rewrite("365000")
        page.wait_for("1 changement à enregistrer : Prix.", ".save")
        assert page.run(whole)
        rewrite("350000")
        page.wait(f"!{SAVES}")

        # It comes where the box that calls it was: the box has to give way.
        page.run("document.querySelector('#active').focus()")
        page.run("document.activeElement.scrollIntoView({ block: 'end' })")
        page.press(" ")
        page.wait_for("1 changement à enregistrer : Recherche arrêtée.", ".save")
        page.wait(f"{REACHED} === ''")
        page.press(" ")
        page.wait(f"!{SAVES}")

        page.run("document.querySelectorAll('#price .unit input')[1].focus()")
        rewrite("365000")
        page.press("Enter")
        page.wait_for("C'est enregistré.", ".save")
        [change] = store.controls.waiting()
        store.controls.answer(change.id, "C'est noté.", START)
        page.wait_for("Voir les nouveautés", ".save")
        assert page.text(".save").startswith("C'est enregistré. C'est noté.")
        assert "Enregistrer" not in page.text(".save")
        assert page.run(whole)
        page.press("Tab")
        assert page.run("document.activeElement.text") == "Voir les nouveautés"
        assert page.run(REACHED) == ""


def test_a_new_search_says_what_it_still_lacks(page, store):
    """And the server says the same, beside each field: only it knows what a search must have."""
    page.size(375, 740)
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "recherche?id=new")
        assert not page.run(SAVES)
        page.tab_to("Maison")
        page.press(" ")
        page.wait_for("Il manque un endroit et un prix maximum.", ".save")
        page.press("Enter")
        page.wait_for("2 choses à corriger")
        assert page.text("#cities .error") == "Indiquez une ville ou un rayon, en « obligatoire »."
        assert page.text("#price .error") == "Indiquez un prix maximum."

        page.press("Tab", "Enter")
        assert page.run("document.activeElement.closest('fieldset').id") == "cities"
        page.write("Nantes", at_once=True)
        page.wait("document.querySelector('#cities [aria-expanded=true]')")
        page.press("Enter")
        page.wait_for("Il manque un prix maximum.", ".save")
        assert page.text("#cities .error") == "", "it is mended, and still blamed"
        page.tab_to("Maximum")
        page.write("365000")
        page.wait_for("Votre recherche est prête.", ".save")
        page.press("Enter")
        page.wait_for("C'est enregistré.", ".save")
        _, new = store.searches.all()
        assert (new.name, new.get("price").setting.maximum) == ("Maison à Nantes", 365_000)


def test_what_is_typed_during_a_save_is_not_said_to_be_saved(page, store):
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "recherche")
        page.run("""{
            const answer = window.fetch;
            window.fetch = async (address, about) => {
                const told = await answer(address, about);
                if (about.method === "PUT") await new Promise((go) => (window.release = go));
                return told;
            };
        }""")
        page.tab_to("Maximum")
        page.write("365000")
        page.press("Enter")
        page.wait("window.release")
        page.run("document.querySelector('#name').focus()")
        page.write(" bis")
        page.run("release()")
        page.wait("!document.querySelector('.save [aria-busy=true]')")
        assert page.text(".save") == "1 changement à enregistrer : Nom. Enregistrer"
        assert page.run("document.activeElement.id") == "name"


def test_a_search_is_changed_where_it_is(page, store):
    [before] = store.searches.all()
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "recherche")
        page.tab_to("Distance")
        page.write("20")
        page.tab_to("Maximum")
        page.write("365000")
        page.press("Enter")
        page.wait_for("1 chose à corriger")
        assert (
            "choisissez la ville ou l'adresse au centre, ou effacez cette distance." in page.text()
        )
        [after] = store.searches.all()
        assert after == before, "nothing is saved by halves"

        page.press("Tab", "Enter")
        assert page.run("document.activeElement.placeholder") == "Ville ou adresse"
        page.run("document.querySelector('#radius input').focus()")
        page.run("document.activeElement.select()")
        page.press("Backspace", "Enter")
        page.wait_for("C'est enregistré.")
        [after] = store.searches.all()
        assert (after.id, after.get("price").setting.maximum) == (before.id, 365_000)
        assert page.said == []


def test_a_radius_taken_back_leaves_nothing_to_correct(page, store):
    """Scout writes 15 km beside the town. It goes with it, unless the user has changed it."""
    distance = "document.querySelector('#radius input').value"
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "recherche")
        for changed, left in ((None, ""), ("20", "20")):
            page.run("document.querySelector('#radius .finder input').focus()")
            page.write("44000", at_once=True)
            page.wait("document.querySelector('#radius [aria-expanded=true]')")
            page.press("Enter")
            page.wait(f"{distance} === '15'")
            if changed:
                page.run("document.querySelector('#radius input').select()")
                page.write(changed)
            page.click("#radius .chips button")
            assert page.run(distance) == left
            assert page.run(SAVES) is bool(left)
        page.click(".save button")
        page.wait_for("1 chose à corriger")


def test_a_first_search_names_the_sites_that_it_goes_through(page, store):
    store.sources.register(
        [SourceInfo(key="atlas", label="Atlas", home="https://atlas.example", kinds=frozenset())]
    )
    news = store.loop.read()
    store.loop.save(replace(news, next_pass_at=START))
    with served(store) as address:
        page.go(address)
        page.wait_for("Première recherche en cours")
        assert "Scout parcourt Atlas : comptez quelques minutes." in page.text(".foot")
        # The same place as another search: Scout has judged what it knows, and stays at home.
        store.loop.save(replace(news, next_pass_at=START + timedelta(minutes=40)))
        page.go(address)
        page.wait_for("Scout retournera voir les sites")
        assert "en cours" not in page.text(".foot")


def test_what_came_since_the_last_look_says_so(page, store):
    add_home(store, "ancienne")
    add_home(store, "récente", hours=2)
    with served(store) as address:
        page.go(address)
        assert page.text(".tag") == ""
        noon = (START + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
        page.go(address.partition("#")[0] + f"?since={noon}")
        told = "[...document.querySelectorAll('.estate')].map((one) => one.innerText)"
        fresh, known = page.run(told)
        assert "Maison récente" in fresh and "Vient d’arriver" in fresh
        assert "Maison ancienne" in known and "Vient d’arriver" not in known


# How many properties stand side by side, and which one the keyboard is on.
STANDS = """(() => {
    const lines = [...document.querySelectorAll(".rows > li")];
    const abreast = lines.filter((one) => one.offsetTop === lines[0].offsetTop).length;
    return [abreast, lines.indexOf(document.activeElement.closest(".rows > li"))];
})()"""


@pytest.mark.parametrize(
    ("width", "abreast", "way"),
    [
        # Eight properties: the third row has nothing below the last one of the second.
        (1280, 3, "Right 1, Down 4, Left 3, Up 0, Up 0, Right 1, Right 2, Down 5, Down 7, Down 7"),
        (800, 2, "Down 2, Right 3, Up 1, Left 0, Left 0"),
        (375, 1, "Down 1, Right 2, Left 1, Up 0"),
    ],
)
def test_the_arrows_go_where_they_point(page, store, width, abreast, way):
    for number in range(8):
        add_home(store, f"n° {number}")
    page.size(width)
    with served(store) as address:
        page.go(address)
        page.tab_to("Garder :")
        assert page.run(STANDS) == [abreast, 0]
        for step in way.split(", "):
            arrow, place = step.split()
            page.press(f"Arrow{arrow}")
            assert page.run(STANDS) == [abreast, int(place)], (step, way)


@pytest.mark.parametrize("width", [320, 600, 1280])
def test_nothing_moves_when_a_property_is_sorted(page, store, width):
    """The pointer is on the next one, and what takes the place of the first has more to say."""
    for number in range(5):
        add_home(store, f"n° {number}")
    page.size(width)
    lines = "[...document.querySelectorAll('.rows > li')]"
    places = f"{lines}.map((one) => [one.offsetTop, one.offsetHeight])"
    with served(store) as address:
        page.go(address)
        before = page.run(places)
        page.click(".rows > li:nth-child(2) [aria-label^=Écarter]")
        page.wait_for("Pourquoi ?", ".sorted")
        assert page.run(places) == before
        note = "L'écrire dans une note"
        for reason, needs_words in (("price", False), ("other", True), ("looks", False)):
            page.click(f".rows > li:nth-child(2) [data-reason={reason}]")
            page.wait(f"document.querySelector('[data-reason={reason}][aria-pressed=true]')")
            assert (note in page.text(".sorted")) is needs_words
            assert page.run(places) == before
        page.press("j", "e", "7")  # the digits show from now on
        page.wait(f"{lines}.filter((one) => one.querySelector('[data-gone=true]')).length === 2")
        assert page.run(places) == before


def test_a_sorted_property_keeps_its_photo(page, store):
    """The page stays one of photos, and undoing gives the card back as it was."""
    add_home(store, "seule")
    card = "document.querySelector('.estate').innerText"
    same = "document.querySelector('.rows .photo') === photo"
    with served(store) as address:
        page.go(address)
        page.run("window.photo = document.querySelector('.rows .photo')")
        before = page.run(card)
        page.tab_to("Garder :")
        for key, words in (("g", "Gardé"), ("e", "Écarté")):
            page.press(key)
            page.wait_for(words, ".sorted .stamp")
            assert page.run(same), words
            page.press("z")
            page.wait("!document.querySelector('.sorted')")
            assert page.run(same) and page.run(card) == before, words


def test_two_pills_at_the_bottom_do_not_hide_what_the_keyboard_reaches(page, store):
    for number in range(8):
        add_home(store, f"n° {number}")
    page.size(375, 800)
    with served(store) as address:
        page.go(address)
        page.wait("document.querySelector('.state').dataset.state")
        change = store.controls.ask(ControlKind.SEARCH_CHANGED, START)
        page.run(NOW)
        store.controls.answer(change, "C'est noté.", START)
        page.run(NOW)
        page.wait_for("Vos critères ont changé", ".told")
        page.tab_to("Garder :")
        page.press("e")
        page.wait("document.querySelector('.late:not([hidden])')")
        for _ in range(9):
            page.press("Tab")
            assert page.run(REACHED) == ""


def test_on_a_phone_the_reasons_come_to_the_thumb(page, store):
    """Discarded by a key, a property is above the window: its reasons are asked for below."""
    homes = [add_home(store, f"n° {number}") for number in range(3)]
    page.size(375, 600)
    with served(store) as address:
        page.go(address)
        page.tab_to("Garder :")
        page.press("g", "e")
        page.wait("document.querySelector('.late:not([hidden])')")
        page.press("2")
        page.wait("document.querySelector('.late').hidden")
        chosen = "[...document.querySelectorAll('[aria-pressed=true]')].map((one) => one.lastChild)"
        assert page.run(f"{chosen}.map((one) => one.textContent)") == ["mal situé"]
        page.go(address.partition("#")[0] + "suivi?choice=discarded")
        page.wait_for("Raison : mal situé")
    decisions = [store.decisions.get(home) for home in reversed(homes)]  # the last one first
    assert [one and (one.choice, one.reason) for one in decisions] == [
        (Choice.TO_CONTACT, None),
        (Choice.DISCARDED, Refusal.PLACE),
        None,
    ]


def test_a_double_click_on_these_reasons_touches_nothing_else(page, store):
    """They leave at the first click. The second one lands on what they were hiding."""
    homes = [add_home(store, f"n° {number}") for number in range(3)]
    page.size(375, 600)
    with served(store) as address:
        page.go(address)
        page.tab_to("Garder :")
        page.press("e")
        page.wait("document.querySelector('.late:not([hidden])')")
        spot = page.run(
            """(() => {
                const reason = document.querySelector(".late button");
                const keep = document.querySelector(".rows > li:nth-child(2) .keep");
                const top = (one) => one.getBoundingClientRect().top;
                scrollBy(0, top(keep) - top(reason));
                return [reason.getBoundingClientRect().left + 20, top(reason) + 10];
            })()"""
        )
        page.click_at(*spot, times=2)
        page.wait("document.querySelector('.late').hidden")
        page.go(address.partition("#")[0] + "suivi")
        page.wait_for("Vous ne suivez encore aucun bien")
    assert store.decisions.get(homes[2]).reason is Refusal.PRICE
    assert [store.decisions.get(home) for home in homes[:2]] == [None, None]


def test_the_reasons_asked_for_below_do_not_disturb_the_keyboard(page, store):
    """They hide nothing of the property that it is on, and give it back once answered."""
    for number in range(6):
        add_home(store, f"n° {number}")
    page.size(1100, 800)
    with served(store) as address:
        page.go(address)
        page.tab_to("Garder :")
        page.press("g", "g", "e")
        page.wait("document.querySelector('.late:not([hidden])')")
        assert "n° 2" in page.run("document.activeElement.innerText")
        edges = "[document.activeElement, document.querySelector('.late')]"
        bottom, top = page.run(
            f"(([row, late]) => [row.bottom, late.top])"
            f"({edges}.map((one) => one.getBoundingClientRect()))"
        )
        assert bottom <= top + 1
        page.click(".late [data-reason=price]")
        page.wait("document.querySelector('.late').hidden")
        assert "n° 2" in page.run("document.activeElement.innerText")


def test_a_home_put_back_tells_where_it_went(page, store):
    home = add_home(store, "gardée", stock=True)
    visited = Decision(choice=Choice.VISITED, decided_at=START, note="Belle lumière.")
    store.decisions.save(home, visited)
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "suivi")
        page.tab_to("Remettre à trier")
        page.press("Enter")
        page.wait_for("De retour dans Déjà en ligne")
        assert store.decisions.get(home) is None
        page.press("Enter")  # once too often: the focus is not on « Garder »
        page.tab_to("Garder")  # a mistake is mended on the spot
        page.press("Enter")
        page.wait_for("Remettre à trier")
        again = store.decisions.get(home)
        assert (again.choice, again.note) == (Choice.VISITED, "Belle lumière.")


def test_a_note_can_be_written_before_the_choice(page, store):
    home = add_home(store, "à voir")
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + f"bien?id={home}#note")
        assert page.run("document.activeElement.id") == "note"
        page.write("Appeler lundi.")
        page.wait_for("Elle sera enregistrée quand vous aurez gardé ou écarté ce bien.")
        page.go(address.partition("#")[0])
        page.tab_to("Garder :")
        page.press("g")
        page.go(address.partition("#")[0] + "suivi")
        page.wait_for("Appeler lundi.")
    assert store.decisions.get(home).note == "Appeler lundi."


def test_the_sentence_to_check_is_shown_with_its_question(page, store):
    words = "Jardin possible, nous consulter"
    doubt = Judgment("garden", Level.REQUIRED, Finding.UNKNOWN, "Jardin à vérifier", quote=words)
    add_home(store, "à vérifier", doubt)
    with served(store) as address:
        page.go(address)
        assert "Jardin à vérifier" in page.text(".reasons")
        assert page.text(".reasons mark") == words


@pytest.mark.parametrize(
    ("lost", "title", "ways", "state"),
    [
        (0, "Aucune annonce à trier dans cette zone", ["Élargir ma recherche"], "En marche"),
        (
            1,
            "Aucune annonce à trier pour le moment",
            ["Voir les sources", "Élargir ma recherche"],
            "En marche, sauf 1 site",
        ),
        (2, "Aucun site n'a pu être lu", ["Voir les sources"], "Aucun site lu"),
    ],
)
def test_an_empty_list_does_not_blame_the_search_for_a_site_in_trouble(
    page, store, lost, title, ways, state
):
    infos = [
        SourceInfo(key=key, label=key.title(), home=f"https://{key}.example", kinds=frozenset())
        for key in ("atlas", "comète")
    ]
    store.sources.register(infos)
    for info in infos:
        store.sources.worked(info.key, START)
    for info in infos[:lost]:
        store.sources.failed(info.key, START, SourceStatus.CHANGED, "Ce site a changé.")
    store.runs.finish(store.runs.start("sites", START), RunOutcome.DONE, RunReport(), START)
    with served(store) as address:
        page.go(address)
        page.wait("document.querySelector('.foot .empty')")
        assert page.text(".foot h2") == title
        assert page.run("[...document.querySelectorAll('.foot a')].map((a) => a.text)") == ways
        assert ("Atlas" in page.text(".foot")) is (lost == 1)
        assert page.text(".top .state") == state
        assert page.said == []


# --- What moves meanwhile ---------------------------------------------------------

ROWS = "[...document.querySelectorAll('.rows > li')].map((one) => Number(one.dataset.id))"
NOW = "document.dispatchEvent(new Event('visibilitychange'))"  # the state is asked for at once


def until(true: Callable[[], bool], why: str) -> None:
    """What the page sends takes a moment to reach the server."""
    end = time.monotonic() + 30
    while not true():
        assert time.monotonic() < end, why
        time.sleep(0.02)


def test_what_is_undone_in_another_tab_stays_undone(page, store):
    """A page left open must not send again the choice and the note that it had."""
    home = add_home(store, "à deux")
    with served(store) as address:
        base = address.partition("#")[0]
        page.go(address)
        page.go(base + f"bien?id={home}#note")
        page.write("Rappeler lundi.")
        page.click(".choice .keep")
        until(lambda: store.decisions.get(home) is not None, "it was never kept")
        with page.another_tab():
            page.go(base + "suivi")
            page.wait_for("Rappeler lundi.")
            page.click(".rows button")
            page.wait_for("De retour dans Nouvelles")
            assert store.decisions.get(home) is None
        page.wait_for("Garder", ".choice")
        with page.another_tab():
            page.go(base)
            page.wait_for("Maison à deux")
        assert page.run("document.querySelector('#note').value") == "Rappeler lundi."
        assert store.decisions.get(home) is None


def test_what_is_done_elsewhere_leaves_the_followed_list_as_it_is(page, store):
    """What was just put back stays there, with the way to keep it again."""
    *homes, new = [add_home(store, f"n° {number}") for number in (1, 2, 3)]
    for home in homes:
        store.decisions.save(home, Decision(choice=Choice.TO_CONTACT, decided_at=START))
    with served(store) as address:
        base = address.partition("#")[0]
        page.go(address)
        page.go(base + "suivi")
        page.click(".rows > li:nth-child(1) button")
        page.wait_for("De retour dans Nouvelles")
        [other] = [home for home in homes if store.decisions.get(home)]
        with page.another_tab():
            page.go(base + f"bien?id={other}#note")
            page.write("Appeler.")
            page.wait_for("Enregistrée à", "#note-state")  # the other tabs have been told
            assert store.decisions.get(other).note == "Appeler."
            page.go(base + f"bien?id={new}")
            page.click(".choice button:not(.keep)")
            until(lambda: store.decisions.get(new), "never sorted")
        page.wait_for("Voir le bien que vous avez écarté")
        assert "Appeler." in page.text()
        assert "De retour dans Nouvelles" in page.text()
        assert page.run("document.querySelectorAll('.rows > li').length") == 2


def test_the_last_words_of_a_note_win_in_every_tab(page, store):
    home = add_home(store, "à deux")
    store.decisions.save(home, Decision(choice=Choice.TO_CONTACT, decided_at=START, note="Un."))
    with served(store) as address:
        base = address.partition("#")[0]
        page.go(address)
        page.go(base + f"bien?id={home}")
        with page.another_tab():
            page.go(base + f"bien?id={home}#note")
            page.write("Deux.")
            until(lambda: store.decisions.get(home).note == "Un.Deux.", "never sent")
        page.wait("document.querySelector('#note').value === 'Un.Deux.'")
        page.wait(f"localStorage.getItem('scout-note-{home}') === null")
        page.run("document.querySelector('#note').focus()")
        page.write("Trois.")
        until(lambda: store.decisions.get(home).note == "Un.Deux.Trois.", "never sent")


def test_lists_in_two_tabs_say_the_same(page, store):
    add_home(store, "n° 1")
    add_home(store, "n° 2")
    with served(store) as address:
        base = address.partition("#")[0]
        page.go(address)
        with page.another_tab():
            page.go(base)
            page.tab_to("Garder : Maison n° 2")
            page.press("g")
            page.wait_for("Nouvelles 1", ".tabs")  # the server has it
        page.wait_for("Gardé", ".sorted")
        page.wait_for("Nouvelles 1", ".tabs")
        page.go(base + "suivi")
        with page.another_tab():
            page.go(base)
            page.tab_to("Garder : Maison n° 1")
            page.press("g")
            page.wait_for("Nouvelles 0", ".tabs")
        page.wait_for("Maison n° 1")  # by itself


def test_the_rest_of_a_list_skips_nobody(page, store):
    """Sorted elsewhere or no longer online, the first ones move all those that follow."""
    homes = [add_home(store, f"n° {number}") for number in range(40)]
    with served(store) as address:
        page.go(address)
        shown = page.run(ROWS)
        assert len(shown) == 30
        for home in shown[:5]:
            discarded = Decision(choice=Choice.DISCARDED, decided_at=START)
            store.decisions.save(home, discarded)
        page.click(".foot button")
        page.wait(f"{ROWS}.length > 30")
        assert sorted(page.run(ROWS)) == sorted(homes)
        page.go(address.partition("#")[0] + "suivi?choice=discarded")
        assert len(page.run(ROWS)) == 5


def test_a_double_click_decides_once(page, store):
    """The second click lands on the button that takes the place of the first. So does a key that
    is held down."""
    home = add_home(store, "seule")
    save, saved = store.decisions.save, []
    store.decisions.save = lambda *given: saved.append(given) or save(*given)

    def settled(choice: Choice | None) -> None:
        def is_so() -> bool:
            decision = store.decisions.get(home)
            return (decision and decision.choice) == choice

        until(is_so, f"never {choice}")
        time.sleep(0.2)
        assert is_so(), "the second click undid the first"

    def explained() -> None:
        until(lambda: store.decisions.get(home).reason, "no reason was saved")
        time.sleep(0.2)
        assert store.decisions.get(home).reason == Refusal.PRICE, "it was taken back"

    with served(store) as address:
        page.go(address)
        page.click(".rows .keep + button", times=2)
        settled(Choice.DISCARDED)
        assert page.run("location.pathname") == "/", "the second click followed a link"
        page.click(".sorted [data-reason=price]", times=2)
        explained()
        page.click(".sorted .actions button", times=2)
        settled(None)
        page.click(".rows .keep", times=2)
        settled(Choice.TO_CONTACT)
        page.click(".sorted .actions button", times=2)
        settled(None)
        page.go(address.partition("#")[0] + f"bien?id={home}")
        page.click(".choice .keep", times=2)
        settled(Choice.TO_CONTACT)
        page.click(".choice .small", times=2)
        settled(None)
        page.tab_to("Garder")
        page.press("Enter", repeated=5)
        settled(Choice.TO_CONTACT)
        page.tab_to("Remettre à trier")
        page.press("Enter", repeated=5)
        settled(None)
        page.click(".choice button:last-child")
        settled(Choice.DISCARDED)
        page.run("document.querySelector('.choice [data-reason=price]').focus()")
        saved.clear()
        page.press("Enter", repeated=5)
        explained()
        assert len(saved) == 1


def test_the_last_wish_counts_even_for_who_leaves_at_once(page, store, tmp_path):
    """While the loop writes, what the user decides waits, and the page may be gone by then."""
    home = add_home(store, "hésitante")
    kept = Decision(choice=Choice.TO_CONTACT, decided_at=START, note="Ancienne.")
    with served(store) as address:
        page.go(address)
        for place in ("suivi", f"bien?id={home}"):
            store.decisions.save(home, kept)
            page.go(address.partition("#")[0] + place)
            store.decisions.save(home, replace(kept, note="Écrite ailleurs."))
            with Database(tmp_path / "scout.db").write():
                for step in (Choice.VISITED, Choice.GIVEN_UP):
                    page.run(
                        f"""{{
                            const steps = document.querySelector("main select");
                            steps.value = "{step}";
                            steps.dispatchEvent(new Event("change"));
                        }}"""
                    )
                page.click(".top a[href='/etat']")
                page.wait("location.pathname === '/etat'")
            until(lambda: store.decisions.get(home).choice != Choice.TO_CONTACT, "nothing saved")
            time.sleep(0.5)
            last = store.decisions.get(home)
            assert (last.choice, last.note) == (Choice.GIVEN_UP, "Écrite ailleurs."), place


def test_the_next_page_shows_what_was_just_decided(page, store, tmp_path):
    """The list waits for the choice, which waits for the loop to stop writing."""
    add_home(store, "écartée")
    with served(store) as address:
        page.go(address)
        page.tab_to("Garder :")
        with Database(tmp_path / "scout.db").write():
            page.press("e")
            page.click(".actions a[href='/suivi?choice=discarded']")
            page.wait("location.pathname === '/suivi'")
            time.sleep(0.5)
        page.wait_for("écartée")


def test_coming_back_to_the_window_does_not_move_the_list(page, store):
    """The click that brings it back would land on another property."""
    for number in range(12):
        add_home(store, f"n° {number}")
    with served(store) as address:
        page.go(address)
        page.tab_to("Garder")
        page.press(*"jjjjjjjj")
        page.wait("scrollY > 500")
        page.run("scrollTo(0, 0)")
        with page.another_tab():
            pass
        page.wait("document.hasFocus()")
        time.sleep(0.2)
        assert page.run("scrollY") == 0


def test_a_list_drawn_with_other_criteria_says_so(page, store):
    add_home(store, "d'avant")
    with served(store) as address:
        page.go(address)
        page.wait("document.querySelector('.state').dataset.state")
        assert "critères" not in page.text(".told")
        change = store.controls.ask(ControlKind.SEARCH_CHANGED, START)
        page.run(NOW)
        store.controls.answer(change, "C'est noté.", START)
        page.run(NOW)
        page.wait_for("Vos critères ont changé Mettre à jour", ".told")
        page.click(".news a")
        page.wait("!document.querySelector('.told[data-news]')")


def test_a_notice_can_be_clicked_while_it_is_told_again(page, store):
    """Drawn again, or still coming in from the side, its link would slip away from the click."""
    add_home(store, "d'avant")
    asked = (
        "performance.getEntriesByType('resource').filter((one) => /inbox/.test(one.name)).length"
    )
    with served(store) as address:
        page.go(address)
        page.wait("document.querySelector('.state').dataset.state")
        change = store.controls.ask(ControlKind.SEARCH_CHANGED, START)
        store.controls.answer(change, "C'est noté.", START)
        page.run(NOW)
        page.wait_for("Vos critères ont changé Mettre à jour", ".told")
        page.run("window.shown = document.querySelector('.news a')")
        for number in range(2):
            before = page.run(asked)
            add_home(store, f"n° {number}")
            run = store.runs.start("sites", START)
            ended = START + timedelta(minutes=number)
            store.runs.finish(run, RunOutcome.DONE, RunReport(found=1), ended)
            page.run(NOW)
            page.wait(f"{asked} > {before}")
        time.sleep(0.2)
        assert page.run("shown === document.querySelector('.news a')")
        assert page.run(ASIDE) == 0


def test_a_search_saved_in_another_tab_is_not_replaced_in_silence(page, store):
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "recherche")
        page.tab_to("Maximum")
        page.write("365000")
        [search] = store.searches.all()
        store.searches.save(replace(search, name="Changée ailleurs"), START)
        page.press("Enter")
        page.wait_for("Cette recherche a changé dans un autre onglet.", "dialog")
        page.press("Escape")
        page.wait("!document.querySelector('dialog')")
        [kept] = store.searches.all()
        assert (kept.name, kept.get("price").setting.maximum) == ("Changée ailleurs", 350_000)
        page.click(".save [type=submit]")
        page.wait_for("Remplacer", "dialog")
        page.click("dialog .danger")
        page.wait_for("C'est enregistré.")
        [mine] = store.searches.all()
        assert (mine.name, mine.get("price").setting.maximum) == (search.name, 365_000)


def test_a_file_whose_price_is_only_wished_can_be_saved(page, store):
    """The page shows no level for the price, for Scout can't do without: nor could it be mended."""
    [search] = store.searches.all()
    plain = search.to_plain()
    for criterion in plain["criteria"]:
        criterion["level"] = "wished" if criterion["key"] == "price" else criterion["level"]
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "recherche")
        page.run(
            f"""{{
                const files = new DataTransfer();
                files.items.add(new File([{json.dumps(json.dumps(plain))}], "ma recherche.json"));
                const picker = document.querySelector("input[type=file]");
                picker.files = files.files;
                picker.dispatchEvent(new Event("change"));
            }}"""
        )
        page.wait_for("Voici « ma recherche.json ».")
        page.click(".save [type=submit]")
        page.wait_for("C'est enregistré.")
        assert [one.get("price").level for one in store.searches.all()] == [Level.REQUIRED] * 2


def test_a_criterion_sorted_out_tells_what_is_left(page, store):
    dear = Judgment("price", Level.REQUIRED, Finding.NOT_MET, "Trop cher")
    small = Judgment("living_area", Level.REQUIRED, Finding.NOT_MET, "Trop petite")
    add_home(store, "chère", dear, outcome=Outcome.DISCARDED)
    add_home(store, "chère et petite", dear, small, outcome=Outcome.DISCARDED)
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "?tab=discarded&because=price")
        assert "Prix : 1 bien" in page.text(".strict")
        page.click(".rows .keep")
        page.wait_for("Tout est trié pour ce critère", ".foot")
        page.wait_for("Il reste 1 annonce écartée pour d'autres raisons.", ".foot")
        page.wait_for("Prix : 0 bien", ".strict")
        page.click(".foot a")
        page.wait_for("Maison chère et petite")


def test_the_notes_of_another_folder_are_not_kept(page, store):
    """Its properties have the same numbers, and are not the same."""
    home = add_home(store, "neuve")
    with served(store) as address:
        base = address.partition("#")[0]
        page.go(base)
        page.run("localStorage.setItem('scout-key', 'of another folder')")
        page.run(f"localStorage.setItem('scout-note-{home}', 'Pas la même maison.')")
        page.go(address)
        page.wait_for("Maison neuve")
        page.go(base + f"bien?id={home}")
        assert page.run("document.querySelector('#note').value") == ""


# --- What must fit ----------------------------------------------------------------

BAR = """(() => {
    const box = (element) => element.getBoundingClientRect();
    const room = document.documentElement.clientWidth;  // without the bar that scrolls
    const state = box(document.querySelector(".top .state"));
    const trouble = [];
    for (const one of document.querySelectorAll(".top nav a")) {
        const { left, right, top, bottom } = box(one);
        const over = right > state.left && left < state.right;
        const level = bottom > state.top && top < state.bottom;
        if (left < 0 || right > room) trouble.push(`${one.text} is cut`);
        if (over && level) trouble.push(`${one.text} is covered`);
    }
    if (state.right > room) trouble.push("the state is cut");
    if (document.documentElement.scrollWidth > room) trouble.push("the page is too wide");
    return trouble;
})()"""


@pytest.mark.parametrize("longest", ["En pause", "En marche, sauf 11 sites"])
def test_the_top_bar_holds_in_any_window(page, store, longest):
    """With the longest that it says: the end of a pause leaves when there is no room for it."""
    if longest == "En pause":
        pause = {
            "status": LoopStatus.PAUSED,
            "pause_reason": PauseReason.WEEKLY_LIMIT,
            "resume_at": START + timedelta(days=5),
        }
        store.loop.save(replace(store.loop.read(), **pause))
    keys = [f"site-{number}" for number in range(12)]
    store.sources.register(
        SourceInfo(key=key, label=key, home=f"https://{key}.example", kinds=frozenset())
        for key in keys
    )
    for key in keys[1:]:
        store.sources.failed(key, START, SourceStatus.CHANGED, "Ce site a changé.")
    with served(store) as address:
        page.go(address)
        page.wait_for(longest, ".state")
        found = {}
        for width in (320, 360, 383, 384, 448, 511, 512, 600, 703, 704, 760, 860, 959, 960, 1280):
            for height in (900, 400):
                page.size(width, height)
                found[width, height] = page.run(BAR)
    assert {size: trouble for size, trouble in found.items() if trouble} == {}


@pytest.mark.parametrize(
    ("address", "chosen", "others"),
    [
        ("/", ".top [aria-current]", ".top nav a:not([aria-current])"),
        ("/", ".tabs [aria-current]", ".tabs a:not([aria-current])"),
        ("/recherche", ".levels label:has(:checked)", ".levels label:not(:has(:checked))"),
        ("/recherche", ".choices label:has(:checked)", ".choices label:not(:has(:checked))"),
    ],
)
def test_what_is_chosen_shows_without_our_colours(page, filled, address, chosen, others):
    """Windows can impose its own: the tints are lost, and every border shows."""
    looks = """((selector) => [...new Set([...document.querySelectorAll(selector)].map((one) => {
        const { borderBottomColor, borderBottomWidth } = getComputedStyle(one);
        const box = one.querySelector("input:checked");
        const ticked = Boolean(box) && getComputedStyle(box).opacity !== "0";
        return `${borderBottomColor} ${borderBottomWidth} ${ticked}`;
    }))])"""
    page.go(filled + address)
    colours = {"name": "forced-colors", "value": "active"}
    page.ask("Emulation.setEmulatedMedia", features=[colours])
    try:
        mine, theirs = page.run(f"[{chosen!r}, {others!r}].map({looks})")
    finally:
        page.ask("Emulation.setEmulatedMedia", features=[])
    assert mine and theirs and not set(mine) & set(theirs)


def test_a_low_window_leaves_room_for_the_list(page, store):
    """A laptop enlarged four times shows a few lines: nothing may stay over them."""
    home, *_ = [add_home(store, f"n° {number}") for number in range(5)]
    stays = """((bars) => {
        const [before, after] = [500, 540].map((place) => {
            scrollTo(0, place);
            if (scrollY !== place) throw new Error("the page is too short for this test");
            return bars.map((one) => one.getBoundingClientRect().top);
        });
        return bars.some((one, at) => one.checkVisibility() && before[at] === after[at]);
    })([...document.querySelectorAll(".top, .choice, .save")])"""
    with served(store) as address:
        page.go(address)
        for low in ("", f"bien?id={home}", "recherche"):
            page.go(address.partition("#")[0] + low)
            if low == "recherche":  # its pill only shows once something has changed
                page.run("document.querySelector('#name').focus()")
                page.write(" bis")
                assert page.run(SAVES)
            for height, covered in ((900, True), (400, False)):
                page.size(640, height)
                assert page.run(stays) is covered, (low, height)
        # Nor over the property that comes next, once one is discarded by a key.
        page.size(320, 256)
        page.go(address.partition("#")[0])
        page.tab_to("n° 4")
        page.press("e")
        page.wait_for("Pourquoi ?", ".sorted")
        assert "n° 3" in page.run("document.elementFromPoint(100, 60).closest('li').textContent")


def test_the_note_shows_without_going_to_the_end_of_the_page(page, store):
    """The column that holds it stays beside the description, and may be taller than the window:
    here, with the doubts of Scout and the reasons to discard."""
    draft = a_listing(options={"description": "Plein sud.\n" * 200})
    home = store.listings.save(draft, START, whole_page=True).listing.property_id
    doubts = tuple(
        Judgment(key, Level.REQUIRED, Finding.UNKNOWN, f"{key} à vérifier")
        for key in ("garden", "parking", "land_area")
    )
    [search] = store.searches.all()
    store.matches.save(search.id, {home: Verdict(Outcome.TO_CHECK, doubts)}, START)
    long = Decision(choice=Choice.DISCARDED, decided_at=START, note="À revoir.\n" * 15)
    store.decisions.save(home, long)
    column = "document.querySelector('.side').getBoundingClientRect()"
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + f"bien?id={home}")
        for height, fits in ((800, False), (1600, True)):
            page.size(1280, height)
            page.run("scrollTo(0, 900)")
            page.wait("scrollY === 900")
            assert (page.run(f"{column}.height") < height - 100) is fits, "not what is tested here"
            assert page.run(f"{column}.bottom") <= height, "the note is below the window"
            assert (page.run(f"{column}.top") > 0) is fits


def test_a_photo_fills_a_frame_of_almost_its_shape(page, filled):
    """Else it shows whole: nothing of a home is cut to look nice."""
    open_one(page, filled, "/bien")
    stage = "document.querySelector('.album img')"
    page.wait(f"{stage}?.naturalWidth")
    for height, fit in ((900, "cover"), (400, "contain"), (900, "cover")):
        page.size(1280, height)
        page.wait(f"getComputedStyle({stage}).objectFit === '{fit}'")


def test_the_keyboard_stays_where_it_is_when_the_state_changes(page, store):
    infos = [
        SourceInfo(key=key, label=key.title(), home=f"https://{key}.example", kinds=frozenset())
        for key in ("atlas", "comète")
    ]
    store.sources.register(infos)
    store.sources.failed("atlas", START, SourceStatus.CHANGED, "Ce site a changé.")
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "etat")
        page.run("document.querySelector('main a[href=\"/sources\"]').focus()")
        store.sources.failed("comète", START, SourceStatus.CHANGED, "Ce site a changé.")
        page.run(NOW)
        page.wait_for("Comète : ce site a changé.")
        assert page.run("document.activeElement.textContent") == "Sources"


def test_a_site_that_refuses_is_only_good_to_know(page, store):
    """Scout respects it and reads the others. In red, it would look like a breakdown."""
    store.sources.register(
        SourceInfo(key=key, label=key.title(), home=f"https://{key}.example", kinds=frozenset())
        for key in ("atlas", "comète")
    )
    store.sources.refused("atlas", START, START + timedelta(days=1), "Ce site a refusé Scout.")
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "etat")
        assert "Bon à savoir" in page.text() and "Ce qui ne va pas" not in page.text()
        assert page.text(".problems.calm").startswith("Atlas : ce site a refusé Scout.")
        store.sources.failed("comète", START, SourceStatus.CHANGED, "Ce site a changé.")
        page.run(NOW)
        page.wait_for("Ce qui ne va pas")
        assert page.text(".problems:not(.calm)") == "Comète : ce site a changé."
        assert page.text(".problems.calm").startswith("Atlas : ce site a refusé Scout.")


# --- What strangers write ---------------------------------------------------------

HOSTILE = "<img src=x onerror=\"document.title='pris'\"><script>document.title='pris'</script>"


def test_a_listing_can_not_slip_code_into_the_page(page, store):
    [search] = store.searches.all()
    trap = a_listing(
        Fact("garden", True, Origin.TEXT, HOSTILE),
        options={"title": HOSTILE, "description": HOSTILE},
    )
    home = store.listings.save(trap, START, whole_page=True).listing.property_id
    why = Judgment("garden", Level.WISHED, Finding.MET, HOSTILE, quote=HOSTILE)
    store.matches.save(search.id, {home: Verdict(Outcome.KEPT, (why,))}, START)
    with served(store) as address:
        page.go(address)
        assert plain_count(page) >= 1
        page.go(address.partition("#")[0] + f"bien?id={home}")
        assert plain_count(page) >= 3
        assert page.run("document.querySelectorAll('main script, img[src=x]').length") == 0
        assert "pris" not in page.run("document.title").replace(HOSTILE, "")
        assert page.said == []


def plain_count(page: Browser) -> int:
    """How many times the trap is read as it was typed, by a person."""
    return page.text().count(HOSTILE)
