"""The pages in a real browser: what no reading of their files can tell.

Around them, ``scout demo`` as a visitor gets it: the server, the loop and the database of
every day, on invented listings.
"""

import json
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta

import pytest

from scout.core.criteria import Level
from scout.core.decision import Choice, Decision, Refusal
from scout.core.errors import BudgetReachedError, ClaudeSignedOutError
from scout.core.french import when
from scout.core.listing import Channel, Fact, Listing, Origin
from scout.core.mailbox import Mailbox
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.portals import PASTED
from scout.core.state import (
    BrainCall,
    ControlKind,
    LoopStatus,
    PauseReason,
    RunOutcome,
    RunReport,
    SourceInfo,
    SourceStatus,
    TaskName,
    Texts,
)
from scout.core.verdict import Finding, Judgment, Outcome, Verdict
from scout.dashboard.app import PAGES
from scout.store import Store
from scout.store.database import Database
from tests.browser import Browser, plain
from tests.dashboard.pages import (
    HAS_FOUND,
    add_home,
    at_work,
    demonstration,
    served,
    until,
)
from tests.fakes import START, FakeBrain, a_listing, a_search, worked_daily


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


def complaints(page) -> list[str]:
    """What the console says, but for the ground of the maps: no test has the Internet."""
    return [one for one in page.said if "data.geopf.fr" not in one]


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
    assert complaints(page) == []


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
        page.tab_to("Commencer")
        page.press("Enter")
        page.wait_for("Bienvenue")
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
        assert complaints(page) == []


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


def weigh(store: Store, home: int, score: float, sentence: str) -> None:
    """What Claude thinks of this property, for the only search."""
    [search] = store.searches.all()
    estate = store.board.estate(home)
    verdict = estate.verdicts[search.id]
    store.matches.save(search.id, {home: replace(verdict, score=score)}, START)
    told = estate.listings, verdict.judgments
    assert store.matches.weighed(search.id, *told, sentence, START)


SAVES = "document.querySelector('.save').checkVisibility()"  # the pill that offers to save

