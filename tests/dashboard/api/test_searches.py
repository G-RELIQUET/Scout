"""« Ma recherche »: its form, what is accepted, and what the loop is told."""

import logging

import pytest

from scout.brain.understand_search import TASK
from scout.core.criteria import (
    CRITERIA,
    MINUTES,
    Between,
    Commune,
    Communes,
    Criterion,
    Level,
    OneOf,
    Place,
    Present,
    TravelMode,
    Trip,
    Within,
)
from scout.core.decision import Choice, Decision
from scout.core.errors import (
    TRIES_AGAIN,
    BrainReplyError,
    BudgetReachedError,
    ClaudeMissingError,
    ClaudeSignedOutError,
    NotNowError,
)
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
    }
    garden = form["garden"]
    assert (garden["setting"], garden["bounds"], garden["unit"]) == ("present", ["minimum"], "m²")
    assert form["price"]["bounds"] == ["minimum", "maximum"]
    assert [option["value"] for option in form["energy_class"]["options"]] == list("ABCDEFG")


def test_scout_can_judge_every_criterion_of_the_form(form):
    assert [key for key, criterion in form.items() if not criterion["ready"]] == []


def test_the_form_says_how_to_ask_for_a_trip(client):
    form = client.get("/api/trips").json()
    assert form["most"] == 5
    assert [option["value"] for option in form["minutes"]] == list(map(str, MINUTES))
    assert {"value": "20", "label": "20\u00a0min"} in form["minutes"]
    assert {"value": "75", "label": "1\u00a0h\u00a015"} in form["minutes"]
    assert form["by"] == [
        {"value": "car", "label": "En voiture"},
        {"value": "walk", "label": "À pied"},
    ]


TRIP = {
    "name": "Travail",
    "to": PLACE | {"insee": None},
    "by": "walk",
    "minutes": 30,
    "level": "wished",
    "strict": False,
}


def test_a_trip_comes_back_as_it_was_sent(send, store):
    plain = a_search().to_plain()
    answer = send(plain | {"trips": [TRIP]})
    assert answer["search"]["trips"] == [TRIP]
    (trip,) = store.searches.get(answer["search"]["id"]).trips
    assert (trip.name, trip.by, trip.minutes, trip.level) == ("Travail", "walk", 30, "wished")


def test_a_trip_without_a_limit_is_only_shown(send):
    said = {"name": "Parents", "to": PLACE}
    (trip,) = send(a_search().to_plain() | {"trips": [said]})["search"]["trips"]
    assert (trip["by"], trip["minutes"], trip["level"]) == ("car", None, "ignored")


@pytest.mark.parametrize(
    ("wrong", "key", "said"),
    [
        ({"name": ""}, "trip:0", "Donnez un nom à ce trajet"),
        ({"minutes": 22}, "trip:0", "choisissez une durée de la liste"),
        ({"minutes": None}, "trip:0", "indiquez la durée à ne pas dépasser"),
    ],
)
def test_a_trip_that_can_t_be_measured_is_refused(send, store, wrong, key, said):
    body = send(a_search().to_plain() | {"trips": [TRIP | wrong]}, expected=422)
    assert [problem["key"] for problem in body["problems"]] == [key]
    assert said in body["message"]
    assert store.searches.all() == []


@pytest.mark.parametrize(
    "wrong", [{"to": {"label": "Nantes"}}, {"by": "train"}, {"level": "maybe"}, {"mail": "x"}]
)
def test_a_trip_outside_the_format_is_refused(client, store, wrong):
    sent = a_search().to_plain() | {"trips": [TRIP | wrong]}
    assert client.post("/api/searches", json=sent).status_code in (400, 422)
    assert store.searches.all() == []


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
        {"key": "cities", "text": "Indiquez une ville, un rayon ou un trajet, en « obligatoire »."},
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
    ],
)
def test_a_search_is_summed_up_by_what_it_requires(client, store, criteria, summary):
    store.searches.save(a_search(*criteria), START)
    assert [search["summary"] for search in client.get("/api/searches").json()] == [summary]


def test_only_the_trips_that_must_be_short_are_summed_up(client, store):
    place = Place("Rezé", 47.18, -1.55)
    trips = (
        Trip("Travail", place, TravelMode.CAR, 75, REQUIRED),
        Trip("École", place, TravelMode.WALK, 20, REQUIRED),
        Trip("Parents", place, TravelMode.CAR, 45, WISHED),
        Trip("Mer", place),
    )
    nowhere = Criterion("cities", IGNORED, Communes((NANTES,)))
    garden = Criterion("garden", REQUIRED, Present())
    store.searches.save(a_search(nowhere, garden, trips=trips), START)
    (search,) = client.get("/api/searches").json()
    assert search["summary"] == (
        f"Maison, 350{NBSP}000{NBSP}€ maximum · Travail : 1\u00a0h\u00a015 en voiture"
        " · École : 20\u00a0min à pied · jardin"
    )


