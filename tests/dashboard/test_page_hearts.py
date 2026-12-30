"""The heart on a photo, and the steps that it goes with, on every page that shows a home."""

import time
from datetime import timedelta

import pytest

from scout.core.decision import Choice, Decision, Refusal
from scout.core.errors import StoreError
from scout.core.home import lowered as fallen
from scout.core.pairs import Comparison, Judge, Likeness
from scout.store.database import Database
from tests.browser import plain
from tests.dashboard.pages import add_home, served, until
from tests.fakes import START, a_listing

HEART = ".rows .heart"
ALBUM = ".album .heart"
CHANGE_STEP = """{
    const steps = document.querySelector("main select");
    steps.value = "visited";
    steps.dispatchEvent(new Event("change"));
}"""
LISTEN = """(() => {
    window.told = 0;
    new BroadcastChannel("scout").addEventListener("message", () => (window.told += 1));
})()"""
"""Counts what this tab tells the others. Closed before, it may not have told them yet."""
TABS = "[...document.querySelectorAll('.tabs a')].map((one) => one.textContent).join(' | ')"


@pytest.fixture
def base(page, store):
    """The address of the dashboard. Then: no complaint of the browser."""
    with served(store) as address:
        page.go(address)
        yield address.partition("#")[0]
        assert [one for one in page.said if "data.geopf.fr" not in one] == []
        page.leave()


@pytest.fixture
def keep(store):
    def kept(name: str, choice: Choice = Choice.TO_CONTACT, hours: int = 0, **rest) -> int:
        home = add_home(store, name, hours=hours)
        store.decisions.save(home, Decision(choice=choice, decided_at=START, **rest))
        return home

    return kept


def costs_less(store, home: int, name: str) -> None:
    known = {"external_id": name, "title": f"Maison {name}"}
    for price, at in ((320_000, START - timedelta(days=5)), (299_000, START)):
        store.listings.save(a_listing(options=known, price=price), at, whole_page=True)
    listings = store.board.estate(home).listings
    store.drops.note({tuple(one.id for one in listings): fallen(listings)}, START)


def is_on(page, selector: str = HEART) -> bool:
    return page.run(f"document.querySelector('{selector}').ariaPressed") == "true"


def wait_on(page, on: bool, selector: str = HEART) -> None:
    page.wait(f"document.querySelector('{selector}').ariaPressed === '{str(on).lower()}'")


def settled(store, home: int, choice: Choice | None, loved: bool = False) -> None:
    """The server has it, and nothing takes it back."""

    def is_so() -> bool:
        decision = store.decisions.get(home)
        return (decision and (decision.choice, decision.loved)) == (choice and (choice, loved))

    until(is_so, f"never {choice}, loved: {loved}")
    time.sleep(0.2)
    assert is_so(), "it was taken back"


def test_a_heart_keeps_a_home_still_to_sort(page, store, base):
    home = add_home(store, "aimée")
    page.go(base)
    page.wait_for("Maison aimée")
    assert not is_on(page)
    page.click(HEART, times=2)  # the second click falls on the card that takes its place
    settled(store, home, Choice.TO_CONTACT, loved=True)
    page.wait_for("Gardé", ".sorted")
    assert is_on(page)
    page.click(HEART)  # still kept
    settled(store, home, Choice.TO_CONTACT)
    page.click(HEART)
    settled(store, home, Choice.TO_CONTACT, loved=True)
    page.click(".sorted .actions button")
    settled(store, home, None)
    page.wait_for("Garder")
    assert not is_on(page)


def test_a_heart_by_the_keyboard(page, store, base):
    first, second = add_home(store, "n° 1"), add_home(store, "n° 2")
    page.go(base)
    page.tab_to("Garder : Maison n° 2")
    page.press("c")
    settled(store, second, Choice.TO_CONTACT, loved=True)
    page.wait("document.activeElement.ariaLabel.startsWith('Maison n° 1')")  # the next one
    page.press("k", "c")
    settled(store, second, Choice.TO_CONTACT)
    assert store.decisions.get(first) is None
    page.press("z")
    settled(store, second, None)