ASIDE = """
(() => {
    const news = document.querySelector(".news");
    const left = () => news.getBoundingClientRect().left;
    news.style.animation = "none";
    const place = left();
    news.style.animation = "";
    const [coming] = news.getAnimations();
    if (!coming) {
        const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
        throw new Error(`it does not come in: ${innerHeight}, ${still}, ${news.outerHTML}`);
    }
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
        "": ("Dites à Scout ce que vous cherchez", ["Commencer"]),
        "bienvenue": ("Dites ce que vous cherchez", ["Décrire ma recherche"]),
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
        where = "Indiquez une ville, un rayon ou un trajet, en « obligatoire »."
        assert page.text("#cities .error") == where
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
        assert complaints(page) == []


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


def test_the_next_page_knows_a_choice_that_is_still_on_its_way(page, store):
    """On a slow computer, the last request of a page may come after the first ones of the next."""
    home = add_home(store, "n° 1")
    page.size(375, 600)
    with served(store) as address:
        page.go(address)
        page.run(
            """(() => {
                const send = window.fetch;
                const late = (options) => options?.body?.includes('"reason":"place"');
                window.fetch = (address, options) =>
                    late(options) ? new Promise(() => {}) : send(address, options);
            })()"""
        )
        page.tab_to("Garder :")
        page.press("e")
        page.wait("document.querySelector('.late:not([hidden])')")
        page.wait("sessionStorage.getItem('scout-late') === '{}'")  # answered: nothing to say again
        page.press("2")
        page.wait("document.querySelector('.late').hidden")
        assert store.decisions.get(home).reason is None, "it is still on its way"
        page.go(address.partition("#")[0] + "suivi?choice=discarded")
        page.wait_for("Raison : mal situé")
        assert store.decisions.get(home).reason is Refusal.PLACE
        # Answered by now: it is not said once more, over what was decided since.
        store.decisions.save(home, Decision(choice=Choice.TO_CONTACT, decided_at=START))
        page.go(address.partition("#")[0] + "suivi")
        page.wait_for("Maison n° 1")
    assert store.decisions.get(home).choice is Choice.TO_CONTACT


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
        assert complaints(page) == []


def test_a_scout_that_only_has_alerts_says_when_it_reads_them(page, store):
    """Every site is turned off: Scout has none to go through, nor to go back to."""
    box = Mailbox(address="mes.alertes@exemple.fr", server="imap.exemple.fr")
    atlas = SourceInfo(key="atlas", label="Atlas", home="https://atlas.example", kinds=frozenset())
    store.sources.register([atlas])
    store.sources.enable("atlas", False)
    store.mailbox.connect(box, START)
    store.mailbox.answered(box, START)
    store.runs.finish(store.runs.start("sites", START), RunOutcome.DONE, RunReport(), START)
    soon = plain(when(START + timedelta(minutes=10), START))
    with served(store) as address:
        for next_pass_at in (START + timedelta(hours=2), START):  # the last one is about to begin
            store.loop.save(replace(store.loop.read(), next_pass_at=next_pass_at))
            page.go(address)
            page.wait("document.querySelector('.foot .empty')")
            assert page.text(".foot h2") == "Aucune annonce à trier pour le moment"
            assert page.text(".foot .soft") == f"Scout lira vos alertes {soon}."
            ways = "[...document.querySelectorAll('.foot a')].map((a) => a.text)"
            assert page.run(ways) == ["Voir les sources", "Élargir ma recherche"]
        page.go(address.partition("#")[0] + "etat")
        assert page.text("h1") == "Scout est en marche."
        assert page.text(".now .text") == f"Il lira vos alertes {soon}."


# --- What moves meanwhile ---------------------------------------------------------

ROWS = "[...document.querySelectorAll('.rows > li')].map((one) => Number(one.dataset.id))"
NOW = "document.dispatchEvent(new Event('visibilitychange'))"  # the state is asked for at once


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
            page.click(".rows .actions button")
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
        page.click(".rows > li:nth-child(1) .actions button")
        page.wait_for("De retour dans Nouvelles")
        [other] = [home for home in homes if store.decisions.get(home)]
        with page.another_tab():
            page.go(base + f"bien?id={other}#note")
            page.write("Appeler.")
            page.wait_for("Enregistrée à", "#note-state")  # the other tabs have been told
            assert store.decisions.get(other).note == "Appeler."
            page.go(base + f"bien?id={new}")
            page.click(".choice button:not(.keep)")
            page.wait_for("Écarté. Pourquoi ?", ".choice")  # the other tabs have been told
            assert store.decisions.get(new)
        page.wait_for("Voir le bien que vous avez écarté")
        assert "Appeler." in page.text()
        assert "De retour dans Nouvelles" in page.text()
        assert page.run("document.querySelectorAll('.rows > li').length") == 2


def test_a_note_is_told_to_the_other_tabs_even_when_its_page_closes_at_once(page, store):
    """The answer of the server finds nobody there. The list must not go on showing the old one."""
    home = add_home(store, "à visiter")
    store.decisions.save(home, Decision(choice=Choice.VISITED, decided_at=START, note="Bruyant."))
    with served(store) as address:
        base = address.partition("#")[0]
        page.go(address)
        page.go(base + "suivi")
        with page.another_tab():
            page.go(base + f"bien?id={home}#note")
            page.write(" Trop cher.")
            page.go(base + "sources")
        page.wait_for("Bruyant. Trop cher.")
        until(lambda: store.decisions.get(home).note == "Bruyant. Trop cher.", "never sent")
        assert store.decisions.get(home).choice is Choice.VISITED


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
            page.wait_for("Enregistrée à", "#note-state")  # the other tabs have been told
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
        page.wait("document.querySelector('.choice .small')")  # drawn once the answer has come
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
        page.wait("document.querySelector('.choice [data-reason=price]')")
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
        page.wait_for("Vos critères ont changé Actualiser la liste", ".told")
        page.click(".news a")
        page.wait("!document.querySelector('.told[data-news]')")


@pytest.mark.parametrize(
    "answer",
    [
        "new Promise((_, fail) => cut(fail))",
        "new Response(new ReadableStream({ start: (body) => cut((why) => body.error(why)) }))",
    ],
    ids=["never begins", "never ends"],
)
def test_a_dashboard_that_does_not_answer_is_told(page, store, answer):
    """It still takes the questions: held up in its terminal, for instance."""
    with served(store) as address:
        page.go(address)
        page.wait_for("En marche", ".top .state")
        page.run(
            f"""{{
                const [asks, lasts] = [window.fetch, AbortSignal.timeout];
                AbortSignal.timeout = () => lasts.call(AbortSignal, 50);
                window.fetch = async (address, {{ signal }}) => {{
                    const cut = (fail) =>
                        signal?.addEventListener("abort", () => fail(signal.reason));
                    return {answer};
                }};
                window.wake = () => [window.fetch, AbortSignal.timeout] = [asks, lasts];
            }}"""
        )
        page.run(NOW)
        page.wait_for("Ne répond plus", ".top .state")
        page.run("wake() && null")
        page.run(NOW)
        page.wait_for("En marche", ".top .state")


def test_what_is_saved_is_waited_for(page, store):
    """Cut short, it may have been heard all the same, and would be asked for again."""
    home = add_home(store, "à garder")
    with served(store) as address:
        page.go(address)
        page.run(
            """{
                const asks = window.fetch;
                window.asked = [];
                window.fetch = (address, options) => {
                    asked.push([options.method, Boolean(options.signal)]);
                    return asks(address, options);
                };
            }"""
        )
        page.click(".rows .keep")
        until(lambda: store.decisions.get(home) is not None, "never kept")
        page.run(NOW)
        page.wait("asked.some(([method]) => method === 'GET')")
        assert {method: is_cut for method, is_cut in page.run("asked")} == {
            "PUT": False,
            "GET": True,
        }


@pytest.mark.parametrize("task", [TaskName.MAILBOX, TaskName.CAPTURES, TaskName.AGENCIES])
def test_a_home_is_told_whatever_brings_it(page, store, task):
    """An alert, the user or an agency: the sites may have nothing new for hours."""
    add_home(store, "d'avant")
    with served(store) as address:
        page.go(address)
        page.wait("document.querySelector('.state').dataset.state")
        add_home(store, "reçue", hours=1)
        store.runs.finish(store.runs.start(task, START), RunOutcome.DONE, RunReport(), START)
        page.run(NOW)
        page.wait_for("1 nouvelle annonce Afficher", ".told")
        assert "Maison reçue" not in page.text(".rows"), "the list does not move by itself"
        page.click(".news a")
        page.wait_for("Maison reçue", ".rows")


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
        page.wait_for("Vos critères ont changé Actualiser la liste", ".told")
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


def test_what_claude_thinks_is_told_and_shown_when_the_user_wants(page, store):
    """A home changes under no one's eyes: its score and its sentence wait for a click."""
    silent = Judgment("garden", Level.REQUIRED, Finding.UNKNOWN, "L'annonce n'en dit rien")
    home = add_home(store, "à lire", silent, outcome=Outcome.TO_CHECK)
    with served(store) as address:
        page.go(address)
        page.wait_for("Maison à lire")
        assert "de votre recherche" not in page.text(".rows")
        at_work(store, TaskName.READING)
        page.run(NOW)
        page.wait_for("Claude lit des annonces", ".top")
        weigh(store, home, 87.4, "Un jardin plein sud, mais une route passante.")
        at_work(store)
        page.run(NOW)
        page.wait_for("Claude a lu 1 annonce Actualiser la liste", ".told")
        assert "de votre recherche" not in page.text(".rows")
        page.click(".news a")
        page.wait_for("Un jardin plein sud, mais une route passante.", ".rows")
        assert page.text(".photo .score") == "87 %"
        assert "Répond à 87 % de votre recherche." in page.text(".rows")
        assert "À vérifier : jardin" in page.text(".rows")
        page.click(".rows h2 a")
        page.wait_for("Scout hésite", ".verdict")
        thought = "Répond à 87 % de votre recherche. Un jardin plein sud, mais une route passante."
        assert f"{thought} Résumé écrit par Claude d'après l'annonce." in page.text(".verdict")
        assert "87 % est la part de votre recherche que ce bien remplit" in page.text()


def test_a_home_set_aside_says_why_whatever_claude_thinks_of_it(page, store):
    """Claude may praise what a criterion of the user discards."""
    dear = Judgment("price", Level.REQUIRED, Finding.NOT_MET, "350 000 € pour 300 000 € au plus")
    home = add_home(store, "trop chère", dear, outcome=Outcome.DISCARDED)
    weigh(store, home, None, "Une maison lumineuse, au calme.")
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "?tab=discarded")
        page.wait_for("350 000 € pour 300 000 € au plus", ".rows")
        assert "Une maison lumineuse" not in page.text(".rows")


def test_a_home_out_of_the_search_says_why_and_how_to_find_it_again(page, store):
    """Sent from the browser, or come with an alert: no list will ever show it."""
    away = a_listing(options={"external_id": "loin", "title": "Maison au loin"}, insee="49007")
    home = store.listings.save(away, START, whole_page=True).listing.property_id
    add_home(store, "ici")
    with served(store) as address:
        page.go(address)
        page.wait_for("Maison ici", ".rows")
        page.go(address.partition("#")[0] + f"bien?id={home}")
        page.wait_for("Cette commune n'est pas dans votre zone.", ".verdict")
        page.wait_for("Ce bien n'est dans aucune liste à trier. Pour le retrouver, gardez-le.")
        page.click(".choice .keep")
        until(lambda: store.decisions.get(home) is not None, "the choice was not saved")
        page.go(address.partition("#")[0] + "suivi")
        page.wait_for("Maison au loin", ".rows")


