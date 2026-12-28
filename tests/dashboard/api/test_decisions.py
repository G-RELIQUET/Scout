"""What the user decides, and the note that goes with it."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from scout.core.clock import from_text
from scout.core.decision import Choice
from scout.core.pairs import Comparison, Judge, Likeness
from tests.fakes import START

HOUR = timedelta(hours=1)


@pytest.fixture
def decide(client):
    """Send a decision about a property. Returns the answer."""

    def send(home: int, choice: str, **rest) -> dict:
        response = client.put(f"/api/estates/{home}/decision", json={"choice": choice} | rest)
        assert response.status_code == 200, response.text
        return response.json()

    return send


def put_together(store, *homes: int) -> None:
    one, other = (store.board.estate(home).listings[0] for home in homes)
    assert store.homes.settle(one, other, Comparison(Likeness.SAME), Judge.RULES, START)


def test_a_choice_comes_back_with_its_french_name(add, decide):
    home = add()
    assert decide(home, "discarded", reason="price", note="  Trop de bruit aussi ") == {
        "id": home,
        "choice": "discarded",
        "label": "écarté",
        "reason": "price",
        "reason_label": "trop cher",
        "note": "Trop de bruit aussi",
        "loved": False,
        "decided_at": "2026-12-23T09:00:00Z",
    }


def test_a_choice_replaces_the_one_before(add, decide, store):
    home = add()
    decide(home, "discarded", reason="price")
    after = decide(home, "to_contact")
    assert (after["label"], after["reason"], after["reason_label"]) == ("à contacter", None, None)
    assert store.decisions.get(home).choice == "to_contact"


def test_two_decisions_sent_together_are_written_in_their_order(add, client, store, monkeypatch):
    """A page that closes sends the last wish without waiting for the answer to the one before."""
    home, save, overtaken = add(), store.decisions.save, threading.Event()

    def slow(estate, decision):
        if decision.choice == "visited":
            overtaken.wait(0.5)
        else:
            overtaken.set()
        return save(estate, decision)

    monkeypatch.setattr(store.decisions, "save", slow)
    with ThreadPoolExecutor() as pool:
        for choice in ("visited", "given_up"):
            pool.submit(client.put, f"/api/estates/{home}/decision", json={"choice": choice})
            time.sleep(0.1)
    assert store.decisions.get(home).choice == "given_up"


def test_a_note_outlives_every_choice_until_another_one_comes(add, decide, store):
    home = add()
    decide(home, "to_contact", note="Rappeler lundi")
    assert decide(home, "visit_planned")["note"] == "Rappeler lundi"
    assert decide(home, "discarded", note=None)["note"] == "Rappeler lundi"
    assert decide(home, "visited", note="Très lumineux")["note"] == "Très lumineux"
    assert decide(home, "visited", note="")["note"] == ""
    assert store.decisions.get(home).note == ""


def test_writing_a_note_does_not_move_the_property_in_the_list(add, decide, clock):
    home = add()
    decide(home, "to_contact")
    clock.computer_sleeps(HOUR)
    after = decide(home, "to_contact", note="Rappeler lundi")
    assert from_text(after["decided_at"]) == START
    assert from_text(decide(home, "visited")["decided_at"]) == START + HOUR


@pytest.mark.parametrize("choice", [one for one in Choice if one is not Choice.DISCARDED])
def test_a_reason_only_goes_with_a_discarded_property(add, client, store, choice):
    home = add()
    wanted = {"choice": choice, "reason": "price"}
    response = client.put(f"/api/estates/{home}/decision", json=wanted)
    assert response.status_code == 422
    assert response.json()["message"].startswith("Un motif ne va qu'avec un bien écarté.")
    assert store.decisions.get(home) is None


def test_a_heart_goes_with_every_step_and_moves_nothing(add, decide, clock):
    home = add()
    assert decide(home, "to_contact", loved=True)["loved"]
    clock.computer_sleeps(HOUR)
    steps = [one for one in Choice if one is not Choice.DISCARDED]
    assert all(decide(home, choice)["loved"] for choice in steps)  # nothing said of it
    before = decide(home, "visited", note="Très lumineux")
    clock.computer_sleeps(HOUR)
    assert decide(home, "visited", loved=False) == before | {"loved": False}


def test_a_home_that_was_discarded_has_no_heart(add, decide, client, store):
    home = add()
    decide(home, "visited", loved=True)
    wanted = {"choice": "discarded", "loved": True}
    refused = client.put(f"/api/estates/{home}/decision", json=wanted)
    assert refused.status_code == 422
    assert refused.json()["message"].startswith("Un bien écarté n'a pas de cœur.")
    assert store.decisions.get(home).choice == "visited"
    assert not decide(home, "discarded")["loved"]
    assert not decide(home, "to_contact")["loved"]  # it does not come back by itself


def test_there_is_nothing_to_decide_about_an_unknown_property(client):
    response = client.put("/api/estates/42/decision", json={"choice": "visited"})
    assert response.status_code == 404
    assert response.json()["message"].startswith("Ce bien n'existe plus.")


def test_an_old_page_says_where_its_choice_went(add, decide, store):
    """This home was put with another one since. The next request can go to the right one."""
    home, address = add(), add()
    put_together(store, home, address)
    assert decide(address, "to_contact")["id"] == home
    assert store.decisions.get(home).choice == "to_contact"


def test_an_old_page_does_not_replace_a_choice_that_it_does_not_show(add, decide, client, store):
    home, address = add(), add()
    decide(home, "visit_planned", note="Samedi, 10 h")
    before = store.decisions.get(home)
    put_together(store, home, address)
    wanted = {"choice": "discarded", "note": "Non."}
    for response in (
        client.put(f"/api/estates/{address}/decision", json=wanted),
        client.delete(f"/api/estates/{address}/decision"),
    ):
        assert response.status_code == 409
        assert response.json()["message"] == (
            "Vous avez déjà trié ce bien, vu dans une autre annonce : « visite prévue »."
            " Rechargez la page."
        )
    assert store.decisions.get(home) == before


@pytest.mark.parametrize("wrong", [{"choice": "bought"}, {"choice": "visited", "note": "a" * 5001}])
def test_a_misshapen_decision_changes_nothing(add, client, store, wrong):
    home = add()
    assert client.put(f"/api/estates/{home}/decision", json=wrong).status_code == 422
    assert store.decisions.get(home) is None


def test_undone_a_property_is_to_sort_again(add, decide, client, search_id):
    home = add()

    def to_sort() -> list[int]:
        inbox = client.get(f"/api/searches/{search_id}/inbox").json()
        return [card["id"] for card in inbox["estates"]]

    decide(home, "discarded")
    assert to_sort() == []
    assert client.delete(f"/api/estates/{home}/decision").status_code == 204
    assert to_sort() == [home]
    assert client.delete(f"/api/estates/{home}/decision").status_code == 204  # nothing left to undo
