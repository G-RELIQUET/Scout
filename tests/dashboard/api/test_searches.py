"""« Ma recherche »: its form, what is accepted, and what the loop is told."""

import pytest

from scout.core.criteria import (
    CRITERIA,
    Between,
    Commune,
    Communes,
    Criterion,
    Level,
    OneOf,
    Place,
    TravelMode,
    TravelTime,
    Within,
)
from scout.core.decision import Choice, Decision
from tests.fakes import NANTES, START, a_search

NBSP = "\u202f"
REQUIRED, WISHED, IGNORED = Level.REQUIRED, Level.WISHED, Level.IGNORED
REZE, ORVAULT = Commune("44143", "Rezé", "44400"), Commune("44114", "Orvault", "44700")
PLACE = {"label": "Nantes", "latitude": 47.23, "longitude": -1.54, "insee": "44109"}
OFFERED = [key for key in CRITERIA if key != "transaction"]  # Scout only knows sales


@pytest.fixture
def form(client) -> dict[str, dict]:
    return {criterion["key"]: criterion for criterion in client.get("/api/criteria").json()}


@pytest.fixture
def send(client):
    """Save a search as the page does. Returns the answer."""

    def save(search: dict, expected: int = 201) -> dict:
        response = client.post("/api/searches", json=search)
        assert response.status_code == expected, response.text
        return response.json()

    return save


def filled_in(criterion: dict) -> dict:
    """A setting in the shape that ``CriterionForm`` promises for this criterion."""
    options = sorted(option["value"] for option in criterion["options"])
    floors = {"minimum": 1, "maximum": None, "not_ground_floor": False, "top_floor": False}
    return {
        "between": {"minimum": None, "maximum": None} | dict.fromkeys(criterion["bounds"], 80),
        "present": {"minimum": 80 if criterion["bounds"] else None},
        "one_of": {"values": options},
        "none_of": {"values": options},
        "worst_class": {"worst": options[-1] if options else None},
        "wanted_or_refused": {"wanted": True},
        "floor_range": floors,
        "from_floor": {"floor": 2},
        "communes": {"communes": [{"insee": "44109", "name": "Nantes", "postcode": "44000"}]},
        "within": {"center": PLACE, "kilometers": 15},
        "travel_time": {"to": PLACE, "minutes": 30, "by": "walk"},
        "words": {"required": ["véranda"], "forbidden": []},
    }[criterion["setting"]]


# --- The form -------------------------------------------------------------------


def test_the_form_offers_every_criterion_in_the_order_of_the_sections(form):
    assert list(form) == OFFERED
    groups = [criterion["group"] for criterion in form.values()]
    assert groups == sorted(groups, key=groups.index)


def test_the_form_says_how_to_ask_each_criterion(form):
    assert form["kind"] == {
        "key": "kind",
        "label": "Type de bien",
        "group": "Projet",
        "setting": "one_of",
        "options": [
            {"value": "house", "label": "maison"},
            {"value": "apartment", "label": "appartement"},
            {"value": "land", "label": "terrain"},
            {"value": "building", "label": "immeuble"},
        ],
        "bounds": [],
        "unit": "",
        "ready": True,
        "strict": True,
    }
    garden = form["garden"]
    assert (garden["setting"], garden["bounds"], garden["unit"]) == ("present", ["minimum"], "m²")
    assert form["price"]["bounds"] == ["minimum", "maximum"]
    assert [option["value"] for option in form["energy_class"]["options"]] == list("ABCDEFG")


def test_the_form_says_what_scout_cannot_judge_yet(form):
    later = {key for key, criterion in form.items() if not criterion["ready"]}
    # Only the descriptions tell the first two.
    assert later == {"single_level", "views", "travel_time", "risks", "market_gap"}


def test_the_form_offers_to_be_strict_only_where_it_changes_something(form):
    """Until Claude reads the descriptions, one that may settle it is never held against it."""
    assert {key for key, criterion in form.items() if criterion["strict"]} == {
        *("kind", "cities", "radius", "excluded_cities"),
        *("price", "price_drop", "seller", "with_photos", "age"),
    }