def test_a_home_that_leaves_the_list_is_told(page, store):
    """Claude has read that it is a life annuity, or its site has withdrawn it."""
    add_home(store, "qui reste")
    gone, sorted_ = add_home(store, "en viager"), add_home(store, "gardée")
    [search] = store.searches.all()
    with served(store) as address:
        page.go(address)
        page.wait_for("Maison en viager", ".rows")
        page.click(f".rows [data-id='{sorted_}'] .keep")
        until(lambda: store.decisions.get(sorted_) is not None, "the choice was not saved")
        page.run(NOW)
        at_work(store, TaskName.READING)
        annuity = Judgment("transaction", Level.REQUIRED, Finding.NOT_MET, "Vente en viager")
        verdict = Verdict(Outcome.DISCARDED, (annuity,))
        store.matches.save(search.id, {gone: verdict}, START)
        page.run(NOW)
        page.wait_for("1 bien n'est plus ici Actualiser la liste", ".told")
        assert "Maison en viager" in page.text(".rows"), "the list does not move by itself"
        page.click(".news a")
        page.wait("!document.querySelector('.told[data-news]')")
        page.wait_for("Maison qui reste", ".rows")
        assert "Maison en viager" not in page.text(".rows")


def test_the_user_knows_what_scout_took_of_the_subscription(page, store):
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "etat")
        page.wait_for("Depuis sept jours, Scout n'a rien demandé à Claude.")
        home = store.board.estate(add_home(store, "lue"))
        store.listings.read(home.listings[0], [], START)
        call = BrainCall(
            task="read_listing",
            model="haiku",
            input_tokens=5_200,
            output_tokens=900,
            duration_ms=1_000,
            succeeded=True,
        )
        store.brain_calls.record(call, START)
        page.run(NOW)
        told = "Scout a posé 1 question à Claude, qui a lu 1 annonce. Cela représente 6 100 tokens"
        page.wait_for(told)


def test_a_question_that_read_no_listing_does_not_speak_of_one(page, store):
    """Only a sentence was understood."""
    call = BrainCall(
        task="understand_search",
        model="sonnet",
        input_tokens=2_000,
        output_tokens=300,
        duration_ms=1_000,
        succeeded=True,
    )
    store.brain_calls.record(call, START)
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "etat")
        page.wait_for("Scout a posé 1 question à Claude. Cela représente 2 300 tokens")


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
        assert page.text(".notice .reasons") == (
            "« Prix » : toujours obligatoire. Augmentez le maximum si vous pouvez aller au-delà."
        )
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


@pytest.mark.parametrize(
    ("key", "ago", "said"), [("k" * 43, 0, True), ("k" * 43, 90, False), ("another", 0, False)]
)
def test_an_old_choice_is_not_said_again_nor_that_of_another_folder(page, store, key, ago, said):
    home = add_home(store, "neuve")
    with served(store) as address:
        page.go(address.partition("#")[0])
        page.run(f"localStorage.setItem('scout-key', '{key}')")
        page.run(
            f"""sessionStorage.setItem("scout-late", JSON.stringify({{
                "/estates/{home}/decision": {{
                    at: `${{Date.now() - {ago * 1000}}} 0.5`,
                    method: "PUT",
                    body: {{ choice: "to_contact" }},
                }},
            }}))"""
        )
        page.go(address)
        page.wait_for("Nouvelles 0" if said else "Maison neuve")
        assert page.run("sessionStorage.getItem('scout-late')") in (None, "{}")
    assert bool(store.decisions.get(home)) is said


def test_a_choice_said_again_is_kept_until_its_answer_and_does_not_hold_the_page(page, store):
    home = add_home(store, "neuve")
    save, goes_on = store.decisions.save, threading.Event()
    store.decisions.save = lambda *wish: goes_on.wait(60) and save(*wish)
    try:
        with served(store) as address:
            page.go(address)
            page.wait_for("Maison neuve")
            page.tab_to("Garder :")
            page.press("g")
            page.wait("sessionStorage.getItem('scout-late')?.includes('to_contact')")
            page.go(address.partition("#")[0] + "etat")
            page.wait("document.querySelector('.top .state').textContent")  # the page goes on
            assert "to_contact" in page.run("sessionStorage.getItem('scout-late')")
            goes_on.set()
            page.wait("sessionStorage.getItem('scout-late') === '{}'")
            assert store.decisions.get(home).choice is Choice.TO_CONTACT
    finally:
        goes_on.set()


# --- What must fit ----------------------------------------------------------------

BAR = """(() => {
    const box = (element) => element.getBoundingClientRect();
    const room = document.documentElement.clientWidth;  // without the bar that scrolls
    const state = box(document.querySelector(".top .state"));
    const look = box(document.querySelector(".top .look"));
    const trouble = [];
    for (const one of document.querySelectorAll(".top nav a")) {
        const { left, right, top, bottom } = box(one);
        const over = right > state.left && left < state.right;
        const level = bottom > state.top && top < state.bottom;
        if (left < 0 || right > room) trouble.push(`${one.text} is cut`);
        if (over && level) trouble.push(`${one.text} is covered`);
    }
    if (state.right > look.left) trouble.push("the state is covered");
    if (look.right > room) trouble.push("the look is cut");
    if (look.width < 40 || look.height < 40) trouble.push("the look is small");
    if (room > 384 && state.height > 40) trouble.push("the state is on two lines");
    if (box(document.querySelector(".top .home svg")).width < 28) trouble.push("the logo is cut");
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
    widths = (320, 360, 383, 384, 448, 511, 512, 600, 703, 704, 768, 863, 864, 959, 960, 1280)
    with served(store) as address:
        page.go(address)
        page.wait_for(longest, ".state")
        found = {}
        for width in widths:
            for height in (900, 400):
                page.size(width, height)
                found[width, height] = page.run(BAR)
    assert {size: trouble for size, trouble in found.items() if trouble} == {}


def test_what_scout_is_doing_has_room_with_letters_twice_as_large(page, store):
    """320 pixels are then worth 160. The five pages scroll, and these words can't."""
    is_whole = """(([home, words, pages]) =>
        words.right <= document.documentElement.clientWidth && words.bottom <= pages.top
            && (words.left >= home.right || words.top >= home.bottom))(
        [".home", ".state span", "nav"].map((one) =>
            document.querySelector(`.top ${one}`).getBoundingClientRect()))"""
    at_work(store, TaskName.SITES)
    with served(store) as address:
        page.go(address)
        page.wait_for("Recherche en cours", ".state")
        for width in (160, 200, 255, 256):
            for height in (900, 400):
                page.size(width, height)
                assert page.run(is_whole), (width, height)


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
    is_measured = """(({ style, offsetHeight: tall }) =>
        style.getPropertyValue("--tall") === `${tall}px`)(document.querySelector(".side"))"""
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + f"bien?id={home}")
        for height, fits in ((800, False), (1600, True)):
            page.size(1280, height)
            page.run("scrollTo(0, 900)")
            page.wait("scrollY === 900")
            page.wait(is_measured)  # just before it is drawn: slow computers have yet to do it
            assert (page.run(f"{column}.height") < height - 100) is fits, "not what is tested here"
            assert page.run(f"{column}.bottom") <= height, "the note is below the window"
            assert (page.run(f"{column}.top") > 0) is fits


