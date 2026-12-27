"""« Carte », « Autour de ce bien », and how long to the places that count, on each home."""

import json
from datetime import date

import pytest

from scout.core.criteria import Criterion, Level, Place, TravelMode, Trip, Within
from scout.core.decision import Choice, Decision
from scout.core.geo import load_towns
from scout.core.listing import Kind
from scout.core.market import Sales
from scout.core.public import Said, Service
from scout.core.risks import place_of
from scout.core.travel import questions
from scout.core.verdict import Outcome, Verdict
from tests.browser import plain
from tests.dashboard.pages import served
from tests.fakes import START, a_listing, a_search, a_square

NANTES = "44109"
HERE = {"latitude": 47.231612, "longitude": -1.548334}
WORK = Trip("Travail", Place("Nantes", 47.2382, -1.5603), minutes=30, level=Level.REQUIRED)
FAMILY = Trip("Famille", Place("Angers", 47.4784, -0.5632))
ON_FOOT = Trip("Famille", Place("Angers", 47.4784, -0.5632), TravelMode.WALK)
NEAR = Criterion("radius", Level.REQUIRED, Within(Place("Nantes", 47.2382, -1.5603), 15))
RISKS = {
    "asked": {
        "flood": {"name": "inondation", "level": "", "here": False},
        "clay": {"name": "sols argileux", "level": "exposition forte", "here": True},
        "pollution": {"name": "sols pollués", "level": "", "here": None},
    },
    "others": [],
    "page": "https://exemple.fr/rapport",
}
FITS = "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
ANSWERED = "!document.querySelector('main[aria-busy]')"


def put(store, name, *, options=None, **facts) -> int:
    """A home that the first search keeps."""
    own = {"external_id": name, "title": f"Maison {name}"} | (options or {})
    draft = a_listing(options=own, **facts)
    home = store.listings.save(draft, START, whole_page=True).listing.property_id
    search = store.searches.all()[0]
    store.matches.save(search.id, {home: Verdict(Outcome.KEPT, ())}, START)
    return home


def look_for(store, *trips: Trip, criteria=()) -> None:
    [search] = store.searches.all()
    store.searches.save(a_search(*criteria, trips=trips, id=search.id), START)


def answered(store, *trips: Trip) -> None:
    """The IGN has drawn how far one comes from: 0.01° a minute."""
    for trip in trips:
        said = {
            one: Said(answer=[list(it) for it in a_square(trip.to, 0.01 * minutes).points])
            for minutes, one in questions(trip).items()
        }
        store.public.keep(Service.TRIPS, said, START)


def sold(store) -> None:
    homes = tuple(
        (euros * area, area) for euros in range(2000, 4100, 100) for area in (100.0, 120.0)
    )
    found = Sales(date(2024, 7, 1), date(2026, 6, 30), {Kind.HOUSE: homes})
    store.public.keep(Service.SALES, {NANTES: Said(answer=found.to_plain())}, START)


def assessed(store, home: int) -> None:
    known = store.board.estate(home).whole.known
    said = {place_of(known, load_towns()): Said(answer=RISKS, dated=date(2026, 12, 1))}
    store.public.keep(Service.RISKS, said, START)


@pytest.fixture
def open_at(page, store):
    """A page of Scout on this database, once it shows all that it has. Then: no complaint of the
    browser, but for the ground of the map, which never comes here."""
    with served(store) as address:
        root = address.split("/#")[0]
        page.go(address)

        def go(path: str, until: str = "true") -> None:
            page.go(root + path)
            page.wait(f"{ANSWERED} && ({until})")

        yield go
        assert [one for one in page.said if "data.geopf.fr" not in one] == []
        page.leave()


def texts(page, selector: str) -> list[str]:
    found = page.run(f"[...document.querySelectorAll({selector!r})].map((one) => one.textContent)")
    return [plain(one) for one in found]


def seen(page, selector: str) -> list[str]:
    """As printed on the screen."""
    found = page.run(f"[...document.querySelectorAll({selector!r})].map((one) => one.innerText)")
    return [plain(one) for one in found]


# --- Trips on each home ---------------------------------------------------------------------------