@pytest.mark.parametrize("key", OFFERED)
def test_what_the_form_sends_for_each_criterion_is_understood(form, send, store, key):
    criterion = {"key": key, "level": "required", "strict": True, "setting": filled_in(form[key])}
    basis = [other for other in a_search().to_plain()["criteria"] if other["key"] != key]
    answer = send({"name": "Essai", "criteria": [*basis, criterion]})
    assert answer["search"]["criteria"] == [*basis, criterion]
    assert store.searches.get(answer["search"]["id"]).problems() == []


# --- Saving, replacing, deleting ------------------------------------------------


def test_a_new_search_is_saved_and_the_loop_is_told(send, store):
    wanted = a_search(wishes=("au calme",)).to_plain()
    answer = send(wanted)
    (changed,) = store.controls.waiting()  # the loop decides whether to go and look
    summary = f"Maison, Nantes, 350{NBSP}000{NBSP}€ maximum"
    assert answer == {
        "search": {"id": 1, "summary": summary} | wanted,
        "control": changed.id,
    }
    assert store.searches.get(1) == a_search(wishes=("au calme",))
    assert (changed.kind, changed.payload) == ("search_changed", {"search_id": 1})


def test_a_search_that_cannot_run_is_refused_with_everything_to_fix(send, store):
    answer = send({"name": " ", "criteria": []}, expected=422)
    assert answer["problems"] == [
        {"key": "name", "text": "Donnez un nom à cette recherche."},
        {"key": "kind", "text": "Indiquez au moins un type de bien."},
        {"key": "cities", "text": "Indiquez une ville ou un rayon, en « obligatoire »."},
        {"key": "price", "text": "Indiquez un prix maximum."},
    ]
    assert answer["message"] == answer["problems"][0]["text"]
    assert store.searches.all() == store.controls.waiting() == []


@pytest.mark.parametrize("key", ["cities", "excluded_cities"])
def test_a_file_that_names_an_unknown_town_is_refused(send, store, key):
    """Nothing would ever be found there, and nothing would say why."""
    places = Communes((Commune("44109", "Nantes", "44000"), Commune("99999", "Ys", "29000")))
    lost = a_search(Criterion(key, REQUIRED, places)).to_plain()
    text = (
        "Scout ne connaît pas la commune « Ys » (99999)."
        " Retirez-la, puis choisissez-la de nouveau dans la liste."
    )
    assert send(lost, expected=422)["problems"] == [{"key": key, "text": text}]
    assert store.searches.all() == []


@pytest.mark.parametrize(
    "wrong",
    [
        {"key": "colour", "level": "wished", "setting": {}},
        {"key": "rooms", "level": "wished", "setting": {"minimum": "trois"}},
        {"key": "rooms", "level": "wished", "setting": {"exactly": 3}},
    ],
)
def test_a_file_that_scout_cannot_read_is_refused(send, store, wrong):
    search = a_search().to_plain()
    answer = send(search | {"criteria": [*search["criteria"], wrong]}, expected=422)
    assert answer["message"].startswith("Cette recherche est illisible.")
    assert store.searches.all() == []


def test_a_search_is_replaced_under_the_same_number(client, send, store, search_id):
    dearer = a_search(Criterion("price", REQUIRED, Between(maximum=400_000)), active=False)
    response = client.put(f"/api/searches/{search_id}", json=dearer.to_plain())
    assert (response.status_code, response.json()["search"]["active"]) == (200, False)
    assert store.searches.all() == [dearer]
    (changed,) = store.controls.waiting()
    assert (changed.kind, changed.payload) == ("search_changed", {"search_id": search_id})
    assert response.json()["control"] == changed.id


def test_a_replacement_that_cannot_run_leaves_the_search_as_it_was(client, store, search_id):
    response = client.put(f"/api/searches/{search_id}", json={"name": "Vide", "criteria": []})
    assert (response.status_code, len(response.json()["problems"])) == (422, 3)
    assert store.searches.all() == [a_search()]
    assert store.controls.waiting() == []


def test_an_unknown_search_is_not_replaced(client, store):
    response = client.put("/api/searches/42", json=a_search().to_plain())
    assert response.status_code == 404
    assert response.json()["message"].startswith("Cette recherche n'existe plus.")
    assert store.searches.all() == store.controls.waiting() == []