def test_a_page_that_scout_could_not_read_sends_to_the_site(page, store):
    """Nothing to ask the agency: the listing itself may well say it all."""
    address_only = (Fact("kind", "house", Origin.ADDRESS), Fact("city", "Nantes", Origin.ADDRESS))
    draft = a_listing(options={"title": "", "description": "", "facts": address_only})
    home = store.listings.save(draft, START, whole_page=True).listing.property_id
    doubt = Judgment("garden", Level.REQUIRED, Finding.UNKNOWN, "Jardin non précisé")
    [search] = store.searches.all()
    store.matches.save(search.id, {home: Verdict(Outcome.TO_CHECK, (doubt,))}, START)
    with served(store) as address:
        page.go(address)
        page.wait_for("page que Scout n'a pas pu lire", ".rows")
        page.go(address.partition("#")[0] + f"bien?id={home}")
        page.wait_for("Scout n'a pas pu lire sa page.")
        assert "ouvrez l'annonce pour en savoir plus" in page.text()
        assert "pas encore lu" not in page.text()
        assert "À demander" not in page.text()


def test_what_a_site_keeps_on_its_page_is_to_be_read_there(page, store):
    """Neither a quote of it, nor « à demander à l'agence »: the listing does say it."""
    home = "https://safti.example"
    store.sources.register([SourceInfo(key="safti", label="Safti", home=home, kinds=frozenset())])
    store.sources.lets("safti", Texts.EXTRACT)
    text = f"Quatre chambres. {'Une maison de ville. ' * 30}DPE en cours."
    draft = a_listing(options={"source": "safti", "description": text})
    home = store.listings.save(draft, START, whole_page=True).listing.property_id
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + f"bien?id={home}")
        page.wait_for("DPE : à vérifier sur la page de l'annonce, la suite du texte en parle.")
        assert "Chambres : à vérifier, le texte dit : Quatre chambres." in page.text()
        assert "DPE en cours" not in page.text()
        silent = page.run("document.querySelector('.reasons li').textContent")
        assert "Non précisé" in silent, silent
        assert "DPE" not in silent
        assert complaints(page) == []


def sold_by(store: Store, *sites: str, together: bool = True) -> list[Listing]:
    """One home, that each of these agencies sells for a little more than the one before."""
    [search] = store.searches.all()
    listings = []
    for rank, site in enumerate(sites):
        about = {
            "external_id": f"A{rank}",
            "source": site,
            "url": f"https://{site}.example/A{rank}",
            "description": f"Vue par {site}.",
        }
        price, area = 300_000 + rank * 10_000, 118 + rank
        draft = a_listing(price=price, living_area=area, options=about)
        listing = store.listings.save(draft, START, whole_page=True).listing
        store.matches.save(search.id, {listing.property_id: Verdict(Outcome.KEPT, ())}, START)
        listings.append(listing)
    if together:
        put_together(store, *listings)
    return listings


def put_together(store: Store, first: Listing, *others: Listing) -> None:
    same = Comparison(Likeness.SAME, ("même terrain de 812 m²",))
    for other in others:
        assert store.homes.settle(first, other, same, Judge.RULES, START) == {first.property_id}


def of_the_home(store: Store, home: int) -> list[str]:
    return [listing.source for listing in store.board.estate(home).listings]


def test_a_listing_put_with_the_wrong_home_leaves_it_and_comes_back(page, store):
    home = sold_by(store, "orpi", "safti")[0].property_id
    store.decisions.save(home, Decision(choice=Choice.TO_CONTACT, decided_at=START))
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + f"bien?id={home}")
        page.wait_for("2 annonces pour ce bien")
        assert "Même terrain de 812 m²." in page.text(".together")
        page.tab_to("Séparer l'annonce vue sur Orpi")  # the wrong one may be the cheapest
        page.tab_to("Séparer l'annonce vue sur Safti")
        page.press("Enter")
        page.wait_for("Vous avez séparé de ce bien l'annonce vue sur Safti.")
        there = page.run("document.activeElement.id")
        assert there.startswith("apart-"), "a screen reader says it"
        assert "2 annonces" not in page.text()
        assert page.text(".choice").startswith("Gardé")
        assert of_the_home(store, home) == ["orpi"]
        page.go(address.partition("#")[0] + f"bien?id={home}")  # days later
        page.wait_for("Vous avez séparé de ce bien l'annonce vue sur Safti.")
        page.tab_to("Réunir avec l'annonce vue sur Safti")
        page.press("Enter")
        page.wait_for("2 annonces pour ce bien")
        assert page.run("document.activeElement.id") == "together"
        assert "Vous avez séparé" not in page.text()
        assert "Vous l'avez remise avec ce bien." in page.text(".together")
        assert of_the_home(store, home) == ["orpi", "safti"]
        assert complaints(page) == []


def test_a_listing_taken_apart_is_a_home_to_look_at(page, store):
    """Of three, the first one may be the intruder. What was decided stays with the others."""
    home = sold_by(store, "orpi", "safti", "foncia")[0].property_id
    store.decisions.save(home, Decision(choice=Choice.TO_CONTACT, decided_at=START))
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + f"bien?id={home}")
        page.wait_for("3 annonces pour ce bien")
        page.click(".together button")
        page.wait_for("Vous avez séparé de ce bien l'annonce vue sur Orpi.")
        assert "2 annonces pour ce bien" in page.text()
        assert page.text(".choice").startswith("Gardé")
        assert page.text(".price").startswith("310 000 €")
        page.click("[id^='apart-'] a")
        page.wait_for("Voir l'annonce sur Orpi")
        assert page.text(".choice").startswith("Garder")
        assert page.text(".price").startswith("300 000 €")
        # From there too, they go back together, to where the user has sorted the home.
        page.wait_for("Vous avez séparé de ce bien les annonces vues sur Safti et Foncia.")
        page.click("[id^='apart-'] button")
        page.wait_for("3 annonces pour ce bien")
        assert page.run("location.search") == f"?id={home}"
        assert page.text(".choice").startswith("Gardé")
        assert "Vous avez séparé" not in page.text()
        assert complaints(page) == []


def test_a_pasted_text_is_not_said_to_come_from_a_site(page, store):
    home = sold_by(store, "orpi", "safti", PASTED)[0].property_id
    with served(store) as address:
        page.go(address.replace("#", f"bien?id={home}#"))
        page.tab_to("Séparer le texte collé")
        page.click(".together button")
        page.wait_for("Vous avez séparé de ce bien l'annonce vue sur Orpi.")
        page.click("[id^='apart-'] a")
        both = "l'annonce vue sur Safti et le texte collé"
        page.wait_for(f"Vous avez séparé de ce bien {both}.")
        page.tab_to(f"Réunir avec {both}")


@pytest.mark.parametrize(
    ("source", "channel", "words"),
    [
        (
            "leboncoin",
            Channel.MAIL,
            "Pour voir l'annonce, ouvrez l'e-mail de l'alerte : Scout n'en a pas le lien.",
        ),
        (
            PASTED,
            Channel.PASTE,
            "Pour voir l'annonce, retrouvez-la sur son site : vous l'avez collée sans son lien.",
        ),
    ],
)
def test_a_listing_without_a_link_says_how_to_see_it(page, store, source, channel, words):
    draft = replace(a_listing(), source=source, channel=channel, url=None)
    home = store.listings.save(draft, START).listing.property_id
    with served(store) as address:
        page.go(address.replace("#", f"bien?id={home}#"))
        assert words in page.text(".sheet")
        assert page.run("document.querySelectorAll('main a[target=_blank]').length") == 0


