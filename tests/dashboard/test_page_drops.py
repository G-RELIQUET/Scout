"""« Baisses de prix », its count in the menu, and « Pour négocier » on the page of a home."""

import time
from datetime import timedelta

import pytest

from scout.core.decision import Choice, Decision, Refusal
from scout.core.home import lowered as fallen
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.verdict import Outcome, Verdict
from tests.browser import plain
from tests.dashboard.pages import served, until
from tests.fakes import START, a_listing

DAY = timedelta(days=1)
HOUSE = {"living_area": 112, "land_area": 812, "city": "Nantes"}
COUNT = "document.querySelector('.top .fresh').textContent"
MARKS = "[...document.querySelectorAll('.marks li')].map((one) => one.textContent)"
FITS = """[document.documentElement, document.querySelector('.top nav')]
    .every((one) => one.scrollWidth <= one.clientWidth)"""


def put(store, name: str, price: int, at=START) -> int:
    """A home that the search keeps, or its new price."""
    draft = a_listing(
        options={"external_id": name, "title": f"Maison {name}"}, price=price, **HOUSE
    )
    home = store.listings.save(draft, at, whole_page=True).listing.property_id
    [search] = store.searches.all()
    store.matches.save(search.id, {home: Verdict(Outcome.KEPT, ())}, at)
    listings = store.board.estate(home).listings
    store.drops.note({tuple(one.id for one in listings): fallen(listings)}, at)
    return home


@pytest.fixture
def lowered(store) -> int:
    put(store, "du lac", 320_000, START - 74 * DAY)
    return put(store, "du lac", 299_000)


@pytest.fixture
def pair(store) -> tuple[int, int]:
    """One that is gone, and one that came later for less, and that looks like it."""
    was = put(store, "d'avant", 320_000, START - 30 * DAY)
    store.listings.close(store.board.estate(was).listings[0].id, START - 10 * DAY)
    back = put(store, "d'après", 299_000)
    one, other = (store.board.estate(home).listings[0] for home in (was, back))
    unsure = Comparison(Likeness.UNSURE, ("même terrain de 812 m²",), 0.4)
    store.homes.settle(one, other, unsure, Judge.RULES, START)
    return was, back


@pytest.fixture
def open_at(page, store):
    """A page of Scout on this database. Then: no complaint of the browser."""
    with served(store) as address:
        page.go(address)

        def go(path: str, words: str) -> None:
            page.go(address.split("/#")[0] + path)
            page.wait_for(words)

        yield go
        assert [one for one in page.said if "data.geopf.fr" not in one] == []
        page.leave()


def test_a_home_that_costs_less_is_news_until_it_is_seen(page, store, open_at, lowered):
    open_at("/suivi", "Suivi")
    page.wait(f"{COUNT} === '1 nouvelle'")
    page.click(".top a[href='/baisses']")
    page.wait_for("Au lieu de 320 000 €, soit −6,6 %")
    assert plain(" | ".join(page.run(MARKS))) == "Nouvelle baisse | En vente depuis 74 jours"
    page.wait(f"{COUNT} === ''")
    assert store.drops.news() == 0
    open_at("/baisses", "Au lieu de 320 000 €")
    assert plain(" | ".join(page.run(MARKS))) == "En vente depuis 74 jours"


def test_a_page_opened_behind_another_has_shown_nothing(page, store, open_at, lowered):
    hidden = "Object.defineProperty(document, 'hidden', {get: () => !window.shown})"
    script = page.ask("Page.addScriptToEvaluateOnNewDocument", source=hidden)["identifier"]
    try:
        open_at("/baisses", "Maison du lac")
        time.sleep(0.5)
        assert store.drops.news() == 1
        page.run(
            "void (window.shown = true, document.dispatchEvent(new Event('visibilitychange')))"
        )
        until(lambda: store.drops.news() == 0, "it is on the screen now")
    finally:
        page.ask("Page.removeScriptToEvaluateOnNewDocument", identifier=script)


def test_what_goes_down_meanwhile_is_told_without_moving_the_list(page, store, open_at, lowered):
    open_at("/baisses", "Maison du lac")
    page.wait(f"{COUNT} === ''")
    put(store, "du port", 410_000, START - 5 * DAY)
    put(store, "du port", 395_000)
    page.wait_for("Une nouvelle baisse de prix.")
    assert "du port" not in page.text("ol.rows")
    page.tab_to("L'afficher")
    page.press("Enter")
    page.wait_for("Maison du port", "ol.rows")


def test_an_answer_that_comes_late_is_no_news(page, store, open_at, lowered):
    """The top bar asked how Scout is doing before this page has shown its drops, and hears of it
    after: the list went down for a drop that was already in it."""
    source = """{
      const { fetch } = window, held = new Promise((go) => { window.release = go; });
      let first = true;
      window.fetch = async (path, about) => {
        const late = first && path === "/api/status";
        if (late) first = false;
        const answer = await fetch(path, about);
        if (late) await held;
        return answer;
      };
    }"""
    script = page.ask("Page.addScriptToEvaluateOnNewDocument", source=source)["identifier"]
    try:
        open_at("/baisses", "Maison du lac")
        page.wait_for("En marche", ".state")  # a later question, once the drop was seen
        assert store.drops.news() == 0
        page.run("window.release()")
        time.sleep(0.5)
        assert "nouvelle baisse" not in page.text()
        assert page.run(COUNT) == ""
    finally:
        page.ask("Page.removeScriptToEvaluateOnNewDocument", identifier=script)


def test_nothing_went_down_yet(page, open_at):
    open_at("/baisses", "Aucune baisse de prix pour l'instant")
    assert page.run("document.querySelector('.maybe')") is None