def test_a_deleted_search_takes_its_verdicts_and_leaves_the_rest(client, add, store, search_id):
    home = add()
    store.decisions.save(home, Decision(choice=Choice.VISITED, decided_at=START))
    assert client.delete(f"/api/searches/{search_id}").status_code == 204
    assert client.get("/api/searches").json() == []
    estate = store.board.estate(home)
    assert (estate.verdicts, estate.decision.choice) == ({}, Choice.VISITED)
    assert store.controls.waiting() == []  # the loop has nothing to look at again
    assert client.delete(f"/api/searches/{search_id}").status_code == 204


def test_searches_come_in_the_order_they_were_created(client, send):
    for name in ("Pour nous", "Pour Alix", "Investir"):
        send(a_search(name=name).to_plain())
    names = [search["name"] for search in client.get("/api/searches").json()]
    assert names == ["Pour nous", "Pour Alix", "Investir"]


def test_an_exported_search_can_be_imported(client, send, form):
    every = [
        {"key": key, "level": "wished", "strict": False, "setting": filled_in(criterion)}
        for key, criterion in form.items()
        if key not in ("kind", "cities", "price")
    ]
    search = a_search(wishes=("lumineux", "au calme"), active=False).to_plain()
    send(search | {"criteria": [*search["criteria"], *every]})
    (exported,) = client.get("/api/searches").json()
    shown_only = {"id", "summary"}
    imported = send({name: value for name, value in exported.items() if name not in shown_only})
    assert imported["search"] == exported | {"id": 2}


# --- The search in a few words --------------------------------------------------


def within(label: str) -> Within:
    return Within(Place(label, 47.2, -1.5), 15)


@pytest.mark.parametrize(
    ("criteria", "summary"),
    [
        (
            [
                Criterion("kind", REQUIRED, OneOf(frozenset({"land", "house"}))),
                Criterion("cities", REQUIRED, Communes((NANTES, REZE, ORVAULT))),
            ],
            f"Maison ou terrain, Nantes et 2 autres communes, 350{NBSP}000{NBSP}€ maximum",
        ),
        (
            [
                Criterion("kind", REQUIRED, OneOf(frozenset({"land", "house", "apartment"}))),
                Criterion("cities", REQUIRED, Communes((NANTES, REZE))),
                Criterion("price", REQUIRED, Between(150_000, 250_000)),
            ],
            f"Maison, appartement ou terrain, Nantes et Rezé, de 150{NBSP}000{NBSP}€"
            f" à 250{NBSP}000{NBSP}€",
        ),
        (
            [
                Criterion("cities", IGNORED, Communes((NANTES,))),
                Criterion("radius", REQUIRED, within("Nantes")),
                Criterion("rooms", REQUIRED, Between(4)),
            ],
            f"Maison, à 15{NBSP}km de Nantes, 350{NBSP}000{NBSP}€ maximum · pièces : 4 minimum",
        ),
        (
            [Criterion("radius", REQUIRED, within("Angers"))],
            f"Maison, Nantes ou à 15{NBSP}km d'Angers, 350{NBSP}000{NBSP}€ maximum",
        ),
        (
            [
                Criterion("cities", WISHED, Communes((NANTES,))),
                Criterion(
                    "travel_time",
                    REQUIRED,
                    TravelTime(Place("Le Mans", 48, 0.2), 90, TravelMode.CAR),
                ),
            ],
            f"Maison, à 1\u00a0h\u00a030 du Mans en voiture, 350{NBSP}000{NBSP}€ maximum",
        ),
        (
            [
                Criterion(
                    "travel_time",
                    REQUIRED,
                    TravelTime(Place("Rezé", 47, -1.5), 20, TravelMode.WALK),
                )
            ],
            f"Maison, Nantes, à 20\u00a0minutes de Rezé à pied, 350{NBSP}000{NBSP}€ maximum",
        ),
    ],
)
def test_a_search_is_summed_up_by_what_it_requires(client, store, criteria, summary):
    store.searches.save(a_search(*criteria), START)
    assert [search["summary"] for search in client.get("/api/searches").json()] == [summary]