def test_what_agencies_say_of_one_home_is_not_repeated(page, store):
    infos = [
        SourceInfo(key=key, label=key.title(), home=f"https://{key}.example", kinds=frozenset())
        for key in ("orpi", "safti")
    ]
    store.sources.register(infos)
    store.sources.lets("safti", Texts.NOT_BY_AI)
    home = sold_by(store, "orpi", "safti", "safti")[0].property_id
    with served(store) as address:
        page.go(address)
        page.wait_for("Orpi, Safti · 3 annonces", ".rows")
        page.click(".rows h2 a")
        page.wait_for("Ce que disent les annonces")
        assert page.run(f"location.search.includes('id={home}')")
        assert page.run("document.querySelectorAll('.body dl').length") == 1
        area = "118 m² Safti n° 1 : 119 m² Safti n° 2 : 120 m²"
        assert f"Surface habitable {area}" in page.text(".body dl")
        assert "Vue par orpi." in page.text()
        assert "Vue par safti." not in page.text(), "folded: often the same in other words"
        page.tab_to("Description (Safti n° 1)")
        page.press("Enter")
        page.wait_for("Vue par safti.")
        assert "Claude ne l'a pas lue" in page.text("details[open]")
        page.click(".side a[href='#together']")
        page.wait("document.querySelector('.together').getBoundingClientRect().top < innerHeight")
        links = "[...document.querySelectorAll('.together a')]"
        assert page.run(f"{links}.map((one) => one.host)") == [
            "orpi.example",
            "safti.example",
            "safti.example",
        ]
        assert page.run(f"{links}.every((one) => one.target === '_blank')")


def test_an_old_address_leads_to_the_home_with_the_note_begun_there(page, store):
    one, other = sold_by(store, "orpi", "safti", together=False)
    with served(store) as address:
        base = address.partition("#")[0]
        page.go(address)
        page.go(base + f"bien?id={other.property_id}#note")
        page.write("Rappeler l'agence.")
        page.wait_for("elle reste dans ce navigateur")
        put_together(store, one, other)
        page.go(base + f"bien?id={other.property_id}")
        page.wait(f"location.search === '?id={one.property_id}'")
        page.wait_for("2 annonces pour ce bien")
        assert page.run("document.getElementById('note').value") == "Rappeler l'agence."


VISIT = Decision(choice=Choice.VISIT_PLANNED, decided_at=START, note="Samedi, 10 h.")
SORTED_ALREADY = "Vous avez déjà trié ce bien, vu dans une autre annonce : « visite prévue »."


def test_an_old_card_never_replaces_a_choice_that_it_does_not_show(page, store):
    """Its home was put with one that the user has sorted, after the list was drawn."""
    one, other = sold_by(store, "orpi", "safti", together=False)
    store.decisions.save(one.property_id, VISIT)
    with served(store) as address:
        page.go(address)
        page.wait_for("Safti", ".rows")
        put_together(store, one, other)
        page.tab_to("Écarter :")
        page.press("Enter")
        page.wait_for(SORTED_ALREADY, ".say [role=alert]")
        page.wait("!document.querySelector('.sorted')")
        assert store.decisions.get(one.property_id) == VISIT


def test_an_old_card_sorts_the_home_and_takes_it_back(page, store):
    one, other = sold_by(store, "orpi", "safti", together=False)
    row = f".rows [data-id='{other.property_id}']"
    with served(store) as address:
        page.go(address)
        page.wait_for("Safti", ".rows")
        put_together(store, one, other)
        page.click(f"{row} [aria-label^=Garder]")
        until(lambda: store.decisions.get(one.property_id), "never sorted")
        page.click(f"{row} [aria-label^=Annuler]")
        until(lambda: store.decisions.get(one.property_id) is None, "never taken back")
        assert complaints(page) == []


def test_an_old_page_leads_to_the_home_once_it_is_sorted(page, store):
    one, other = sold_by(store, "orpi", "safti", together=False)
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + f"bien?id={other.property_id}")
        put_together(store, one, other)
        page.tab_to("Garder")
        page.press("Enter")
        page.wait(f"location.search === '?id={one.property_id}'")
        page.wait_for("2 annonces pour ce bien")
        assert page.text(".choice").startswith("Gardé")


def test_a_note_written_on_an_old_page_goes_after_the_one_of_the_home(page, store):
    one, other = sold_by(store, "orpi", "safti", together=False)
    store.decisions.save(one.property_id, VISIT)
    with served(store) as address:
        old = address.partition("#")[0] + f"bien?id={other.property_id}"
        page.go(address)
        page.go(f"{old}#note")
        page.write("Toiture à revoir.")
        put_together(store, one, other)
        page.tab_to("Écarter")
        page.press("Enter")
        page.wait_for(SORTED_ALREADY, ".say [role=alert]")
        assert store.decisions.get(one.property_id) == VISIT
        both = replace(VISIT, note="Samedi, 10 h.\nToiture à revoir.")
        for _ in range(2):  # the same address again changes nothing more
            page.go(old)
            page.wait(f"location.search === '?id={one.property_id}'")
            page.wait_for("2 annonces pour ce bien")
            until(lambda: store.decisions.get(one.property_id) == both, "never sent")


def test_a_home_that_no_list_shows_any_more_is_not_said_to_be_sold(page, store):
    home = add_home(store, "perdue de vue")
    store.decisions.save(home, Decision(choice=Choice.TO_CONTACT, decided_at=START))
    month_after = START + timedelta(days=31)
    worked_daily(store, month_after)
    store.listings.lose_sight(month_after)
    with served(store) as address:
        base = address.partition("#")[0]
        page.go(address)
        page.go(base + "suivi")
        page.wait_for("pas revue depuis un mois")
        assert "plus disponible" not in page.text()
        page.go(base + f"bien?id={home}")
        page.wait_for("Scout ne l'a pas revue depuis")
        assert "son site n'est plus lu" in page.text()
        assert "plus en ligne" not in page.text()


def test_the_journal_counts_the_listings_of_homes_already_known(page, store):
    report = RunReport(found=12, new=3, joined=2)
    store.runs.finish(store.runs.start("sites", START), RunOutcome.DONE, report, START)
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "etat")
        page.wait_for("2 annonces d'un bien déjà connu")


def test_a_photo_fills_a_frame_of_almost_its_shape(page, filled):
    """Else it shows whole: nothing of a home is cut to look nice."""
    open_one(page, filled, "/bien")
    stage = "document.querySelector('.album img')"
    page.wait(f"{stage}?.naturalWidth")
    for height, fit in ((900, "cover"), (400, "contain"), (900, "cover")):
        page.size(1280, height)
        page.wait(f"getComputedStyle({stage}).objectFit === '{fit}'")


