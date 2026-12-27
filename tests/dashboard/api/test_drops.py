"""« Baisses de prix »: what the page is told, and what the user answers."""

from datetime import timedelta

import pytest

from scout.core.home import lowered as fallen
from scout.core.pairs import Comparison, Judge, Likeness

DAY = timedelta(days=1)
HOUSE = {"living_area": 112, "land_area": 812, "city": "Nantes"}


@pytest.fixture
def noted(store, clock):
    """What the loop does when it judges a home."""

    def note(home: int) -> None:
        listings = store.board.estate(home).listings
        found = {tuple(one.id for one in listings): fallen(listings)}
        store.drops.note(found, clock.now())

    return note


@pytest.fixture
def lowered(add, noted, clock):
    """A home found at 320 000 €, that asks 299 000 € after 74 days."""
    home = add(price=320_000, **HOUSE)
    clock.computer_sleeps(74 * DAY)
    assert add(price=299_000, options={"external_id": "A1"}, **HOUSE) == home
    noted(home)
    return home


@pytest.fixture
def pair(add, store, clock):
    """One that is gone, and one that came later for less, and that looks like it."""
    was = add(price=320_000, **HOUSE)
    clock.computer_sleeps(20 * DAY)
    store.listings.close(store.board.estate(was).listings[0].id, clock.now())
    clock.computer_sleeps(10 * DAY)
    back = add(price=299_000, **HOUSE)
    one, other = (store.board.estate(home).listings[0] for home in (was, back))
    unsure = Comparison(Likeness.UNSURE, ("même terrain de 812 m²",), 0.4)
    store.homes.settle(one, other, unsure, Judge.RULES, clock.now())
    return was, back


def page(client):
    return client.get("/api/drops").json()


def test_nothing_went_down_yet(client, add):
    add(price=320_000)
    assert page(client) == {"estates": [], "total": 0, "maybe": []}
    assert client.get("/api/status").json()["new_drops"] == 0


def test_a_home_that_costs_less_is_told_with_what_it_lost(client, lowered):
    answer = page(client)
    (home,) = answer["estates"]
    assert (answer["total"], home["id"], home["is_new"]) == (1, lowered, True)
    assert (home["previous_price"], home["price"]) == (320_000, 299_000)
    assert home["says"] == "Au lieu de 320\u202f000\u202f€, soit −6,6\u202f%"
    assert home["clues"] == ["En vente depuis 74\u00a0jours"]
    assert client.get("/api/status").json()["new_drops"] == 1


def seen(client):
    """What the page sends once it has shown what it was told."""
    homes = [{key: one[key] for key in ("id", "dropped_at")} for one in page(client)["estates"]]
    return client.post("/api/drops/seen", json={"homes": homes})


def test_once_seen_it_is_no_longer_news(client, lowered):
    assert seen(client).status_code == 204
    assert client.get("/api/status").json()["new_drops"] == 0
    (home,) = page(client)["estates"]
    assert not home["is_new"]


def test_the_second_drop_is_told_as_such(client, add, noted, clock, lowered):
    clock.computer_sleeps(DAY)
    add(price=285_000, options={"external_id": "A1"}, **HOUSE)
    noted(lowered)
    (home,) = page(client)["estates"]
    assert home["clues"][0] == "2ᵉ baisse"
    assert (home["previous_price"], home["price"]) == (299_000, 285_000)


def test_its_page_tells_the_whole_story_of_its_price(client, add, noted, clock, lowered):
    clock.computer_sleeps(DAY)
    add(price=285_000, options={"external_id": "A1"}, **HOUSE)
    bargain = client.get(f"/api/estates/{lowered}").json()["bargain"]
    assert bargain["says"] == (
        "35\u202f000\u202f€ de moins que son prix le plus haut, soit −10,9\u202f%"
    )
    assert [(step["price"], step["words"]) for step in bargain["steps"]] == [
        (320_000, "Premier prix vu par Scout"),
        (299_000, "Prix baissé de 21\u202f000\u202f€ (−6,6\u202f%)"),
        (285_000, "Prix baissé de 14\u202f000\u202f€ (−4,7\u202f%)"),
    ]
    assert bargain["clues"] == ["2 baisses de prix", "En vente depuis 75\u00a0jours"]


def test_a_home_that_has_just_come_has_nothing_to_negotiate(client, add, clock):
    home = add(price=320_000)
    assert client.get(f"/api/estates/{home}").json()["bargain"] is None
    clock.computer_sleeps(60 * DAY)
    assert client.get(f"/api/estates/{home}").json()["bargain"] == {
        "says": None,
        "steps": [],
        "clues": ["En vente depuis 60\u00a0jours"],
    }


def test_what_was_there_before_scout_has_been_so_for_longer(client, add, clock):
    home = add(price=320_000, stock=True)
    clock.computer_sleeps(60 * DAY)
    (clue,) = client.get(f"/api/estates/{home}").json()["bargain"]["clues"]
    assert clue == "En vente depuis au moins 60\u00a0jours"


def test_a_home_no_longer_for_sale_has_nothing_to_negotiate(client, store, clock, lowered):
    store.listings.close(store.board.estate(lowered).listings[0].id, clock.now())
    assert client.get(f"/api/estates/{lowered}").json()["bargain"] is None