def test_a_home_set_aside_in_the_list_has_no_heart(page, store, base):
    home = add_home(store, "écartée")
    page.go(base)
    page.click(".rows .keep + button")
    settled(store, home, Choice.DISCARDED)
    assert page.run(f"document.querySelector('{HEART}')") is None
    page.go(base + "suivi?choice=discarded")
    page.wait_for("Maison écartée")
    assert page.run(f"document.querySelector('{HEART}')") is None
    page.go(base + f"bien?id={home}")
    page.wait_for("Écarté. Pourquoi ?")
    assert not page.run(f"document.querySelector('{ALBUM}').checkVisibility()")
    page.click(".choice .keep")
    page.wait(f"document.querySelector('{ALBUM}').checkVisibility()")
    settled(store, home, Choice.TO_CONTACT)


def test_the_hearts_have_their_own_list(page, store, base, keep):
    loved = keep("aimée", Choice.OFFER_MADE, loved=True)
    keep("à voir", Choice.TO_VISIT)
    page.go(base + "suivi")
    page.wait_for("Maison aimée")
    assert plain(page.run(TABS)) == (
        "Tous 2 | Coups de cœur 1 | À contacter 0 | À visiter 1 | Visite prévue 0 | Visité 0"
        " | Offre faite 1 | Sans suite 0"
    )
    page.click(".tabs a[href='/suivi?choice=loved']")
    page.wait("location.search === '?choice=loved'")
    page.wait_for("Maison aimée")
    assert "Maison à voir" not in page.text()
    page.click(HEART)
    page.wait_for("Retiré de vos coups de cœur")
    settled(store, loved, Choice.OFFER_MADE)
    page.wait_for("Coups de cœur 0", ".tabs")
    assert "Maison aimée" in page.text()  # until the page is drawn again
    page.click(HEART)
    page.wait_for("Dans vos coups de cœur")
    page.wait_for("Coups de cœur 1", ".tabs")
    page.click(HEART)
    settled(store, loved, Choice.OFFER_MADE)
    page.go(base + "suivi?choice=loved")
    page.wait_for("Aucun coup de cœur")


def test_a_home_put_back_then_kept_again_finds_its_heart(page, store, base, keep):
    home = keep("hésitante", Choice.VISITED, loved=True, note="Belle vue.")
    page.go(base + "suivi")
    page.click(".rows .actions button")
    page.wait_for("De retour dans Nouvelles")
    settled(store, home, None)
    assert not page.run(f"document.querySelector('{HEART}').checkVisibility()")
    page.wait_for("Coups de cœur 0", ".tabs")
    page.click(".rows .actions button")
    settled(store, home, Choice.VISITED, loved=True)
    assert store.decisions.get(home).note == "Belle vue."
    page.wait_for("Coups de cœur 1", ".tabs")


@pytest.mark.parametrize("leaves", [False, True])
@pytest.mark.parametrize("place", ["suivi", "bien?id={home}"])
def test_a_step_and_a_heart_do_not_take_back_each_other(
    page, store, base, keep, tmp_path, place, leaves
):
    """The loop is writing: the second click comes before the answer to the first."""
    home = keep("pressée")
    page.go(base + place.format(home=home))
    heart = ALBUM if "bien" in place else HEART
    page.wait(f"document.querySelector('{heart}')")
    with Database(tmp_path / "scout.db").write():
        page.run(CHANGE_STEP)
        page.click(heart)
        assert is_on(page, heart)  # shown at once
        if leaves:
            page.click(".top a[href='/etat']")
            page.wait("location.pathname === '/etat'")
        else:
            time.sleep(0.3)
    settled(store, home, Choice.VISITED, loved=True)


@pytest.mark.parametrize("place", ["suivi", "bien?id={home}"])
def test_a_new_step_keeps_the_heart(page, store, base, keep, place):
    home = keep("fidèle", loved=True)
    page.go(base + place.format(home=home))
    page.wait("document.querySelector('main select')")
    page.run(CHANGE_STEP)
    settled(store, home, Choice.VISITED, loved=True)
    wait_on(page, True, ALBUM if "bien" in place else HEART)


