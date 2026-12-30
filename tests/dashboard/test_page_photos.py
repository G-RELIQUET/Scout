"""The arrows over the photos of a home, in every list that shows one."""

from datetime import timedelta
from urllib.parse import quote

import pytest

from scout.core.decision import Choice, Decision
from scout.core.home import lowered as fallen
from scout.core.state import SourceInfo
from scout.store.sources import Texts
from tests.dashboard.pages import add_home, served
from tests.fakes import START, a_listing

CARD = "document.querySelector('.rows .estate')"
LEFT, RIGHT = ".rows .photos > .left", ".rows .photos > .right"
SRC = f"{CARD}.querySelector('.photo img')?.getAttribute('src')"
ALONE = f"{CARD}.querySelectorAll('.photo img').length === 1"
SEEN = "getComputedStyle(document.querySelector('.rows .photos > .right')).visibility"


def drawn(address: str) -> str:
    """A photo that comes at once, for the browser of the tests reaches no site."""
    if "absente" in address:
        return "/static/absente.jpg"
    shape = (
        f"<svg xmlns='http://www.w3.org/2000/svg' width='8' height='6'><desc>{address}</desc></svg>"
    )
    return "data:image/svg+xml," + quote(shape)


def sell(store, name: str, *photos: str, hours: int = 0, **known) -> int:
    home = add_home(store, name, hours=hours)
    options = {"external_id": name, "title": f"Maison {name}", "photos": photos}
    seen = START + timedelta(hours=hours)
    store.listings.save(a_listing(options=options, **known), seen, whole_page=True)
    return home