def test_each_home_says_how_long_to_the_places_that_count(page, store, open_at):
    look_for(store, WORK, FAMILY)
    answered(store, WORK, FAMILY)
    put(store, "A", **HERE)
    open_at("/", "document.querySelector('.trips')")
    assert texts(page, ".trips [aria-hidden=true]:not(svg)") == ["Travail 5 min", "Famille 1 h 45"]
    assert texts(page, ".trips .hidden-text") == [
        "Travail, environ 5 min en voiture",
        "Famille, environ 1 h 45 en voiture",
    ]
    assert page.run("document.querySelectorAll('.trips svg').length") == 1, "one sign for both"


def test_two_ways_of_going_have_each_their_sign(page, store, open_at):
    look_for(store, WORK, ON_FOOT)
    answered(store, WORK, ON_FOOT)
    put(store, "A", **HERE)
    open_at("/", "document.querySelector('.trips')")
    assert page.run("document.querySelectorAll('.trips svg').length") == 2


def test_a_time_that_lacks_is_a_question_with_its_reason(page, store, open_at):
    look_for(store, WORK)
    put(store, "A", **HERE)
    open_at("/", "document.querySelector('.trips')")
    assert texts(page, ".trips [aria-hidden=true]:not(svg)") == ["Travail ?"]
    reason = page.run("document.querySelector('.trips li').title")
    assert reason.startswith("L'IGN n'a pas encore calculé ce temps.")
    [heard] = texts(page, ".trips .hidden-text")
    assert heard == plain(f"Travail, temps inconnu en voiture. {reason}")


def test_no_place_no_line(page, store, open_at):
    put(store, "A", **HERE)
    open_at("/", "document.querySelector('.estate')")
    assert page.run("document.querySelectorAll('.trips').length") == 0


def test_five_long_names_fit_a_small_screen(page, store, open_at):
    names = [f"Chez{'ma' * 14} {rank}" for rank in range(5)]
    trips = [
        Trip(name, Place("Angers", 47.4784, -0.5632 - rank / 100))
        for rank, name in enumerate(names)
    ]
    look_for(store, *trips)
    answered(store, *trips)
    home = put(store, "A", **HERE)
    page.size(320, 800)
    for path, until in (("/", ".trips"), (f"/bien?id={home}", ".around .place")):
        open_at(path, f"document.querySelector({until!r})")
        assert page.run(FITS), path


def test_the_followed_homes_say_them_too_and_lead_to_the_map(page, store, open_at):
    look_for(store, WORK)
    answered(store, WORK)
    home = put(store, "A", **HERE)
    store.decisions.save(home, Decision(choice=Choice.TO_CONTACT, decided_at=START))
    open_at("/suivi", "document.querySelector('.estate')")
    assert texts(page, ".trips .hidden-text") == ["Travail, environ 5 min en voiture"]
    page.click(".title a[href^='/carte']")
    page.wait("location.pathname === '/carte' && document.querySelector('.over')")
    assert seen(page, ".over > .button:last-child") == ["Retour au suivi"]
    page.click(".over > .button:last-child")
    page.wait("location.pathname === '/suivi' && document.querySelector('.estate')")


def test_the_inbox_leads_to_the_map_of_its_search(page, store, open_at):
    put(store, "A", **HERE)
    [search] = store.searches.all()
    open_at("/", "document.querySelector('.estate')")
    page.click(".told a[href^='/carte']")
    page.wait("document.querySelector('.spot')")
    assert page.run("location.search") == f"?search={search.id}"


# --- Around a home --------------------------------------------------------------------------------