def test_a_photo_that_does_not_come_says_so_and_nothing_else(page, store):
    """The browser of the tests reaches no site. The drawing would lie under the words."""
    home = add_home(store, "seule")
    photos = {"external_id": "seule", "photos": ("https://agence.example/1.jpg",)}
    store.listings.save(a_listing(options=photos), START, whole_page=True)
    with served(store) as address:
        page.go(address)
        page.go(f"{address.partition('#')[0]}bien?id={home}")
        page.wait_for("Cette photo ne s'affiche pas.", ".album .photo")
        drawing = "document.querySelector('.album .drawing')"
        assert not page.run(f"{drawing}.checkVisibility({{ visibilityProperty: true }})")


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
        assert complaints(page) == []


def plain_count(page: Browser) -> int:
    """How many times the trap is read as it was typed, by a person."""
    return page.text().count(HOSTILE)


# --- A sentence, and the wishes ---------------------------------------------------

SENTENCE = "Maison à 15 km de Nantes, 350 000 € maximum, 400 m² de jardin si possible, au calme."
HOUSE = {"level": "required", "setting": {"values": ["house"]}}
UNDERSTOOD = {
    "criteria": {
        "kind": HOUSE,
        "radius": {"level": "required", "setting": {"center": "Nantes", "kilometers": 15}},
        "price": {"level": "required", "setting": {"maximum": 350_000}},
        "garden": {"level": "wished", "setting": {"minimum": 400}},
    },
    "wishes": ["au calme"],
    "unclear": [],
    "trips": [],
}

FILLED = "Le formulaire est rempli"
PRICE = r"document.querySelectorAll('#price .unit input')[1].value.replace(/\s/g, '')"
CHIPS = "[...document.querySelectorAll('#wishes li')].map((one) => one.innerText.trim())"
# Whether the browser asks before it leaves the page.
LEAVING_ASKS = "!dispatchEvent(new Event('beforeunload', { cancelable: true }))"

# What Claude answers waits for `release()`.
HELD = """{
    const answer = window.fetch;
    window.fetch = async (address, about) => {
        const told = await answer(address, about);
        if (address.endsWith("/understand")) await new Promise((go) => (window.release = go));
        return told;
    };
}"""


@pytest.fixture
def brain() -> FakeBrain:
    """What Claude says to the dashboard of ``served``: a test gives its ``answers``."""
    return FakeBrain()


def open_new_search(page: Browser, address: str) -> None:
    page.go(address)
    page.go(address.partition("#")[0] + "recherche?id=new")


def say_it(page: Browser, sentence: str = SENTENCE) -> None:
    """Writes it in place of the last one, and asks Claude."""
    page.run("document.querySelector('#sentence').select()")
    page.write(sentence, at_once=True)
    page.click(".sentence .button")


def test_a_sentence_becomes_a_search_without_a_mouse(page, store, brain):
    """Claude fills the form, and the user has the last word: nothing is saved before."""
    brain.answers = [UNDERSTOOD]
    with served(store, brain) as address:
        open_new_search(page, address)
        page.tab_to("Que cherchez-vous ?")
        page.write(SENTENCE)
        page.press("Tab")
        assert page.run("document.activeElement.innerText") == "Remplir le formulaire"
        page.press("Enter")
        page.wait_for(FILLED, ".sentence")
        assert page.text("#said") == FILLED
        assert page.run("document.activeElement.id") == "said"
        page.wait(f"{REACHED} === ''")  # the pill has come, and the title gives way
        assert [question["prompt"] for question in brain.asked] == [SENTENCE]
        assert page.run("document.querySelector('#garden').closest('details').open")
        assert page.run("document.querySelector('#energy_class').closest('details').open") is False
        assert page.run(CHIPS) == ["au calme"]
        assert page.text(".save").startswith("Votre recherche est prête.")
        assert len(store.searches.all()) == 1

        page.tab_to("Maison", most=1)
        page.tab_to("Maximum")
        page.run("document.activeElement.select()")
        page.write("365000")
        page.press("Enter")
        page.wait_for("C'est enregistré.", ".save")
        _, new = store.searches.all()
        assert (new.name, new.wishes) == ("Maison près de Nantes", ("au calme",))
        assert {one.key: one.level for one in new.criteria} == {
            "kind": Level.REQUIRED,
            "radius": Level.REQUIRED,
            "price": Level.REQUIRED,
            "garden": Level.WISHED,
        }
        assert new.get("radius").setting.kilometers == 15
        assert new.get("price").setting.maximum == 365_000, "the user has the last word"
        assert page.run("document.querySelector('.sentence')") is None, "from now on, by hand"
        assert complaints(page) == []


def test_a_saved_search_is_changed_by_hand_wishes_included(page, store):
    [search] = store.searches.all()
    store.searches.save(replace(search, wishes=("au calme", "lumineux")), START)
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "recherche")
        assert page.run(CHIPS) == ["au calme", "lumineux"]
        assert page.run("document.querySelector('.sentence')") is None
        assert not page.run(SAVES)


def test_a_file_brings_its_wishes_and_needs_no_sentence(page, store):
    [search] = store.searches.all()
    whole = json.dumps(replace(search, wishes=("au calme", "vue sur les champs")).to_plain())
    with served(store) as address:
        open_new_search(page, address)
        page.run(
            f"""{{
                const files = new DataTransfer();
                files.items.add(new File([{json.dumps(whole)}], "ma recherche.json"));
                const picker = document.querySelector("input[type=file]");
                picker.files = files.files;
                picker.dispatchEvent(new Event("change"));
            }}"""
        )
        page.wait_for("Voici « ma recherche.json ».")
        assert page.run(CHIPS) == ["au calme", "vue sur les champs"]
        assert page.run("document.querySelector('.sentence')") is None


def test_what_claude_left_aside_is_said_beside_the_sentence(page, store, brain):
    """The page shows no level for the kind: one that is only wished could not be mended. It is
    required from then on, which is not what they said."""
    house = {**HOUSE, "level": "wished"}
    towns = {"level": "required", "setting": {"towns": [{"name": "Saint-Denis"}]}}
    brain.answers = [
        {
            "criteria": {"kind": house, "cities": towns},
            "trips": [],
            "wishes": [],
            "unclear": ["avant juin"],
        }
    ]
    with served(store, brain) as address:
        open_new_search(page, address)
        say_it(page, "Si possible une maison, à Saint-Denis, avant juin")
        page.wait_for(f"{FILLED}, 3 points à revoir", ".sentence")
        lines = page.text(".sentence .reasons")
        assert "« Type de bien » : toujours obligatoire. Cochez aussi les autres" in lines
        assert "« Saint-Denis » : plusieurs communes possibles" in lines
        assert "« avant juin » : aucun critère ne correspond." in lines
        assert page.text(".save").startswith("Il manque un endroit et un prix maximum.")
        assert page.run("document.querySelector('#sentence').value").endswith("avant juin")


def test_a_sentence_that_asks_for_nothing_changes_nothing(page, store, brain):
    brain.answers = [{"criteria": {}, "trips": [], "wishes": [], "unclear": ["Quel temps fait-il"]}]
    with served(store, brain) as address:
        open_new_search(page, address)
        say_it(page, "Quel temps fait-il ?")
        page.wait_for("Claude n'a rien trouvé à remplir", ".sentence")
        assert "« Quel temps fait-il » : aucun critère ne correspond." in page.text(".sentence")
        assert page.run("document.activeElement.id") == "said"
        assert not page.run(SAVES)
        assert not page.run(LEAVING_ASKS), "there is nothing to lose"