def turn(page, arrow: str) -> None:
    """The mouse comes first: the arrows show when it is there."""
    x, y = page.run(
        f"(({{ x, y, width, height }}) => [x + width / 2, y + height / 2])"
        f"(document.querySelector({arrow!r}).getBoundingClientRect())"
    )
    page.ask("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
    page.wait(f"getComputedStyle(document.querySelector({arrow!r})).visibility === 'visible'")
    page.click_at(x, y)


def three(name: str) -> list[str]:
    return [f"https://agence.example/{name}-{rank}.jpg" for rank in (1, 2, 3)]


def opened(page, address: str) -> None:
    """The server of these tests draws the photos, as in the demonstration: the page says so above
    the list, which goes down once the state of Scout is there. No arrow is aimed at before."""
    page.go(address)
    page.wait("document.querySelector('.demo').checkVisibility()")


@pytest.fixture
def base(page, store):
    with served(store, demo=drawn) as address:
        page.go(address)
        yield address.partition("#")[0]
        page.leave()


def test_the_arrows_show_the_other_photos_without_leaving_the_list(page, store, base):
    home = sell(store, "claire", *three("claire"))
    opened(page, base)
    page.wait_for("1/3", ".rows .number")
    here = page.run("location.href")
    for arrow, rank in ((RIGHT, 2), (RIGHT, 3), (RIGHT, 1), (LEFT, 3), (LEFT, 2)):
        turn(page, arrow)
        page.wait_for(f"{rank}/3", ".rows .number")
        page.wait(f"{ALONE} && {SRC}.includes('claire-{rank}.jpg')")
    assert page.run("location.href") == here
    page.click(".rows .photos .photo")
    page.wait(f"location.search === '?id={home}'")
    page.wait_for("1 sur 3", ".album")
    assert page.said == []


def test_the_arrows_come_with_the_mouse(page, store, base):
    sell(store, "claire", *three("claire"))
    opened(page, base)
    page.wait_for("1/3", ".rows .number")
    if not page.run("matchMedia('(hover: hover) and (not (any-pointer: coarse))').matches"):
        assert page.run(SEEN) == "visible", "a finger hovers over nothing"
        return
    page.ask("Input.dispatchMouseEvent", type="mouseMoved", x=2, y=2)
    page.wait(f"{SEEN} === 'hidden'")
    x, y = page.run(f"(({{ x, y }}) => [x + 30, y + 30])({CARD}.getBoundingClientRect())")
    page.ask("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
    page.wait(f"{SEEN} === 'visible'")


@pytest.mark.parametrize(
    ("photos", "told", "badge"),
    [
        ([], {"photo_count": 9}, "9"),
        (["seule.jpg"], {"photo_count": 9}, "9"),
        (["seule.jpg"], {}, ""),
    ],
)
def test_there_is_no_arrow_when_there_is_nothing_more_to_see(
    page, store, base, photos, told, badge
):
    sell(store, "sobre", *(f"https://agence.example/{one}" for one in photos), **told)
    opened(page, base)
    page.wait_for("Maison sobre")
    assert not page.run("document.querySelector('.photos')")
    assert (page.run(f"{CARD}.querySelector('.number')?.textContent") or "") == badge


def test_a_site_that_allows_a_single_photo_is_obeyed(page, store, base):
    store.sources.register(
        [SourceInfo(key="exemple", label="Exemple", home="https://e.example", kinds=frozenset())]
    )
    store.sources.lets("exemple", Texts.EXTRACT)
    sell(store, "réservée", *three("réservée"))
    opened(page, base)
    page.wait_for("Maison réservée")
    assert not page.run("document.querySelector('.photos')")
    assert "-2.jpg" not in page.run("document.documentElement.outerHTML")


def test_no_other_photo_is_asked_for_before_the_first_click(page, store, base):
    """The site of the agency learns what is looked at, and a list has twenty homes."""
    came = "performance.getEntriesByType('resource')"
    asked = f"{came}.filter((one) => one.name.includes('absente')).length"
    sell(store, "vue", "https://a.example/1.jpg", *(f"https://a.example/absente-{n}" for n in "23"))
    opened(page, base)
    page.wait(f"{SRC} && {CARD}.querySelector('img').complete")
    assert page.run(asked) == 0
    turn(page, RIGHT)
    page.wait(f"{asked} > 0")


def test_a_photo_that_does_not_come_does_not_stop_the_others(page, store, base):
    photos = ("https://a.example/1.jpg", "https://a.example/absente", "https://a.example/3.jpg")
    sell(store, "trouée", *photos)
    opened(page, base)
    page.wait_for("1/3", ".rows .number")
    turn(page, RIGHT)
    page.wait(f"!{CARD}.querySelector('.photo img')")
    assert page.run(f"{CARD}.querySelector('.photo .drawing').checkVisibility()")
    turn(page, RIGHT)
    page.wait(f"{ALONE} && {SRC}.includes('3.jpg')")


def test_a_photo_that_failed_ahead_of_its_turn_leaves_the_drawing(page, store, base):
    """Some browsers draw a question mark where it should be."""
    names = ("1.jpg", "2.jpg", "absente", "4.jpg")
    sell(store, "trouée", *(f"https://a.example/{name}" for name in names))
    opened(page, base)
    page.wait_for("1/4", ".rows .number")
    turn(page, RIGHT)
    page.wait(f"{ALONE} && {SRC}.includes('2.jpg')")
    page.wait(
        "performance.getEntriesByType('resource').some((one) => one.name.includes('absente'))"
    )
    turn(page, RIGHT)
    page.wait(f"!{CARD}.querySelector('.photo img')")
    turn(page, RIGHT)
    page.wait(f"{ALONE} && {SRC}.includes('4.jpg')")


def test_clicks_in_a_row_end_on_the_last_one(page, store, base):
    sell(store, "vive", *three("vive"))
    opened(page, base)
    page.wait_for("1/3", ".rows .number")
    page.run(f"for (let n = 0; n < 5; n++) document.querySelector('{RIGHT}').click()")
    page.wait_for("3/3", ".rows .number")
    page.wait(f"{ALONE} && {SRC}.includes('vive-3.jpg')")


def test_after_a_click_the_keys_act_on_this_home(page, store, base):
    """Not on the one that had the focus before. And they still go from a home to the next."""
    homes = {name: sell(store, name, *three(name), hours=n) for n, name in enumerate("abc")}
    opened(page, base)
    page.wait("document.querySelectorAll('.rows > li').length === 3")
    page.run("document.querySelectorAll('.rows .estate')[0].focus()")
    second = "document.querySelectorAll('.rows > li')[1]"
    turn(page, ".rows > li:nth-child(2) .right")
    page.wait(f"{second}.querySelector('.number').textContent === '2/3'")
    assert page.run(f"document.activeElement === {second}.firstElementChild")
    page.press("ArrowRight")
    page.wait("document.activeElement.closest('li') === document.querySelectorAll('.rows > li')[2]")
    assert page.run(f"{second}.querySelector('.number').textContent") == "2/3"
    page.press("ArrowLeft", "g")
    page.wait_for("Gardé", ".sorted")
    page.wait(f"{second}.querySelector('.sorted')")
    assert homes["b"] == int(page.run(f"{second}.dataset.id"))


def test_a_sorted_home_keeps_the_photo_that_was_chosen(page, store, base):
    sell(store, "choisie", *three("choisie"))
    opened(page, base)
    page.wait_for("1/3", ".rows .number")
    turn(page, RIGHT)
    page.wait(f"{ALONE} && {SRC}.includes('choisie-2.jpg')")
    page.press("e")
    page.wait_for("Écarté", ".sorted")
    assert "choisie-2.jpg" in page.run(SRC)
    assert not page.run("document.querySelector('.sorted .photos > .right').checkVisibility()")
    page.press("z")
    page.wait("!document.querySelector('.sorted')")
    turn(page, RIGHT)
    page.wait_for("3/3", ".rows .number")


@pytest.mark.parametrize("address", ["suivi", "baisses"])
def test_the_other_lists_have_them_too(page, store, base, address):
    home = sell(store, "suivie", *three("suivie"))
    store.decisions.save(home, Decision(choice=Choice.TO_CONTACT, decided_at=START))
    dearer = {"external_id": "suivie", "title": "Maison suivie", "photos": tuple(three("suivie"))}
    for price, at in ((320_000, START - timedelta(days=5)), (299_000, START)):
        store.listings.save(a_listing(options=dearer, price=price), at, whole_page=True)
    listings = store.board.estate(home).listings
    store.drops.note({tuple(one.id for one in listings): fallen(listings)}, START)
    opened(page, base + address)
    page.wait_for("1/3", ".estate .number")
    turn(page, ".estate .photos > .right")
    page.wait_for("2/3", ".estate .number")
    assert page.run("location.pathname") == f"/{address}"


@pytest.mark.parametrize("width", [1280, 320])
def test_nothing_lies_over_the_arrows(page, store, base, width):
    """Neither the heart, nor the count, nor the share of the search."""
    sell(store, "serrée", *three("serrée"))
    page.size(width)
    opened(page, base)
    page.wait_for("1/3", ".rows .number")
    hidden = page.run("""[...document.querySelectorAll('.rows .photos > .button')].filter((one) => {
        const { x, y, width, height } = one.getBoundingClientRect();
        one.style.visibility = 'visible';
        const seen = (dx, dy) => one.contains(document.elementFromPoint(x + dx, y + dy));
        const [across, down] = [width / 2, height / 2];
        const edges = [[4, down], [width - 4, down], [across, 4], [across, height - 4]];
        return !edges.every(([dx, dy]) => seen(dx, dy));
    }).length""")
    assert hidden == 0
    assert page.run("document.documentElement.scrollWidth <= innerWidth")