def test_a_heart_in_the_list_keeps_the_step_given_elsewhere(page, store, base):
    home = add_home(store, "suivie de près")
    page.go(base)
    page.click(HEART)
    settled(store, home, Choice.TO_CONTACT, loved=True)
    with page.another_tab():
        page.go(base + f"bien?id={home}")
        page.wait("document.querySelector('main select')")
        page.run(CHANGE_STEP)
        settled(store, home, Choice.VISITED, loved=True)
        page.click(ALBUM)
        page.wait_for("Retiré de vos coups de cœur")
    wait_on(page, False)
    page.click(HEART)
    settled(store, home, Choice.VISITED, loved=True)


def test_a_heart_that_was_not_saved_goes_out(page, store, base, keep):
    home, save = keep("fragile"), store.decisions.save

    def broken(*given):
        raise StoreError("Le disque est plein.")

    for place, heart in (("suivi", HEART), (f"bien?id={home}", ALBUM)):
        page.go(base + place)
        page.wait(f"document.querySelector('{heart}')")
        store.decisions.save = broken
        page.click(heart)
        page.wait_for("Le disque est plein.", "body")
        wait_on(page, False, heart)
        store.decisions.save = save
        page.click(heart)
        settled(store, home, Choice.TO_CONTACT, loved=True)
        wait_on(page, True, heart)
        page.click(heart)
        settled(store, home, Choice.TO_CONTACT)
    page.said.clear()  # the browser notes each answer that is a failure


def test_every_tab_knows_the_heart(page, store, base, keep):
    home = keep("partagée", Choice.VISITED)
    page.go(base + "suivi")
    page.wait_for("Coups de cœur 0", ".tabs")
    with page.another_tab():
        page.go(base + f"bien?id={home}")
        page.click(ALBUM)
        page.wait_for("Dans vos coups de cœur")  # the other tabs have been told
        settled(store, home, Choice.VISITED, loved=True)
    wait_on(page, True)
    page.wait_for("Coups de cœur 1", ".tabs")
    page.go(base + "suivi?choice=loved")
    page.wait_for("Maison partagée")
    with page.another_tab():
        page.go(base + f"bien?id={home}")
        page.wait(f"document.querySelector('{ALBUM}').ariaPressed === 'true'")
        page.click(ALBUM)
        page.wait_for("Retiré de vos coups de cœur")
        settled(store, home, Choice.VISITED)
    page.wait_for("Aucun coup de cœur")  # it has left this list, by itself


def test_a_note_written_first_goes_with_the_heart(page, store, base):
    home = add_home(store, "notée")
    page.go(base + f"bien?id={home}#note")
    page.write("Appeler demain.")
    page.click(ALBUM)
    settled(store, home, Choice.TO_CONTACT, loved=True)
    assert store.decisions.get(home).note == "Appeler demain."
    page.wait_for("Gardé", ".choice")


@pytest.mark.parametrize("step", [None, Choice.VISITED])
def test_a_heart_on_a_home_that_costs_less(page, store, base, keep, step):
    """It keeps the home, and changes nothing else of one that is kept."""
    home = keep("du lac", step, hours=-200) if step else add_home(store, "du lac", hours=-200)
    costs_less(store, home, "du lac")
    page.go(base + "baisses")
    page.wait_for("Maison du lac")
    page.click(HEART)
    settled(store, home, step or Choice.TO_CONTACT, loved=True)
    page.wait_for(f"Suivi : {'visité' if step else 'à contacter'}")
    page.click(HEART)
    settled(store, home, step or Choice.TO_CONTACT)


def test_a_home_found_too_dear_has_no_heart(page, store, base):
    """It comes back because it costs less, and is still discarded."""
    home = add_home(store, "trop chère", hours=-200)
    on_that_day = START - timedelta(days=4)
    store.decisions.save(
        home, Decision(choice=Choice.DISCARDED, reason=Refusal.PRICE, decided_at=on_that_day)
    )
    costs_less(store, home, "trop chère")
    page.go(base + "baisses")
    page.wait_for("Maison trop chère")
    page.wait_for("trouvé trop cher", ".rows")
    assert page.run(f"document.querySelector('{HEART}')") is None