def test_scout_asks_whether_it_is_the_same_home(client, pair):
    was, back = pair
    answer = page(client)
    (doubt,) = answer["maybe"]
    assert (answer["total"], doubt["was"]["id"], doubt["now"]["id"]) == (0, was, back)
    assert doubt["says"] == "21\u202f000\u202f€ de moins, soit −6,6\u202f%"
    assert doubt["reasons"] == ["même terrain de 812 m²"]
    assert client.get("/api/status").json()["new_drops"] == 0  # nothing is claimed


def test_it_is_the_same_home(client, pair):
    was, _ = pair
    listing = page(client)["maybe"][0]["listing_id"]
    answer = client.put(f"/api/estates/{was}/listings/{listing}")
    home = answer.json()["id"]
    after = page(client)
    assert after["maybe"] == []
    assert [one["id"] for one in after["estates"]] == [home]
    assert after["estates"][0]["clues"] == [
        "Remis en vente",
        "Première annonce il y a 30\u00a0jours",
    ]
    bargain = client.get(f"/api/estates/{home}").json()["bargain"]
    assert bargain["steps"][1]["words"] == (
        "Remis en vente pour 21\u202f000\u202f€ de moins (−6,6\u202f%)"
    )


def test_they_are_two_homes(client, pair):
    was, back = pair
    assert client.post(f"/api/estates/{back}/others/{was}").status_code == 204
    assert page(client) == {"estates": [], "total": 0, "maybe": []}
    refused = client.post(f"/api/estates/{back}/others/{back}")
    assert (refused.status_code, "Rechargez" in refused.text) == (404, True)


def test_nothing_is_asked_when_it_costs_as_much(client, add, store, clock, pair):
    _, back = pair
    name = store.board.estate(back).listings[0].external_id
    add(price=319_500, options={"external_id": name}, **HOUSE)
    assert page(client)["maybe"] == []


def test_another_agency_a_little_cheaper_does_not_look_like_a_drop(client, add, join, clock):
    home = add(price=300_000, **HOUSE)
    clock.computer_sleeps(9 * DAY)
    join(home, add(price=298_500, options={"source": "autre"}, **HOUSE), Judge.RULES)
    card = client.get(f"/api/estates/{home}").json()["card"]
    assert (card["price"], card["previous_price"]) == (298_500, None)


def test_refused_once_more_it_has_to_cost_less_than_today(client, add, noted, clock, lowered):
    address = f"/api/estates/{lowered}/decision"
    refused = {"choice": "discarded", "reason": "price"}
    client.put(address, json={**refused, "note": "Travaux à prévoir"})
    assert page(client)["estates"] == []  # it is, for this price
    clock.computer_sleeps(DAY)
    add(price=289_000, options={"external_id": "A1"}, **HOUSE)
    noted(lowered)
    assert [one["id"] for one in page(client)["estates"]] == [lowered]
    clock.computer_sleeps(DAY)
    assert client.put(address, json=refused).json()["note"] == "Travaux à prévoir"
    assert page(client)["estates"] == []
    clock.computer_sleeps(DAY)
    add(price=279_000, options={"external_id": "A1"}, **HOUSE)
    noted(lowered)
    assert [one["id"] for one in page(client)["estates"]] == [lowered]


def test_a_note_written_on_a_refused_home_does_not_refuse_it_again(client, lowered, clock):
    address = f"/api/estates/{lowered}/decision"
    refused = {"choice": "discarded", "reason": "price"}
    first = client.put(address, json=refused).json()["decided_at"]
    clock.computer_sleeps(DAY)
    assert client.put(address, json={**refused, "note": "Vu"}).json()["decided_at"] == first


def test_the_cheapest_listing_gone_is_not_a_price_that_goes_up(client, add, join, store, clock):
    home = add(price=300_000, **HOUSE)
    clock.computer_sleeps(9 * DAY)
    cheaper = add(price=285_000, options={"source": "autre"}, **HOUSE)
    listing = store.board.estate(cheaper).listings[0].id
    join(home, cheaper, Judge.RULES)
    clock.computer_sleeps(9 * DAY)
    store.listings.close(listing, clock.now())
    answer = client.get(f"/api/estates/{home}").json()
    assert (answer["card"]["price"], answer["card"]["previous_price"]) == (300_000, None)


def test_a_dearer_listing_that_remains_is_not_said_to_have_gone_up(client, add, join, store, clock):
    home = add(price=300_000, **HOUSE)
    clock.computer_sleeps(9 * DAY)
    cheaper = add(price=285_000, options={"source": "autre"}, **HOUSE)
    listing = store.board.estate(cheaper).listings[0].id
    join(home, cheaper, Judge.RULES)
    clock.computer_sleeps(60 * DAY)
    store.listings.close(listing, clock.now())
    words = [one["words"] for one in client.get(f"/api/estates/{home}").json()["bargain"]["steps"]]
    assert not [one for one in words if "monté" in one]


def test_two_agencies_side_by_side_are_not_asked_about(client, add, store, clock):
    """The second one came while the first was still for sale: it was not put back."""
    was = add(price=320_000, **HOUSE)
    clock.computer_sleeps(5 * DAY)
    back = add(price=299_000, options={"source": "autre"}, **HOUSE)
    clock.computer_sleeps(15 * DAY)
    one, other = (store.board.estate(home).listings[0] for home in (was, back))
    store.listings.close(one.id, clock.now())
    unsure = Comparison(Likeness.UNSURE, ("même terrain de 812 m²",), 0.4)
    store.homes.settle(one, other, unsure, Judge.RULES, clock.now())
    assert page(client)["maybe"] == []