def test_an_answer_with_nothing_in_it_leaves_the_user_where_they_are(page, store, brain):
    """They have gone on to the form: a title at the top must not take the keyboard away."""
    brain.answers = [{"criteria": {}, "trips": [], "wishes": [], "unclear": ["Quel temps fait-il"]}]
    with served(store, brain) as address:
        open_new_search(page, address)
        page.run(HELD)
        say_it(page, "Quel temps fait-il ?")
        page.wait("window.release")
        page.tab_to("Maximum")
        page.write("200000")
        page.run("release()")
        page.wait_for("Claude n'a rien trouvé à remplir dans votre phrase.", ".say [role=status]")
        assert page.run("document.activeElement.closest('fieldset').id") == "price"
        assert page.run(PRICE) == "200000"
        assert "« Quel temps fait-il » : aucun critère ne correspond." in page.text(".sentence")


def test_a_failure_keeps_the_sentence_and_says_why(page, store, brain):
    why = "Claude n'est pas connecté. Tapez « scout login » dans un terminal."
    brain.answers = [ClaudeSignedOutError(why), UNDERSTOOD]
    with served(store, brain) as address:
        open_new_search(page, address)
        say_it(page)
        page.wait_for(why, ".sentence .notice.alert")
        assert page.run("document.querySelector('#sentence').value") == SENTENCE
        assert not page.run("document.querySelector('#sentence').readOnly")
        assert page.text(".sentence [role=status]") == ""
        assert not page.run(SAVES)
        assert page.run(LEAVING_ASKS), "who goes to see what is wrong would lose the sentence"
        page.tab_to("Réessayer")
        page.press("Enter")
        page.wait_for(FILLED, ".sentence")
        assert page.text(".sentence .notice.alert") == ""
        assert [question["prompt"] for question in brain.asked] == [SENTENCE] * 2


def test_without_claude_the_form_is_filled_by_hand(page, store, brain):
    """The answer may come late: it must not take away who has gone on to the form."""
    why = (
        "Votre consommation Claude a atteint la limite fixée pour Scout, qui vous laisse le reste."
        " Remplissez le formulaire vous-même, ou réessayez après la remise à zéro."
    )
    brain.answers = [BudgetReachedError("Scout est en pause.")]
    with served(store, brain) as address:
        open_new_search(page, address)
        page.run(HELD)
        say_it(page)
        page.wait("window.release")
        page.tab_to("Maison")
        page.press(" ")
        page.run("release()")
        page.wait_for(why, ".say [role=alert]")
        assert page.run("document.activeElement.closest('fieldset').id") == "kind"
        page.tab_to("Ajouter une ville")
        page.write("Nantes", at_once=True)
        page.wait("document.querySelector('#cities [aria-expanded=true]')")
        page.press("Enter")
        page.tab_to("Maximum")
        page.write("365000")
        page.press("Enter")
        page.wait_for("C'est enregistré.", ".save")
        _, new = store.searches.all()
        assert (new.name, new.get("price").setting.maximum) == ("Maison à Nantes", 365_000)


def test_an_answer_that_comes_after_the_save_changes_nothing(page, store, brain):
    brain.answers = [UNDERSTOOD]
    with served(store, brain) as address:
        open_new_search(page, address)
        page.run(HELD)
        say_it(page)
        page.wait("window.release")
        page.click("#kind label")
        page.run("document.querySelector('#cities input').focus()")
        page.write("Rennes", at_once=True)
        page.wait("document.querySelector('#cities [aria-expanded=true]')")
        page.press("Enter")
        page.tab_to("Maximum")
        page.write("200000")
        page.press("Enter")
        page.wait_for("C'est enregistré.", ".save")
        page.run("release()")
        page.run("new Promise((go) => setTimeout(go, 200))")
        assert page.run(PRICE) == "200000"
        assert page.run("document.querySelector('.sentence, dialog')") is None
        assert complaints(page) == []


def test_the_page_is_not_stuck_while_claude_reads(page, store, brain):
    """One question for a double click, and what is typed meanwhile is not lost in silence."""
    brain.answers = [UNDERSTOOD]
    with served(store, brain) as address:
        open_new_search(page, address)
        page.run(HELD)
        page.run("document.querySelector('#sentence').focus()")
        page.write(SENTENCE, at_once=True)
        page.click(".sentence .button", times=2)
        page.wait("window.release")
        told = "Claude lit votre phrase. Comptez quelques secondes, une minute au plus."
        assert page.text(".sentence [role=status]").startswith(told)
        assert page.run("document.querySelector('#sentence').readOnly")
        assert page.run(LEAVING_ASKS)
        page.tab_to("Maximum")
        page.write("200000")
        page.run("release()")
        page.wait_for("Ce que vous y avez mis sera perdu.", "dialog")
        page.press("Escape")
        page.wait("!document.querySelector('#sentence').readOnly")
        page.wait_for("Le formulaire n'a pas changé", ".say [role=status]")
        assert page.text(".sentence [role=status]") == ""
        assert page.run(PRICE) == "200000"
        assert page.run("document.activeElement.closest('fieldset').id") == "price"
        assert len(brain.asked) == 1
        page.run("document.activeElement.select()")
        page.press("Backspace")
        assert page.run(LEAVING_ASKS), "the sentence is still there, and was of no use"


def test_what_the_user_has_filled_is_not_replaced_without_asking(page, store, brain):
    brain.answers = [UNDERSTOOD, {**UNDERSTOOD, "wishes": ["lumineux"]}]
    with served(store, brain) as address:
        open_new_search(page, address)
        page.tab_to("Maximum")
        page.write("200000")
        say_it(page)
        page.wait_for("Remplacer votre saisie ?", "dialog")
        page.press("Enter")  # « Annuler »: the answer that loses nothing
        page.wait("!document.querySelector('dialog')")
        assert page.run(PRICE) == "200000"
        assert brain.asked == [], "Claude was asked for nothing"

        page.click(".sentence .button")
        page.click("dialog .danger")
        page.wait_for(FILLED, ".sentence")
        assert page.run(PRICE) == "350000"

        # Another way to say it. In the form, there is nothing of the user to lose.
        say_it(page, SENTENCE.replace("au calme", "lumineux"))
        page.wait(f"{CHIPS}.join() === 'lumineux'")
        assert page.run("document.querySelector('dialog')") is None
        assert len(brain.asked) == 2


def test_a_sentence_that_claude_never_read_is_not_forgotten(page, store, brain):
    brain.answers = [UNDERSTOOD]
    with served(store, brain) as address:
        open_new_search(page, address)
        say_it(page)
        page.wait_for(FILLED, ".sentence")
        page.run("document.querySelector('#sentence').focus()")
        page.write(" Pas de vis-à-vis.")
        page.click(".save [type=submit]")
        page.wait_for("1 chose à corriger")
        assert page.text("#sentence-error").startswith("Claude n'a pas lu cette phrase.")
        assert len(store.searches.all()) == 1
        page.press("Tab", "Enter")
        assert page.run("document.activeElement.id") == "sentence"
        page.run("document.activeElement.select()")
        page.press("Backspace")
        assert page.text("#sentence-error") == ""
        page.click(".save [type=submit]")
        page.wait_for("C'est enregistré.", ".save")
        assert len(store.searches.all()) == 2


