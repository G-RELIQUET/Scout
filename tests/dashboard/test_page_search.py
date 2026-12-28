"""« Vos trajets » of « Ma recherche » in a real browser."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace

import pytest

from scout.core.criteria import Level, Place, TravelMode, Trip
from scout.store import Store
from tests.browser import Browser, plain
from tests.dashboard.pages import served, until
from tests.fakes import START, FakeBrain

NANTES = Place("Nantes", 47.2382, -1.5603, "44109")
WORK = Trip("Travail", NANTES, minutes=30, level=Level.REQUIRED)
FAMILY = Trip("Famille", Place("Angers", 47.4736, -0.5542, "49007"))
FIVE = tuple(replace(FAMILY, name=name) for name in ("Un", "Deux", "Trois", "Quatre", "Cinq"))
FULL = "5 adresses au plus. Retirez-en une pour en ajouter une autre."
ALL_HELD = "Avec plusieurs limites obligatoires, Scout cherche là où elles sont toutes tenues."
ADD = "#trips .more > .button"

# What a file that is exported holds, instead of a download.
EXPORTED = """
    window.files = [];
    URL.createObjectURL = (blob) => (files.push(blob), "blob:none");
    HTMLAnchorElement.prototype.click = () => {};
"""


def keep(store: Store, *trips: Trip) -> None:
    [search] = store.searches.all()
    store.searches.save(replace(search, trips=trips), START)


def saved(store: Store) -> tuple[Trip, ...]:
    return store.searches.all()[0].trips


@contextmanager
def opened(
    page: Browser, store: Store, brain: FakeBrain | None = None, address: str = "recherche"
) -> Iterator[None]:
    with served(store, brain) as base:
        page.go(base.replace("#", f"{address}#"))
        page.wait("document.querySelector('#trips')")
        yield


def legends(page: Browser) -> list[str]:
    return page.run(
        "[...document.querySelectorAll('.trip:not([hidden]) legend')].map((one) => one.innerText)"
    )


def shown(page: Browser, words: str) -> bool:
    return words in page.text("#trips")


def errors(page: Browser) -> list[str]:
    texts = page.run(
        "[...document.querySelectorAll('.trip .error:not([hidden])')].map((one) => one.innerText)"
    )
    return [plain(text) for text in texts]


def choose_town(page: Browser, trip: str, town: str) -> None:
    field = f"#{trip} [role=combobox]"
    page.run(f"document.querySelector('{field}').focus()")
    page.write(town, at_once=True)
    page.wait(f"document.querySelector('{field}').getAttribute('aria-expanded') === 'true'")
    page.press("Enter")
    page.wait(f"document.querySelector('#{trip} .chips li')")


def pick(page: Browser, trip: str, minutes: str) -> None:
    page.run(
        f"""{{
            const limit = document.querySelector('#{trip} select');
            limit.value = "{minutes}";
            limit.dispatchEvent(new Event("input", {{ bubbles: true }}));
        }}"""
    )


def level_of(page: Browser, trip: str) -> str:
    return page.run(f"document.querySelector('#{trip} .side :checked').value")


def save(page: Browser) -> None:
    page.click(".save .button[type=submit]")


def test_a_trip_is_added_and_saved(page, store):
    with opened(page, store):
        assert legends(page) == []
        assert page.run("document.querySelector('.save').hidden")
        page.click(ADD)
        assert legends(page) == ["Travail"]
        assert page.run("document.activeElement.value") == "Travail"
        assert "Trajets" in page.text(".save")
        assert page.run("document.querySelector('#trip-1 .side').hidden"), "only shown"

        choose_town(page, "trip-1", "Nantes")
        pick(page, "trip-1", "75")
        assert level_of(page, "trip-1") == "required"
        assert not shown(page, ALL_HELD)
        page.click("#trip-1 .levels:not(.side .levels) label:last-child")

        page.click(ADD)
        assert legends(page) == ["Travail", "Famille"]
        choose_town(page, "trip-2", "Angers")
        save(page)
        page.wait_for("C'est enregistré.", ".save")
        work, family = saved(store)
        assert (work.name, work.by, work.minutes, work.level) == (
            "Travail",
            TravelMode.WALK,
            75,
            Level.REQUIRED,
        )
        assert work.to.label == "Nantes"
        assert (family.minutes, family.level) == (None, Level.IGNORED)

        pick(page, "trip-2", "20")
        assert shown(page, ALL_HELD)
        pick(page, "trip-2", "")
        assert level_of(page, "trip-2") == "ignored"
        assert not shown(page, ALL_HELD)
        assert page.said == []


def test_five_addresses_and_no_more(page, store):
    keep(store, *FIVE)
    with opened(page, store):
        assert shown(page, FULL)
        assert not page.run(f"document.querySelector('{ADD}').checkVisibility()")
        page.click("#trip-2 .away .button")
        assert not shown(page, FULL)
        assert page.run("document.activeElement.className") == "gone", "not on « Annuler »"
        page.click(ADD)
        assert shown(page, FULL)
        page.click(".gone:not([hidden]) .button")
        page.wait_for("Retirez-en une autre d'abord.", "body")
        assert legends(page) == ["Un", "Trois", "Quatre", "Cinq", "Travail"]


def test_a_trip_taken_away_comes_back_until_the_search_is_saved(page, store):
    keep(store, WORK, FAMILY)
    with opened(page, store):
        assert page.run("document.querySelector('.save').hidden")
        page.click("#trip-2 .away .button")
        assert plain(page.text(".gone:not([hidden]) p")) == "« Famille » est retiré."
        assert "1 changement à enregistrer : Trajets." in plain(page.text(".save"))
        page.run("document.querySelector('.gone:not([hidden]) .button').focus()")
        page.press("Enter")
        assert legends(page) == ["Travail", "Famille"]
        assert page.run("document.querySelector('.save').hidden")

        page.click("#trip-2 .away .button")
        save(page)
        page.wait_for("C'est enregistré.", ".save")
        assert [one.name for one in saved(store)] == ["Travail"]
        assert page.run("document.querySelector('.gone:not([hidden])')") is None


@pytest.mark.parametrize(
    ("make", "told"),
    [
        ("name.value = ''", "Donnez un nom à ce trajet, par exemple « Travail »."),
        (
            "name.value = 'famille'",
            "Deux trajets portent ce nom. Donnez-leur des noms différents.",
        ),
        ("address.value = 'rue des Lilas'", "Choisissez une proposition pour « rue des Lilas »"),
        ("", "Indiquez l'adresse, ou retirez ce trajet."),
    ],
)
def test_what_can_not_be_saved_is_said_beside_the_trip(page, store, make, told):
    keep(store, FAMILY)
    with opened(page, store):
        page.click(ADD)
        if "name" in make or "address" in make:
            if "name" in make:
                choose_town(page, "trip-2", "Nantes")
            page.run(
                f"""{{
                    const name = document.querySelector('#trip-2 .field input');
                    const address = document.querySelector('#trip-2 [role=combobox]');
                    {make};
                    (address.value ? address : name)
                        .dispatchEvent(new Event("input", {{ bubbles: true }}));
                }}"""
            )
        save(page)
        page.wait("document.querySelector('.notice.alert h2') === document.activeElement")
        assert any(plain(told) in one for one in errors(page)), errors(page)
        assert page.run("document.querySelector('#trip-2 [aria-invalid=true]') !== null")
        assert saved(store) == (FAMILY,)
        page.click(".notice.alert li:last-child a")
        assert page.run("document.querySelector('#trip-2').contains(document.activeElement)")


def test_a_level_without_a_time_asks_for_it(page, store):
    keep(store, FAMILY)
    with opened(page, store):
        pick(page, "trip-1", "20")
        page.run(
            """{
                const limit = document.querySelector('#trip-1 select');
                limit.value = "";
                document.querySelector('#trip-1 .side input[value=required]').click();
            }"""
        )
        save(page)
        page.wait("document.querySelector('.notice.alert')")
        assert errors(page) == [
            "Indiquez le temps à ne pas dépasser, ou choisissez « Indifférent »."
        ]


def test_what_the_server_says_of_a_trip_is_written_beside_it(page, store):
    keep(store, WORK)
    with opened(page, store):
        page.run(
            """{
                const asks = window.fetch;
                window.fetch = (address, about) => about?.method === "PUT"
                    ? Promise.resolve(new Response(JSON.stringify({ message: "x", problems: [
                        { key: "trip:0", text: "« Travail » : choisissez une durée de la liste." },
                    ] }), { status: 422 }))
                    : asks(address, about);
            }"""
        )
        pick(page, "trip-1", "45")
        save(page)
        page.wait("document.querySelector('.notice.alert')")
        assert errors(page) == ["Choisissez une durée de la liste."]
        assert page.run("document.querySelector('.notice.alert a').hash") == "#trip-1"


def test_without_the_address_service_the_search_is_saved_without_the_trip(page, store):
    """``served`` answers 500 to what would go to the IGN."""
    with opened(page, store):
        page.click(ADD)
        page.run("document.querySelector('#trip-1 [role=combobox]').focus()")
        page.write("12 rue des Lilas", at_once=True)
        page.click("#trip-1 .finder > .button")
        page.wait_for("ne répond pas", "body")
        page.click("#active")
        save(page)
        page.wait_for("sans « Travail » : l'adresse reste à choisir.", "body")
        assert store.searches.all()[0].active is False
        assert saved(store) == ()
        assert legends(page) == ["Travail"]
        kept = "document.querySelector('#trip-1 [role=combobox]').value"
        assert page.run(kept) == "12 rue des Lilas"
        page.wait_for("Trajets", ".save")


def test_a_required_trip_says_where_to_look(page, store):
    with opened(page, store, address="recherche?id=new"):
        page.click(ADD)
        page.wait_for("un endroit", ".save")
        choose_town(page, "trip-1", "Nantes")
        pick(page, "trip-1", "30")
        page.wait("!document.querySelector('.save p').textContent.includes('un endroit')")


@pytest.mark.parametrize(
    ("answer", "sent"),
    [("without", []), ("with", ["Travail", "Famille"]), ("", None)],
)
def test_the_addresses_leave_in_a_file_only_when_one_says_so(page, store, answer, sent):
    keep(store, WORK, FAMILY)
    with opened(page, store):
        page.run(EXPORTED)
        page.run(
            "[...document.querySelectorAll('.button')]"
            ".find((one) => one.textContent.includes('Exporter')).click()"
        )
        page.wait("document.querySelector('dialog')")
        assert "« Travail » et « Famille »" in plain(page.text("dialog"))
        assert page.run("document.activeElement.innerText") == "Annuler"
        page.click(f"dialog button[value='{answer}']")
        page.wait("!document.querySelector('dialog')")
        files = page.run("Promise.all(files.map((one) => one.text()))")
        if sent is None:
            assert files == []
        else:
            assert [one["name"] for one in json.loads(files[0])["trips"]] == sent


def test_an_imported_file_brings_its_trips(page, store, tmp_path):
    keep(store, WORK)
    with opened(page, store):
        page.run(EXPORTED)
        page.run(
            "[...document.querySelectorAll('.button')]"
            ".find((one) => one.textContent.includes('Exporter')).click()"
        )
        page.wait("document.querySelector('dialog')")
        page.click("dialog button[value=with]")
        page.wait("files.length")
        page.run(
            """(async () => {
                const picker = document.querySelector("input[type=file]");
                const taken = new DataTransfer();
                taken.items.add(new File([await files[0].text()], "a.json"));
                picker.files = taken.files;
                picker.dispatchEvent(new Event("change"));
            })()"""
        )
        page.wait_for("Voici « a.json ».")
        assert page.run("document.querySelector('.trip .field input').value") == "Travail"


def test_the_trips_that_claude_understood_are_to_be_checked(page, store):
    brain = FakeBrain()
    trip = {"name": "Travail", "to": "Angers", "by": "walk", "minutes": 30, "level": "required"}
    brain.answers = [{"criteria": {}, "trips": [trip], "wishes": [], "unclear": []}]
    with opened(page, store, brain, address="recherche?id=new"):
        page.run("document.querySelector('#sentence').focus()")
        page.write("À 30 minutes à pied de mon travail à Angers", at_once=True)
        page.click(".sentence .button")
        page.wait("document.querySelector('.trip')")
        assert page.run("document.querySelector('.trip .chips li').innerText.trim()") == "Angers"
        assert page.run("document.querySelector('.trip select').value") == "30"
        assert saved(store) == ()


def test_trips_are_set_without_a_mouse(page, store):
    with opened(page, store):
        page.tab_to("Ajouter une adresse")
        page.press("Enter")
        page.press("Tab")
        page.write("Nantes", at_once=True)
        page.wait("document.activeElement.getAttribute('aria-expanded') === 'true'")
        page.press("Enter")
        page.wait("document.activeElement.closest('.chips')")
        page.tab_to("En voiture", most=3)
        page.press("ArrowRight")
        page.press("Tab")
        assert page.run("document.activeElement.tagName") == "SELECT"
        pick(page, "trip-1", "45")  # the list of a select is drawn by the system
        page.tab_to("Retirer « Travail »", most=5)
        page.press("Enter")
        page.press("Tab")
        assert plain(page.run("document.activeElement.textContent")).startswith("Annuler")
        page.press("Enter")
        assert page.run("document.activeElement.tagName") == "LEGEND"
        assert page.said == []


def test_a_trip_saved_in_another_tab_is_not_replaced_in_silence(page, store):
    keep(store, WORK)
    with opened(page, store):
        keep(store, FAMILY)
        pick(page, "trip-1", "45")
        save(page)
        page.wait("document.querySelector('dialog')")
        page.click("dialog button[value=no]")
        assert saved(store) == (FAMILY,)


@pytest.mark.parametrize("width", [320, 768])
def test_long_names_do_not_widen_the_page(page, store, width):
    page.size(width)
    keep(store, replace(WORK, name="W" * 40, to=replace(NANTES, label="M" * 90)))
    with opened(page, store):
        page.click(ADD)
        page.run("document.querySelector('#trip-2 .field input').select()")
        page.write("W" * 80, at_once=True)
        typed = "document.querySelector('#trip-2 .field input').value.length"
        until(lambda: page.run(typed) == 40, "a name has 40 letters at most")
        assert page.run("document.documentElement.scrollWidth <= innerWidth")
        page.click("#trip-1 .away .button")
        assert page.run("document.documentElement.scrollWidth <= innerWidth")