# --- A sentence turned into a form ----------------------------------------------

SENTENCE = "Maison à Nantes, 350 000 € maximum, si possible un jardin, au calme, avant juin"
ANSWER = {
    "criteria": {
        "kind": {"level": "required", "setting": {"values": ["house"]}},
        "cities": {"level": "required", "setting": {"towns": [{"name": "Nantes"}]}},
        "price": {"level": "required", "setting": {"maximum": 350_000}},
        "garden": {"level": "wished", "setting": {}},
    },
    "trips": [],
    "wishes": ["au calme"],
    "unclear": ["avant juin"],
}
NOTHING = {"criteria": {}, "trips": [], "wishes": [], "unclear": []}


def test_a_sentence_fills_a_form_that_the_user_can_then_save(client, outside, send, store):
    outside.brain.answers.append(ANSWER)
    response = client.post("/api/searches/understand", json={"text": f"  {SENTENCE}\n"})
    assert response.status_code == 200, response.text
    form = a_search(
        Criterion("garden", WISHED, Present()), name="", wishes=("au calme",)
    ).to_plain()
    assert response.json() == {
        "search": form,
        "unclear": ["« avant juin » : aucun critère ne correspond."],
    }
    (question,) = outside.brain.asked
    assert (question["task"], question["prompt"]) == (TASK, SENTENCE)
    assert question["model"] == "sonnet"  # of ``scout.yaml``, for what needs some judgment
    # Nothing is saved, and the loop is not told, before the user has checked it.
    assert store.searches.all() == store.controls.waiting() == []
    assert send(response.json()["search"] | {"name": "Maison à Nantes"})["search"]["id"] == 1


def test_a_sentence_that_says_nothing_gives_an_empty_form(client, outside):
    outside.brain.answers.append(NOTHING | {"unclear": ["bla bla"]})
    answer = client.post("/api/searches/understand", json={"text": "bla bla"}).json()
    empty = {"name": "", "active": True, "wishes": [], "trips": [], "criteria": []}
    assert answer["search"] == empty
    assert answer["unclear"] == ["« bla bla » : aucun critère ne correspond."]


@pytest.mark.parametrize("sent", [{"text": ""}, {"text": " \n "}, {"text": "a" * 1_001}, {}])
def test_a_sentence_is_neither_empty_nor_endless(client, outside, sent):
    response = client.post("/api/searches/understand", json=sent)
    assert response.status_code == 422
    assert response.json()["message"].startswith("Scout n'a pas compris")
    assert outside.brain.asked == []


def test_the_longest_sentence_is_read(client, outside):
    outside.brain.answers.append(NOTHING)
    response = client.post("/api/searches/understand", json={"text": "é" * 1_000})
    assert (response.status_code, len(outside.brain.asked[0]["prompt"])) == (200, 1_000)


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (
            BudgetReachedError("Limite atteinte. Il reprendra tout seul après la remise à zéro."),
            "Votre consommation Claude a atteint la limite fixée pour Scout, qui vous laisse le"
            " reste. Remplissez le formulaire vous-même, ou réessayez après la remise à zéro.",
        ),
        (
            ClaudeMissingError("Claude Code est introuvable sur cet ordinateur."),
            "Claude Code est introuvable sur cet ordinateur.",
        ),
        (
            ClaudeSignedOutError("Claude Code n'est relié à aucun compte."),
            "Claude Code n'est relié à aucun compte.",
        ),
        (
            NotNowError(f"Jauge illisible. {TRIES_AGAIN} Vérifiez votre connexion Internet."),
            "Jauge illisible. Vérifiez votre connexion Internet.",
        ),
        (
            BrainReplyError(f"Claude n'a pas répondu à temps. {TRIES_AGAIN}"),
            "Claude n'a pas répondu à temps.",
        ),
    ],
)
def test_the_reason_why_claude_can_not_read_is_given(client, outside, error, said):
    """And nothing is promised: the loop tries again by itself, a sentence waits for its user."""
    outside.brain.answers.append(error)
    response = client.post("/api/searches/understand", json={"text": SENTENCE})
    assert response.status_code == 400
    assert response.json() == {"message": said, "problems": []}


def test_the_sentence_stays_out_of_the_log(client, outside, caplog):
    """Where someone wants to live is their own business."""
    caplog.set_level(logging.DEBUG)
    outside.brain.answers += [ANSWER, BudgetReachedError("La limite est atteinte.")]
    for text in (SENTENCE, SENTENCE, "Nantes " * 200):
        client.post("/api/searches/understand", json={"text": text})
    assert "La limite est atteinte." in caplog.text
    assert "Nantes" not in caplog.text and "avant juin" not in caplog.text