def test_around_a_home(page, store, open_at):
    look_for(store, WORK)
    answered(store, WORK)
    sold(store)
    home = put(store, "A", price=280_000, living_area=100.0, **HERE)
    assessed(store, home)
    open_at(f"/bien?id={home}", "document.querySelector('.around .place')")

    titles = texts(page, ".body h2")
    assert titles.index("Autour de ce bien") < titles.index("Ce que dit l'annonce")
    assert texts(page, ".around .says") == ["7 % de moins que les ventes récentes"]
    assert texts(page, ".range + .hidden-text") == [
        "Ce bien : 2 800 €/m². La moitié des ventes est entre 2 500 € et 3 500 € le m²,"
        " et 3 000 € les partage en deux."
    ]
    assert seen(page, ".range .marks span") == ["2 500", "3 500"]
    assert texts(page, ".around .reasons li") == [
        "Inondation : rien de connu ici",
        "Attention : Sols argileux : exposition forte",
        "À vérifier : Sols pollués",
    ]
    assert page.run("document.querySelector('.around .pair a').href") == RISKS["page"]
    assert seen(page, ".around .place") == ["Travail\n5 min".replace("\n", " ")]
    assert page.run("document.querySelectorAll('.around .near').length") == 0, "a point"
    assert page.run("document.querySelectorAll('.around .dot').length") == 1
    page.wait_for("Le fond de carte ne vient pas. Les repères restent justes.", ".around")


def test_a_town_alone_is_a_wide_ring_and_what_lacks_says_why(page, store, open_at):
    look_for(store, WORK)
    home = put(store, "A")
    open_at(f"/bien?id={home}", "document.querySelector('.around .near')")
    [says, trip] = texts(page, ".around > p")
    assert says.startswith("L'annonce ne donne que la commune : voici son centre.")
    assert trip.startswith("Travail : L'IGN n'a pas encore calculé ce temps.")
    market, risks = texts(page, ".around .pair > div > p")
    assert market and risks.startswith("Pas encore demandé.")


def test_no_position_no_map(page, store, open_at):
    home = put(store, "A", city=None, postcode=None, insee=None)
    open_at(f"/bien?id={home}", "document.querySelector('.around')")
    assert texts(page, ".around > p") == [
        "L'annonce ne dit pas sûrement où est ce bien : pas de carte."
    ]
    assert page.run("document.querySelectorAll('.atlas').length") == 0


def test_the_wheel_goes_on_with_the_page_over_the_small_map(page, store, open_at):
    home = put(store, "A", **HERE)
    open_at(f"/bien?id={home}", "document.querySelector('.around .leaflet-container')")
    x, y = page.run(
        """(() => {
            const map = document.querySelector(".around .atlas");
            map.scrollIntoView({ block: "center" });
            const { left, top, width, height } = map.getBoundingClientRect();
            return [left + width / 2, top + height / 2];
        })()"""
    )
    before = page.run("scrollY")
    page.ask("Input.dispatchMouseEvent", type="mouseWheel", x=x, y=y, deltaX=0, deltaY=200)
    page.wait(f"scrollY > {before}")


# --- « Carte » ------------------------------------------------------------------------------------


def spots(page) -> list[dict]:
    return page.run(
        """[...document.querySelectorAll(".spot")].map((one) => ({
            words: one.textContent.replace(/\\s/g, " "), name: one.ariaLabel.replace(/\\s/g, " "),
            kept: "kept" in one.dataset, dot: "dot" in one.dataset,
        }))"""
    )


APART = {"latitude": 47.30, "longitude": -1.40}


def test_each_home_is_a_price_and_the_kept_ones_are_black(page, store, open_at):
    kept = put(store, "Bleue", price=1_200_000, **APART)
    put(store, "Rose", price=289_000, **HERE)
    put(store, "Verte", city=None, postcode=None, insee=None)
    store.decisions.save(kept, Decision(choice=Choice.VISITED, decided_at=START))
    open_at("/carte", "document.querySelector('.spot')")
    assert spots(page) == [
        {
            "words": "1,2 M€",
            "name": "Maison Bleue, 1 200 000 €, gardé",
            "kept": True,
            "dot": False,
        },
        {"words": "289 k€", "name": "Maison Rose, 289 000 €", "kept": False, "dot": False},
    ]
    assert texts(page, ".under p")[:2] == [
        "2 biens sur la carte. Les prix sur pastille pleine sont ceux des biens gardés.",
        "1 bien n'y est pas : son annonce ne dit pas sûrement dans quelle commune il est.",
    ]