def test_the_user_says_that_it_is_the_same_home(page, store, open_at, pair):
    open_at("/baisses", "Peut-être le même bien")
    assert "21 000 € de moins, soit −6,6 % si c'est le même bien." in page.text(".doubt")
    page.tab_to("C'est le même bien")
    page.press("Enter")
    page.wait_for("Réunis : une seule fiche, avec tous ses prix.")
    assert page.run("document.activeElement.textContent").strip().startswith("Réunis")
    page.click(".doubt a")
    page.wait_for("Remis en vente pour 21 000 € de moins")
    assert len(store.board.estate(pair[1]).listings) == 2
    open_at("/baisses", "Au lieu de 320 000 €")
    assert "Remis en vente" in plain(" ".join(page.run(MARKS)))
    assert page.run("document.querySelector('.maybe')") is None


def test_the_user_says_that_they_are_two_homes(page, store, open_at, pair):
    open_at("/baisses", "Peut-être le même bien")
    page.click(".doubt button:not(.main)")
    page.wait_for("Ce sont deux biens. Scout ne vous le redemandera pas.")
    assert not store.drops.maybe_back()
    open_at("/baisses", "Aucune baisse de prix pour l'instant")
    assert page.run("document.querySelector('.maybe')") is None


def test_an_answer_that_did_not_arrive_can_be_given_again(page, store, open_at, pair):
    open_at("/baisses", "Peut-être le même bien")
    page.run("void (window.kept = fetch, window.fetch = () => Promise.reject(new TypeError()))")
    page.click(".doubt button.main")
    page.wait("document.querySelector('.doubt [role=alert], .doubt .notice, .say')")
    page.run("void (window.fetch = window.kept)")
    page.click(".doubt button.main")
    page.wait_for("Réunis : une seule fiche")


def test_what_helps_to_negotiate_is_on_the_page_of_the_home(page, store, open_at, lowered):
    open_at(f"/bien?id={lowered}", "Pour négocier")
    told = page.text(".bargain")
    assert "21 000 € de moins que son prix le plus haut, soit −6,6 %" in told
    assert "Premier prix vu par Scout" in told
    assert "Prix baissé de 21 000 € (−6,6 %)" in told
    assert "Ce sont des repères : ils ne disent pas ce que le vendeur acceptera." in told


def test_a_home_that_has_just_come_has_nothing_to_negotiate(page, store, open_at):
    home = put(store, "du bourg", 250_000)
    open_at(f"/bien?id={home}", "Maison du bourg")
    assert page.run("document.querySelector('.bargain')") is None


def test_one_comes_back_from_a_home_to_the_drops(page, store, open_at, lowered):
    open_at("/baisses", "Maison du lac")
    page.click("ol.rows a[href^='/bien']")
    page.wait_for("Pour négocier")
    page.click("a.back")
    page.wait("location.pathname === '/baisses'")
    page.wait_for("Maison du lac")


def test_one_comes_back_from_a_doubt_to_the_drops(page, open_at, pair):
    open_at("/baisses", "Peut-être le même bien")
    page.click(".doubt a[href^='/bien']")
    page.wait("location.pathname === '/bien'")
    page.wait_for("Retour aux baisses de prix", "a.back")
    page.click("a.back")
    page.wait_for("Peut-être le même bien")


def test_a_home_that_is_still_too_dear_leaves_until_it_costs_less(page, store, open_at, lowered):
    refused = Decision(
        choice=Choice.DISCARDED,
        decided_at=START - 60 * DAY,
        reason=Refusal.PRICE,
        note="Beau jardin",
    )
    store.decisions.save(lowered, refused)
    open_at("/baisses", "Vous l'aviez trouvé trop cher")
    page.tab_to("Toujours trop cher")
    page.press("Enter")
    page.wait_for("C'est noté. Scout vous le remontrera s'il baisse encore.")
    assert plain(page.run("document.activeElement.textContent")).startswith("C'est noté")
    assert store.decisions.get(lowered).note == "Beau jardin"
    open_at("/baisses", "Aucune baisse de prix pour l'instant")
    put(store, "du lac", 285_000, START + DAY)
    open_at("/baisses", "Maison du lac")


def test_the_six_pages_and_the_count_fit_every_window(page, store, open_at):
    for number in range(12):
        put(store, f"n° {number}", 320_000, START - 9 * DAY)
        put(store, f"n° {number}", 299_000)
    open_at("/suivi", "Suivi")
    page.wait(f"{COUNT} === '12 nouvelles'")
    wide = {}
    for width in (
        320,
        367,
        368,
        375,
        399,
        400,
        414,
        447,
        448,
        512,
        600,
        608,
        703,
        863,
        864,
        959,
        960,
        1023,
        1280,
    ):
        page.size(width)
        wide[width] = page.run(FITS)
    assert all(wide.values()), wide
    page.size(320)
    assert page.run("document.querySelector('.top a[href=\"/recherche\"]').textContent") == (
        "Ma recherche"
    )


def test_the_rest_comes_when_asked(page, store, open_at):
    for number in range(32):
        put(store, f"n° {number}", 320_000, START - 9 * DAY)
        put(store, f"n° {number}", 299_000)
    open_at("/baisses", "Voir la suite")
    assert page.run("document.querySelectorAll('ol.rows > li').length") == 30
    until(lambda: store.drops.news() == 2, "those below « Voir la suite » are still news")
    page.tab_to("Voir la suite", most=200)
    page.press("Enter")
    page.wait("document.querySelectorAll('ol.rows > li').length === 32")
    until(lambda: store.drops.news() == 0, "all were seen")
    time.sleep(0.1)