# --- Two tabs, two clicks, and a page that is left ---


@pytest.fixture
def lake(store):
    """A home still to sort, that costs less than before."""
    home = add_home(store, "du lac", hours=-200)
    costs_less(store, home, "du lac")
    return home


def on_the_drops(page, base) -> None:
    page.go(base + "baisses")
    page.wait_for("Maison du lac")


def test_the_drops_hear_of_the_step_given_in_another_tab(page, store, base, lake):
    on_the_drops(page, base)
    with page.another_tab():
        page.go(base + f"bien?id={lake}")
        page.click(ALBUM)
        settled(store, lake, Choice.TO_CONTACT, loved=True)
        page.wait("document.querySelector('main select')")
        page.wait_for("Dans vos coups de cœur")
        page.run(LISTEN)
        page.run(CHANGE_STEP)
        page.wait("window.told")
        settled(store, lake, Choice.VISITED, loved=True)
    wait_on(page, True)
    page.wait_for("Suivi : visité")
    page.click(HEART)
    settled(store, lake, Choice.VISITED)


def test_the_drops_let_go_of_a_home_set_aside_in_another_tab(page, store, base, lake):
    """Its heart would keep it again, and forget why it was discarded."""
    on_the_drops(page, base)
    with page.another_tab():
        page.go(base + f"bien?id={lake}")
        page.run(LISTEN)
        page.click(".choice .button:not(.keep)")
        page.wait("window.told")
        settled(store, lake, Choice.DISCARDED)
    page.wait(f"document.querySelector('{HEART}') === null")


def test_the_drops_left_at_once_keep_the_last_wish(page, store, base, lake, tmp_path):
    on_the_drops(page, base)
    with Database(tmp_path / "scout.db").write():
        page.click(HEART)
        assert is_on(page)
        time.sleep(0.6)  # else a double click
        page.click(HEART)
        assert not is_on(page)
        page.click(".top a[href='/etat']")
        page.wait("location.pathname === '/etat'")
    settled(store, lake, Choice.TO_CONTACT)


def test_the_drops_left_at_once_tell_the_other_tabs(page, store, base, lake, tmp_path):
    page.go(base + "suivi")
    page.wait_for("Vous ne suivez encore aucun bien")
    with page.another_tab():
        on_the_drops(page, base)
        with Database(tmp_path / "scout.db").write():
            page.click(HEART)
            page.click(".top a[href='/etat']")
            page.wait("location.pathname === '/etat'")
        settled(store, lake, Choice.TO_CONTACT, loved=True)
    page.wait_for("Maison du lac")


def test_two_hearts_refused_in_a_row_leave_none(page, store, base, lake):
    save, asked = store.decisions.save, []

    def broken(*given):
        asked.append(given)
        time.sleep(1)
        raise StoreError("Le disque est plein.")

    on_the_drops(page, base)
    store.decisions.save = broken
    page.click(HEART)
    time.sleep(0.6)
    page.click(HEART)
    until(lambda: len(asked) == 2, "the second one was never asked")
    page.wait("document.querySelector('.marks').textContent.includes('Suivi') === false")
    wait_on(page, False)
    time.sleep(1.2)
    assert not is_on(page)
    store.decisions.save = save
    page.said.clear()


def test_a_heart_on_a_home_put_with_another_one_since(page, store, base):
    known_before = add_home(store, "jumelle", hours=-300)  # the oldest keeps its number
    lake = add_home(store, "du lac", hours=-200)
    costs_less(store, lake, "du lac")
    on_the_drops(page, base)
    one, other = (store.board.estate(home).listings[0] for home in (known_before, lake))
    store.homes.settle(one, other, Comparison(Likeness.SAME), Judge.RULES, START)
    page.click(HEART)
    until(lambda: store.decisions.get(lake), "never kept")
    home = store.board.estate(lake).id
    assert home != lake  # the row was read under the other number
    with page.another_tab():
        page.go(base + f"bien?id={home}")
        page.wait("document.querySelector('main select')")
        page.run(CHANGE_STEP)
        settled(store, home, Choice.VISITED, loved=True)
    page.wait_for("Suivi : visité")
    page.click(HEART)
    settled(store, home, Choice.VISITED)