def test_prices_that_would_cover_each_other_become_points(page, store, open_at):
    put(store, "Verte", price=310_000, **APART)
    put(store, "Bleue", price=300_000, latitude=47.2318, longitude=-1.5485)
    put(store, "Rose", price=289_000, **HERE)
    open_at("/carte", "document.querySelector('.spot')")
    assert [(one["words"], one["dot"]) for one in spots(page)] == [
        ("289 k€", False),
        ("300 k€", True),
        ("310 k€", False),
    ], "the first one in the order of the sorting keeps its price"
    # One step at a time: a click while the map zooms is lost.
    page.wait(
        """new Promise((done) => setTimeout(() => {
            document.querySelector("[aria-label='Voir de plus près']").click();
            done(!document.querySelector(".spot[data-dot]"));
        }, 300))"""
    )


def test_homes_at_the_very_same_spot_are_told_together(page, store, open_at):
    put(store, "Bleue", price=300_000)
    put(store, "Rose", price=289_000)
    open_at("/carte", "document.querySelector('.spot')")
    [spot] = spots(page)
    assert spot["words"] == "2 biens"
    assert spot["name"] == (
        "2 biens au même endroit : Maison Rose, 289 000 € ; Maison Bleue, 300 000 €"
    )
    page.click(".spot")
    assert seen(page, ".summary-card h2") == ["Maison Rose", "Maison Bleue"]


def test_a_summary_opens_and_closes(page, store, open_at):
    home = put(store, "<img src=x onerror=alert(1)>", price=289_000, living_area=100.0, **HERE)
    open_at("/carte", "document.querySelector('.spot')")
    page.click(".spot")
    assert seen(page, ".summary-card li") == [
        "Maison <img src=x onerror=alert(1)>\n\n289 000 € · 100 m²\n\nNouvelle annonce".replace(
            "\n\n", " "
        )
    ]
    assert page.run("document.activeElement.getAttribute('href')") == f"/bien?id={home}"
    page.press("Escape")
    page.wait("!document.querySelector('.summary-card')")
    assert page.run("document.activeElement.className") == "at spot"
    page.press("Enter")
    page.wait("document.querySelector('.summary-card')")
    page.click_at(60, 500)
    page.wait("!document.querySelector('.summary-card')")


def test_nothing_of_the_map_stands_over_the_summary(page, store, open_at):
    put(store, "Rose", price=289_000, **HERE)
    for column in range(12):
        for line in range(12):
            put(store, f"{column}-{line}", latitude=47.0 + line / 40, longitude=-2.0 + column / 20)
    open_at("/carte", "document.querySelector('.spot')")
    page.run("document.querySelector('.spot').click()")
    assert page.run(
        """(() => {
            const card = document.querySelector(".summary-card");
            const { left, top, width, height } = card.getBoundingClientRect();
            const spread = [0.1, 0.3, 0.5, 0.7, 0.9];
            return spread.every((x) => spread.every((y) =>
                card.contains(document.elementFromPoint(left + x * width, top + y * height))));
        })()"""
    )


def test_back_from_a_home_the_map_is_where_it_was(page, store, open_at):
    put(store, "Bleue", price=310_000, **APART)
    put(store, "Rose", price=289_000, **HERE)
    open_at("/carte", "document.querySelector('.spot')")
    place = "JSON.stringify(document.querySelector('.spot').getBoundingClientRect())"
    fitted = json.loads(page.run(place))
    page.click("[aria-label='Voir de plus près']")
    page.wait(f"Math.abs(JSON.parse({place}).x - {fitted['x']}) > 20")
    page.run("new Promise((done) => setTimeout(done, 600))")  # the zoom has ended
    before = json.loads(page.run(place))
    page.run("document.querySelector('.spot').click()")  # it may be out of sight by now
    page.click(".summary-card h2 a")
    page.wait("location.pathname === '/bien' && document.querySelector('.back')")
    assert seen(page, ".back") == ["Retour à la carte"]
    page.click(".back")
    page.wait("location.pathname === '/carte' && document.querySelector('.summary-card')")
    after = json.loads(page.run(place))
    assert (round(after["x"]), round(after["y"])) == (round(before["x"]), round(before["y"]))


