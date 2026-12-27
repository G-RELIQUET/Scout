"""Several listings of one home, taken apart by the user, then maybe put back."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from scout.core.pairs import Judge
from scout.core.state import ControlKind, SourceInfo


@pytest.fixture
def ask(client):
    """Separate a listing from a home (« delete »), or put it back (« put »)."""

    def send(method: str, home: int, listing: int) -> tuple[int, dict]:
        response = client.request(method, f"/api/estates/{home}/listings/{listing}")
        return response.status_code, response.json()

    return send


@pytest.fixture
def two(add, join, store):
    """A home sold on two sites, and the ids of its listings."""
    home, other = add(price=300_000), add(price=310_000, options={"source": "autre"})
    join(home, other, Judge.RULES, "même terrain de 812 m²")
    return home, *(listing.id for listing in store.board.estate(home).listings)


@pytest.fixture
def page(client):
    def read(home: int) -> dict:
        return client.get(f"/api/estates/{home}").json()

    return read


def shown(answer: dict) -> list[int]:
    return [listing["id"] for listing in answer["listings"]]


def to_judge(store) -> list[list[int]]:
    """The homes that the loop is asked to judge again, one request after the other."""
    waiting = store.controls.waiting()
    assert {control.kind for control in waiting} == {ControlKind.HOMES_CHANGED}
    return [control.payload["homes"] for control in waiting]


def test_a_listing_taken_apart_is_a_home_to_sort(two, ask, page, client, search_id, store):
    home, first, second = two
    client.put(f"/api/estates/{home}/decision", json={"choice": "to_contact"})
    status, answer = ask("delete", home, second)
    assert status == 200
    alone = answer["id"]
    assert (shown(page(home)), shown(page(alone))) == ([first], [second])
    assert page(home)["card"]["decision"]["choice"] == "to_contact"
    inbox = client.get(f"/api/searches/{search_id}/inbox").json()
    assert [card["id"] for card in inbox["estates"]] == [alone]
    assert to_judge(store) == [[home, alone]]


def test_a_page_too_old_takes_nothing_apart(two, add, ask, store):
    """It still shows a listing that is no longer there."""
    home, first, second = two
    alone = add()
    for place, listing in ((alone, second), (home, 999), (999, first), (alone, 999)):
        status, answer = ask("delete", place, listing)
        assert status == 404
        assert answer["message"].startswith("Cette annonce n'est plus avec ce bien.")
    assert ask("delete", home, second)[0] == 200
    assert ask("delete", home, second)[0] == 404, "the same click, twice"
    assert ask("delete", home, first)[0] == 404, "nothing is left beside it"
    assert len(store.controls.waiting()) == 1


def test_the_user_may_change_their_mind(two, ask, page, store):
    home, first, second = two
    ask("delete", home, second)
    assert ask("put", home, second) == (200, {"id": home})
    assert shown(page(home)) == [first, second]
    assert {one["joined"] for one in page(home)["listings"]} == {"Vous l'avez remise avec ce bien."}
    assert to_judge(store)[-1] == [home]


def test_both_pages_say_what_the_user_took_apart(two, add, join, ask, page, store):
    """A click too fast is seen later, and taken back from either of them."""
    home, first, second = two
    store.sources.register(
        [SourceInfo(key="autre", label="Autre", home="https://autre.example", kinds=frozenset())]
    )
    third = add(price=305_000, options={"source": "autre"})
    join(home, third, Judge.RULES, "même terrain de 812 m²")
    _, middle, _ = shown(page(home))
    assert page(home)["apart"] == []
    alone = ask("delete", home, first)[1]["id"]
    here = {"id": home, "listing_id": second, "sources": ["Autre", "Autre"]}
    assert page(alone)["apart"] == [here]
    assert page(home)["apart"] == [{"id": alone, "listing_id": first, "sources": ["Exemple"]}]
    assert ask("put", alone, here["listing_id"])[0] == 200
    assert (shown(page(home)), page(home)["apart"]) == ([first, middle, second], [])


def test_two_homes_sorted_since_are_not_put_together(two, ask, page, client):
    home, first, second = two
    alone = ask("delete", home, second)[1]["id"]
    for one, choice in ((home, "to_contact"), (alone, "discarded")):
        client.put(f"/api/estates/{one}/decision", json={"choice": choice})
    status, answer = ask("put", home, second)
    assert status == 409
    assert answer["message"].startswith("Vous avez trié ces deux biens depuis.")
    assert (shown(page(home)), shown(page(alone))) == ([first], [second])
    client.delete(f"/api/estates/{alone}/decision")
    assert ask("put", home, second)[0] == 200
    assert page(home)["card"]["decision"]["choice"] == "to_contact"


def test_what_the_user_asks_in_a_row_is_done_in_that_order(two, ask, store, monkeypatch):
    """« Séparer » then « Annuler », while the loop is writing: the second one has to wait."""
    home, _, second = two
    separate, put_back, overtaken = store.homes.separate, store.homes.put_back, threading.Event()

    def slow(*asked):
        overtaken.wait(0.5)
        return separate(*asked)

    def eager(*asked):
        overtaken.set()
        return put_back(*asked)

    monkeypatch.setattr(store.homes, "separate", slow)
    monkeypatch.setattr(store.homes, "put_back", eager)
    answers = []
    with ThreadPoolExecutor() as pool:
        for method in ("delete", "put"):
            answers.append(pool.submit(ask, method, home, second))
            time.sleep(0.1)
    assert [answer.result()[0] for answer in answers] == [200, 200]
    assert len(store.board.estate(home).listings) == 2