def test_the_drops_say_what_the_heart_did(page, store, base, lake):
    """For whoever does not see it."""
    on_the_drops(page, base)
    said = ".rows [role=status]"
    page.click(HEART)
    page.wait_for("Gardé. Dans vos coups de cœur", said)
    time.sleep(0.6)
    page.click(HEART)
    page.wait_for("Retiré de vos coups de cœur", said)
    assert "Gardé" not in page.text(said)


def test_a_heart_given_elsewhere_is_there_after_an_undo(page, store, base, keep):
    home = keep("hésitante", Choice.VISITED)
    page.go(base + "suivi")
    page.wait_for("Maison hésitante")
    with page.another_tab():
        page.go(base + f"bien?id={home}")
        page.click(ALBUM)
        page.wait_for("Dans vos coups de cœur")
    wait_on(page, True)
    page.click(".rows .actions button")
    page.wait_for("De retour dans Nouvelles")
    page.click(".rows .actions button")
    settled(store, home, Choice.VISITED, loved=True)


def test_what_was_said_of_a_heart_goes_with_it(page, store, base, keep):
    home = keep("vue", Choice.VISITED)
    page.go(base + "suivi")
    page.click(HEART)
    page.wait_for("Dans vos coups de cœur")
    with page.another_tab():
        page.go(base + f"bien?id={home}")
        page.wait(f"document.querySelector('{ALBUM}').ariaPressed === 'true'")
        page.click(ALBUM)
        page.wait_for("Retiré de vos coups de cœur")
    wait_on(page, False)
    assert "Dans vos coups de cœur" not in page.text()


def test_a_heart_during_an_undo_changes_nothing(page, store, base, keep, tmp_path):
    """« Remettre à trier » was pressed twice, and nothing is saved yet."""
    home = keep("annulée", Choice.VISITED)
    page.go(base + "suivi")
    with Database(tmp_path / "scout.db").write():
        page.click(".rows .actions button", times=2)
        page.click(HEART)
        assert not is_on(page)
    page.wait_for("De retour dans Nouvelles")
    settled(store, home, None)


def test_the_key_that_keeps_does_not_undo_a_step(page, store, base):
    home = add_home(store, "tenue")
    page.go(base)
    page.wait_for("Maison tenue")
    with page.another_tab():
        page.go(base + f"bien?id={home}")
        page.click(ALBUM)
        settled(store, home, Choice.TO_CONTACT, loved=True)
        page.wait("document.querySelector('main select')")
        page.run(CHANGE_STEP)
        settled(store, home, Choice.VISITED, loved=True)
    page.wait_for("Gardé", ".sorted")
    page.run("document.querySelector('.sorted').focus()")
    page.press("g")
    settled(store, home, Choice.VISITED, loved=True)


def test_the_page_of_a_home_hears_of_it_before_it_is_drawn(page, store, base, keep):
    home = keep("lente", Choice.VISITED)
    page.go(base + "etat")
    with page.another_tab():
        page.go(base + "etat")
        page.ask(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
            const real = window.fetch;
            window.fetch = async (address, ...rest) => {
                const answer = await real(address, ...rest);
                if (String(address).includes("/api/estates/"))
                    await new Promise((go) => { window.release = go; });
                return answer;
            };""",
        )
        page.run(f"location.assign('/bien?id={home}')")
        page.wait("window.release")
        page.run(
            f"""new BroadcastChannel("scout").postMessage(
            {{ id: {home}, wanted: {{ choice: "visited", loved: true }}, note: "" }})"""
        )
        time.sleep(0.3)
        page.run("window.release()")
        page.wait_for("Maison lente")  # and no complaint of the browser: see ``base``