def test_the_keyboard_passes_the_map_or_moves_it(page, store, open_at):
    put(store, "Bleue", price=310_000, **APART)
    put(store, "Rose", price=289_000, **HERE)
    open_at("/carte", "document.querySelector('.spot')")
    page.tab_to("Passer la carte")
    page.press("Enter")
    assert page.run("document.activeElement.classList.contains('under')")

    open_at("/carte", "document.querySelector('.spot')")
    page.tab_to("Maison Rose")
    place = "document.querySelector('.spot').getBoundingClientRect().x"
    before = page.run(place)
    page.press("ArrowRight")
    page.wait(f"{place} < {before} - 40")
    page.tab_to("Maison Bleue")


def test_the_places_and_the_area_are_on_the_map(page, store, open_at):
    look_for(store, WORK, FAMILY, criteria=(NEAR,))
    answered(store, WORK)
    put(store, "A", **HERE)
    open_at("/carte", "document.querySelector('.spot')")
    assert seen(page, ".place") == ["Travail", "Famille"]
    assert page.run("document.querySelectorAll('.zone').length") == 2
    assert texts(page, ".under p")[1:] == [
        "Zone cherchée : 15 km autour de Nantes · Travail : 30 min en voiture au plus",
        "Adresses qui comptent : Travail, Famille",
    ]


def test_nothing_to_show_on_the_map(page, store, open_at):
    open_at("/carte", "document.querySelector('.nothing')")
    assert seen(page, ".nothing") == [
        "Aucun bien à montrer : rien à trier ni à suivre sur la carte."
    ]


def test_no_search_going(page, store, open_at):
    [search] = store.searches.all()
    store.searches.save(a_search(id=search.id, active=False), START)
    open_at("/carte", "document.querySelector('.empty')")
    assert "Aucune recherche n'est en cours." in seen(page, ".empty")[0]


def test_two_searches_are_chosen_like_elsewhere_and_a_gone_one_falls_back(page, store, open_at):
    put(store, "A", **HERE)
    second = store.searches.save(a_search(name="Deuxième"), START)
    open_at("/carte?search=999", "document.querySelector('.over nav')")
    assert seen(page, ".over nav a") == ["Recherche inventée", "Deuxième"]
    open_at(f"/carte?search={second.id}", "document.querySelector('.nothing')")
    assert page.run("document.querySelector('.over nav [aria-current]').textContent") == "Deuxième"


def test_the_map_fits_small_and_far(page, store, open_at):
    put(store, "A " + "très long titre " * 12, price=289_000, **HERE)
    put(store, "B", city="Saint-Denis", postcode="97400", insee="97411")
    page.size(320, 640)
    open_at("/carte", "document.querySelector('.spot')")
    assert page.run(FITS)
    assert len(spots(page)) == 2
    # Not with the mouse: on a slow computer, the map may still be taking its place under it.
    page.run("document.querySelector('.spot').click()")
    page.wait("document.querySelector('.summary-card')")
    assert page.run(FITS)
    box = page.run("document.querySelector('.summary-card').getBoundingClientRect().toJSON()")
    assert box["x"] >= 0 and box["right"] <= 320


def test_letters_twice_as_large_stick_out_nowhere(page, store, open_at):
    look_for(store, WORK, FAMILY)
    answered(store, WORK, FAMILY)
    sold(store)
    home = put(store, "Rose", price=280_000, living_area=100.0, **HERE)
    assessed(store, home)
    page.size(320, 800)
    enlarge = "document.documentElement.style.fontSize = '200%'"
    open_at("/carte", "document.querySelector('.spot')")
    page.run(enlarge)
    assert page.run(FITS)
    open_at(f"/bien?id={home}", "document.querySelector('.around .place')")
    page.run(enlarge)
    # What this lot adds to the page: the rest of it has its own tests.
    assert page.run(
        """[...document.querySelectorAll(".around, .around *, .trips, .trips *")]
            .filter((one) => !one.closest(".atlas, svg, .hidden-text"))
            .every((one) => one.getBoundingClientRect().right <= innerWidth)"""
    )