@pytest.mark.parametrize(
    ("typed", "why"),
    [
        ("  ", "Écrivez d'abord ce que vous cherchez."),
        (
            "maison " * 150 + "au calme",
            "Votre texte fait 1 058 caractères. Claude en lit 1 000 au plus : raccourcissez-le.",
        ),
    ],
    ids=["empty", "too long"],
)
def test_a_sentence_that_can_not_be_read_is_not_sent(page, store, brain, typed, why):
    with served(store, brain) as address:
        open_new_search(page, address)
        say_it(page, typed)
        page.wait_for(why, "#sentence-error")
        assert page.run("document.activeElement.id") == "sentence"
        assert page.run("document.activeElement.ariaInvalid") == "true"
        assert page.run("document.activeElement.value") == typed, "nothing was cut"
        assert brain.asked == []
        page.go(address.partition("#")[0])
        assert page.asked == (["beforeunload"] if typed.strip() else []), "it is lost in silence"


def test_wishes_are_added_and_removed_without_a_mouse(page, store):
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "recherche")
        page.tab_to("Ajouter un souhait")
        page.write("Au calme, 2,5 m sous plafond")
        page.wait_for("1 changement à enregistrer : Souhaits.", ".save")
        page.press("Enter")
        assert page.run(CHIPS) == ["Au calme", "2,5 m sous plafond"]
        assert page.run("document.activeElement.id") == "wish"
        page.write("au calme")
        page.press("Enter")
        page.wait_for("« au calme » est déjà dans la liste.", ".say [role=status]")
        page.write("pas de lotissement")
        page.press("Tab", "Enter")
        assert page.run(CHIPS) == ["Au calme", "2,5 m sous plafond", "pas de lotissement"]

        page.tab_to("Retirer Au calme")
        page.press("Enter")
        assert page.run("document.activeElement.ariaLabel") == "Retirer 2,5 m sous plafond"
        page.press("Enter", "Enter")
        assert page.run("document.activeElement.id") == "wish", "there is nothing left to remove"
        page.wait(f"!{SAVES}")

        # Who types one and goes on believes that it is done.
        page.write("lumineux")
        page.run("document.querySelector('#name').focus()")
        page.press("Enter")
        page.wait_for("C'est enregistré.", ".save")
        assert store.searches.all()[0].wishes == ("lumineux",)
        assert page.run(CHIPS) == ["lumineux"]
        assert complaints(page) == []


def test_a_search_holds_twenty_wishes_and_no_more(page, store):
    [search] = store.searches.all()
    held = tuple(f"souhait {number}" for number in range(1, 21))
    store.searches.save(replace(search, wishes=held), START)
    with served(store) as address:
        page.go(address)
        page.go(address.partition("#")[0] + "recherche")
        page.run("document.querySelector('#wish').focus()")
        page.write("un de trop")
        page.press("Enter")
        no_room = "20 souhaits au plus. Retirez-en un, ou effacez ce texte."
        assert page.text("#wish-error") == no_room
        assert page.text("body > .hidden-text[role=status]") == no_room, "only seen"
        assert page.run("document.querySelector('#wish').value") == "un de trop"
        page.click(".save [type=submit]")
        page.wait_for(f"« Souhaits » : {no_room}")
        assert store.searches.all()[0].wishes == held
        page.press("Tab", "Enter")
        assert page.run("document.activeElement.id") == "wish"

        page.click("#wishes li button")
        assert page.text("#wish-error") == ""
        page.click(".save [type=submit]")
        page.wait_for("C'est enregistré.", ".save")
        assert store.searches.all()[0].wishes == (*held[1:], "un de trop")


@pytest.mark.parametrize("width", [320, 1280])
def test_nothing_that_the_user_or_claude_writes_is_too_wide(page, store, brain, width):
    """In letters much wider than ours, as where a browser refuses those of a site."""
    wishes = ["w" * 300, *(f"un souhait, le n° {number}" for number in range(19))]
    brain.answers = [
        {
            "criteria": {"kind": HOUSE},
            "trips": [],
            "wishes": wishes,
            "unclear": ["m" * 110, "avant juin"],
        }
    ]
    page.size(width)
    with served(store, brain) as address:
        open_new_search(page, address)
        page.run("""document.documentElement.style.fontFamily = 'Verdana, "DejaVu Sans"'""")
        say_it(page)
        page.wait_for(f"{FILLED}, 2 points à revoir", ".sentence")
        assert page.run("document.querySelectorAll('#wishes li').length") == 20
        beyond = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        assert page.run(beyond) == 0
        # The way out of a very long wish is still whole, and inside.
        assert page.run("""(() => {
            const wish = document.querySelector("#wishes li").getBoundingClientRect();
            const way = document.querySelector("#wishes li button").getBoundingClientRect();
            return way.width >= 24 && way.right <= wish.right && way.left > wish.left;
        })()""")


def test_the_demonstration_understands_a_simple_sentence(page):
    with demonstration(blank=True) as (address, _):
        page.go(address)
        page.tab_to("Commencer")
        page.press("Enter")
        page.wait_for("Bienvenue")
        page.tab_to("Décrire ma recherche")
        page.press("Enter")
        page.wait_for("Que cherchez-vous ?")
        page.tab_to("Que cherchez-vous ?")
        page.write("Maison à 15 km de Nantes, 390 000 € maximum, au calme.", at_once=True)
        page.press("Tab", "Enter")
        page.wait_for(FILLED, ".sentence")
        assert page.run(PRICE) == "390000"
        page.tab_to("Maximum")
        page.press("Enter")
        page.wait_for("C'est noté", ".save")
        assert complaints(page) == []


# --- The extension -------------------------------------------------------------------------

PAIR = """new Promise((resolve) => {
    document.addEventListener("scout-paired", ({ detail }) => resolve(detail), { once: true });
    document.dispatchEvent(new CustomEvent("scout-pair", { detail: %s }));
})"""


def test_a_page_gives_an_extension_the_right_to_send(page, store):
    """What the extension does in the page that the user clicks it on: two texts, no key."""

    def ask(**wanted):
        told = page.run(PAIR % json.dumps(json.dumps(wanted)))
        assert isinstance(told, str), "an extension can't read an object of the page"
        return json.loads(told)

    with served(store) as address:
        page.go(address)
        itself = "0b8f3c1e-5a47-4d0e-9c1d-2f6a7b8c9d0e"
        first = ask(name="Chrome sur Mac", extension=itself)
        assert store.browsers.holds(first["token"]) == first["id"]
        second = ask(name="Chrome sur Mac", extension=itself)
        assert [one.id for one in store.browsers.all()] == [second["id"]]
        assert store.browsers.holds(first["token"]) is None
        assert complaints(page) == []
        assert list(ask(name="", extension=itself)) == ["problem"]
