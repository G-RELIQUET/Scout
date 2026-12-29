"""A sentence turned into a form: what Claude answers, and what Scout keeps of it."""

import asyncio
import logging
import time

import pytest

from scout.brain.prompts import instructions
from scout.brain.schemas import search_format
from scout.brain.understand_search import LONGEST, TASK, understand
from scout.core.criteria import (
    CRITERIA,
    Between,
    Commune,
    Communes,
    Criterion,
    Level,
    NoneOf,
    OneOf,
    Place,
    Present,
    Search,
    TravelMode,
    Trip,
    Within,
)
from scout.core.errors import BrainReplyError, BudgetReachedError
from scout.core.geo import load_towns
from tests.fakes import FakeBrain
from tests.patience import in_time

REQUIRED, WISHED = Level.REQUIRED, Level.WISHED
SENTENCE = "Maison à Rezé, 350 000 € maximum, si possible un jardin, au calme"
OFFERED = search_format()["properties"]["criteria"]["properties"]
BY_HAND = "Choisissez la ville dans le formulaire."
NOTHING = {"criteria": {}, "trips": [], "wishes": [], "unclear": []}


@pytest.fixture(scope="module")
def towns():
    return load_towns()


@pytest.fixture
def ask(towns):
    """Understand this sentence, for which Claude gives this answer."""

    def understood(answer=None, sentence=SENTENCE, *, strict=True, **parts):
        whole = NOTHING | parts if answer is None else answer
        brain = FakeBrain(whole, strict=strict)
        return asyncio.run(understand(brain, sentence, towns, model="sonnet"))

    return understood


def asked(level="required", **setting) -> dict:
    return {"level": level, "setting": setting}


def cities(*names) -> dict:
    return {"cities": asked(towns=[{"name": name} for name in names])}


def names(found, key="cities") -> list[str]:
    chosen = found.search.get(key)
    return [commune.name for commune in chosen.setting.communes] if chosen else []


# --- The question, and what may go wrong ---------------------------------------------------


def test_the_question_is_the_sentence_alone(towns):
    """The instructions go on the command line, which other programs of the computer can read."""
    brain = FakeBrain(NOTHING)
    asyncio.run(understand(brain, SENTENCE, towns, model="sonnet"))
    (question,) = brain.asked
    assert (question["task"], question["prompt"]) == (TASK, SENTENCE)
    assert (question["system"], question["schema"]) == (instructions(TASK), search_format())
    assert (question["model"], question["effort"]) == ("sonnet", "low")
    assert question["seconds"] <= 60  # someone is waiting


def test_a_sentence_fills_the_form(ask):
    found = ask(
        criteria={
            "price": asked(maximum=350_000),
            "garden": asked("wished"),
            "kind": asked(values=["house"]),
            **cities("Rezé"),
        },
        wishes=["au calme"],
    )
    assert found.search == Search(
        "",
        (  # in the order of the form
            Criterion("kind", REQUIRED, OneOf(frozenset({"house"}))),
            Criterion("cities", REQUIRED, Communes((Commune("44143", "Rezé", "44400"),))),
            Criterion("price", REQUIRED, Between(maximum=350_000)),
            Criterion("garden", WISHED, Present()),
        ),
        wishes=("au calme",),
    )
    assert found.unclear == ()
    assert [problem.key for problem in found.search.problems()] == ["name"]


@pytest.mark.parametrize(
    "error", [BudgetReachedError("La limite est atteinte."), BrainReplyError("Trop lent.")]
)
def test_what_stops_claude_is_said_as_it_is(towns, error):
    with pytest.raises(type(error), match=str(error)):
        asyncio.run(understand(FakeBrain(error), SENTENCE, towns, model="sonnet"))


@pytest.mark.parametrize(
    "wrong",
    [
        None,
        "Voici le formulaire.",
        {"criteria": {}, "wishes": [], "unclear": []},
        NOTHING | {"criteria": []},
        NOTHING | {"wishes": "au calme"},
        NOTHING | {"wishes": [3]},
        NOTHING | {"email": "a@b.example"},
        NOTHING | {"criteria": {"colour": asked()}},
        NOTHING | {"criteria": {"market_gap": asked(maximum=5)}},
        NOTHING | {"criteria": {"garden": asked("ignored")}},
        NOTHING | {"criteria": {"garden": {"level": "required"}}},
        NOTHING | {"criteria": {"rooms": asked(minimum="trois")}},
        NOTHING | {"criteria": {"rooms": asked(exactly=3)}},
        NOTHING | {"criteria": {"cities": asked(towns=["Rezé"])}},
        NOTHING | {"criteria": {"radius": asked(center="Rezé")}},
        NOTHING | {"trips": [{"to": "Rezé", "minutes": 20}]},
        NOTHING | {"trips": [{"name": "", "to": "Rezé", "by": "train", "level": "required"}]},
        NOTHING | {"trips": [{"name": "", "to": "Rezé", "by": "car", "level": "ignored"}]},
    ],
)
def test_an_answer_outside_the_format_is_refused_as_a_whole(ask, caplog, wrong):
    """Nothing of it can be trusted, and nothing of it goes to the log."""
    caplog.set_level(logging.DEBUG)
    with pytest.raises(BrainReplyError, match="Réessayez, ou remplissez") as caught:
        ask(wrong or [], strict=False)
    assert caught.value.__cause__ is None
    assert "Rezé" not in caplog.text and "trois" not in caplog.text


# --- Settings ----------------------------------------------------------------------------------


def example(key: str) -> dict:
    """A setting that the format allows, with everything in it."""
    spec = CRITERIA[key]
    options = [option.value for option in spec.options]
    return {
        "Between": dict.fromkeys(spec.bounds, 80),
        "Present": dict.fromkeys(spec.bounds, 80),
        "OneOf": {"values": options},
        "NoneOf": {"values": options},
        "WantedOrRefused": {"wanted": False},
        "FloorRange": {"minimum": 1, "maximum": 3, "not_ground_floor": True, "top_floor": True},
        "FromFloor": {"floor": 2},
        "WorstClass": {"worst": options[-1] if options else None},
        "Communes": {"towns": [{"name": "Rezé", "postcode": "44400"}, {"name": "Vertou"}]},
        "Within": {"center": "Rezé", "kilometers": 15},
        "Words": {"required": ["véranda"], "forbidden": ["lotissement"]},
    }[spec.setting.__name__]


@pytest.mark.parametrize("key", OFFERED)
def test_every_criterion_of_the_format_goes_into_the_form(ask, key):
    level = "wished" if key == "garden" else "required"
    found = ask(criteria={key: asked(level, **example(key))}, sentence="15 km")
    (criterion,) = found.search.criteria
    assert criterion.key == key
    assert criterion.level == level
    assert not criterion.strict
    assert Search.from_plain(found.search.to_plain()) == found.search
    assert not [one for one in found.search.problems() if "« " in one.text and " : " in one.text]


@pytest.mark.parametrize(
    ("key", "setting", "why"),
    [
        ("price", {"minimum": 300_000, "maximum": 200_000}, "le minimum dépasse le maximum."),
        ("rooms", {}, "indiquez une valeur."),
        ("garden", {"minimum": -5}, "la valeur ne peut pas être négative."),
        ("kind", {"values": []}, "choisissez au moins une valeur de la liste."),
        ("radius", {"center": "Rezé", "kilometers": 0}, "la distance doit dépasser zéro."),
        ("words", {"required": []}, "ajoutez au moins un mot."),
        ("excluded_cities", {"towns": []}, "ajoutez au moins une commune."),
    ],
)
def test_a_setting_that_the_form_refuses_is_left_out_and_said(ask, key, setting, why):
    found = ask(criteria={key: asked(**setting), "detached": asked("wished")})
    assert [criterion.key for criterion in found.search.criteria] == ["detached"]
    assert found.unclear == (f"« {CRITERIA[key].label} » : {why} Réglez ce critère vous-même.",)


def test_what_a_sentence_forgets_is_not_unclear(ask):
    """The form asks for it, as it does for whoever fills it by hand."""
    found = ask(criteria={"pool": asked(wanted=True)})
    assert found.unclear == ()
    assert [problem.key for problem in found.search.problems()] == [
        "name",
        "kind",
        "cities",
        "price",
    ]


def test_an_excluded_sale_and_a_hope_keep_their_level(ask):
    found = ask(
        criteria={
            "sale_forms": asked(values=["life_annuity"]),
            "kind": asked("wished", values=["house"]),
        }
    )
    assert found.search.criteria == (
        Criterion("kind", WISHED, OneOf(frozenset({"house"}))),
        Criterion("sale_forms", REQUIRED, NoneOf(frozenset({"life_annuity"}))),
    )


# --- Towns ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "known"),
    [
        ("Nantes", "Nantes"),
        ("st-herblain", "Saint-Herblain"),
        ("Lyon 3", "Lyon 3e Arrondissement"),
        ("Ancenis", "Ancenis-Saint-Géréon"),  # in everyone's mouth
        ("Meylan", "Meylan"),  # another one merged with its neighbour, and lost this name
        ("Barbechat", "Barbechat"),  # merged, and nobody else has this name
        ("« Rezé »,", "Rezé"),
    ],
)
def test_a_town_is_known_by_its_name(ask, name, known):
    found = ask(criteria=cities(name))
    assert names(found) == [known]
    assert found.unclear == ()


def test_a_town_keeps_its_postcode_and_the_one_of_the_town_it_joined(ask):
    chosen = ask(criteria=cities("Nantes", "Barbechat")).search.get("cities").setting.communes
    assert chosen == (Commune("44109", "Nantes", "44000"), Commune("44008", "Barbechat", "44450"))


@pytest.mark.parametrize(
    ("name", "said"),
    [
        (
            "Saint-Denis",
            "« Saint-Denis » : plusieurs communes possibles, Saint-Denis (97400), Saint-Denis"
            " (93200), Saint-Denis (11310)… Choisissez-la dans le formulaire.",
        ),
        (  # a village has this very name, and nobody thinks of it
            "Aix",
            "« Aix » : plusieurs communes possibles, Aix-en-Provence (13080), Aix-les-Bains"
            " (73100), Aix-Noulette (62160)… Choisissez-la dans le formulaire.",
        ),
        (
            "Trifouillis-les-Bains",
            "« Trifouillis-les-Bains » : Scout ne connaît aucune ville de ce nom. Choisissez le"
            " lieu dans le formulaire.",
        ),
    ],
)
def test_a_town_that_is_not_sure_is_never_chosen(ask, name, said):
    found = ask(criteria=cities(name), sentence=f"Maison à {name}")
    assert (found.search.criteria, found.unclear) == ((), (said,))


@pytest.mark.parametrize(
    ("name", "postcode"),
    [("La Rochelle", "17000"), ("Montreuil", "93100"), ("saint nazaire", "44600")],
)
def test_the_town_that_everyone_thinks_of_is_chosen_and_said(ask, name, postcode):
    """Its namesakes are villages. The user only has something to do when they meant one."""
    found = ask(criteria=cities(name), sentence=f"Maison à {name}")
    (town,) = found.search.get("cities").setting.communes
    assert town.postcode == postcode
    assert found.unclear == (
        f"« {name} » : Scout a choisi {town.name} ({postcode}), la plus peuplée. Changez-la si"
        " besoin.",
    )


@pytest.mark.parametrize(
    ("name", "code", "sentence", "known"),
    [
        ("Montreuil", "93100", "un T2 à Montreuil 93100", ["93048"]),
        ("Montreuil", "93100", "un T2 à Montreuil (93 100)", ["93048"]),
        ("Montreuil (93100)", "", "un T2 à Montreuil (93100)", ["93048"]),
        ("Montreuil", "93", "un T2 à Montreuil (93)", ["93048"]),
        ("Montreuil (93)", "", "un T2 à Montreuil (93)", ["93048"]),
        ("Saint-Denis", "93200", "un T2 à Saint-Denis", []),  # it comes from Claude, not the user
        ("Saint-Denis", "93", "un T2 à Saint-Denis, 193 000 €", []),
        ("Montreuil", "75", "un T2 à Montreuil (75)", []),
        ("Marseille", "13008", "un T2 à Marseille 13008", ["13208"]),
        ("Nantes", "44300", "un T2 à Nantes 44300", ["44109"]),
        ("Renne", "35000", "un T2 à Renne 35000", ["35238"]),  # the code says it
        ("", "44400", "un T2 dans le 44400", ["44143"]),
        ("Nantes", "49000", "un T2 à Nantes 49000", []),
        ("Ajaccio", "2a", "un T2 à Ajaccio (2A)", ["2A004"]),
    ],
)
def test_a_code_tells_towns_apart_when_the_user_wrote_it(ask, name, code, sentence, known):
    found = ask(
        criteria={"cities": asked(towns=[{"name": name, "postcode": code}])}, sentence=sentence
    )
    codes = [one.insee for each in found.search.criteria for one in each.setting.communes]
    assert codes == known
    assert len(found.unclear) == (not known)


def test_a_name_and_a_code_that_disagree_are_said(ask):
    towns = [{"name": "Nantes", "postcode": "49000"}]
    found = ask(criteria={"cities": asked(towns=towns)}, sentence="Maison à Nantes 49000")
    why = "ce nom et ce code ne vont pas ensemble."
    assert found.unclear == (f"« Nantes 49000 » : {why} {BY_HAND}",)


def test_the_towns_that_are_sure_stay_and_the_others_are_said(ask):
    found = ask(criteria=cities("Rezé", "Saint-Denis", "Vertou", "reze", "Ys"))
    assert names(found) == ["Rezé", "Vertou"]
    assert [line.split(" : ")[0] for line in found.unclear] == ["« Saint-Denis »", "« Ys »"]


def test_a_town_can_be_refused(ask):
    found = ask(criteria={"excluded_cities": asked(towns=[{"name": "Rezé"}])})
    assert names(found, "excluded_cities") == ["Rezé"]


# --- Distances -----------------------------------------------------------------------------------


def circle(towns, name: str, kilometers: float, level=REQUIRED) -> Criterion:
    (town,) = towns.named(name)
    center = Place(town.name, town.latitude, town.longitude, town.insee)
    return Criterion("radius", level, Within(center, kilometers))


def test_a_distance_starts_from_the_centre_of_the_town(ask, towns):
    found = ask(
        criteria={"radius": asked(center="Angers", kilometers=15)},
        sentence="Maison à 15 km d'Angers",
    )
    assert found.search.criteria == (circle(towns, "Angers", 15),)
    assert found.unclear == ()


@pytest.mark.parametrize(
    ("sentence", "kilometers", "shown"),
    [("Maison près d'Angers, 4 chambres", 10, "10"), ("Within 10 miles of Angers", 16.1, "16,1")],
)
def test_a_distance_that_the_user_did_not_write_is_said(ask, towns, sentence, kilometers, shown):
    found = ask(
        criteria={"radius": asked(center="Angers", kilometers=kilometers)}, sentence=sentence
    )
    assert found.search.criteria == (circle(towns, "Angers", kilometers),)
    assert found.unclear == (f"« Angers » : Scout a mis {shown} km autour, à changer si besoin.",)


def test_a_distance_around_an_unsure_place_is_left_out(ask):
    found = ask(
        criteria={"radius": asked(center="gare de Nantes", kilometers=3)},
        sentence="Maison à 3 km de la gare de Nantes",
    )
    assert found.search.criteria == ()
    (said,) = found.unclear
    assert said.startswith("« gare de Nantes, 3 km » : Scout ne connaît aucune ville de ce nom.")


# --- Trips ---------------------------------------------------------------------------------------

ADDRESS = "Scout a pris le centre de la commune. Donnez l'adresse exacte dans le formulaire."


def trip(name="travail", to="Rezé", by="car", level="required", **more) -> dict:
    return {"name": name, "to": to, "by": by, "level": level} | more


def test_a_trip_goes_from_the_center_of_its_town(ask, towns):
    found = ask(trips=[trip(minutes=30), trip("parents", "Angers", "walk", "wished", minutes=45)])
    work, home = towns.named("Rezé")[0], towns.named("Angers")[0]
    assert found.search.trips == (
        Trip(
            "Travail",
            Place("Rezé", work.latitude, work.longitude, work.insee),
            TravelMode.CAR,
            30,
            REQUIRED,
        ),
        Trip(
            "Parents",
            Place("Angers", home.latitude, home.longitude, home.insee),
            TravelMode.WALK,
            45,
            WISHED,
        ),
    )
    assert found.search.criteria == ()
    assert found.unclear == (
        f"« Travail, 30 min en voiture » : {ADDRESS}",
        f"« Parents, 45 min à pied » : {ADDRESS}",
    )
    assert not [one for one in found.search.problems() if one.key.startswith("trip")]


def test_a_trip_without_a_limit_only_shows_its_time(ask):
    (shown,) = ask(trips=[trip()]).search.trips
    assert (shown.minutes, shown.level) == (None, Level.IGNORED)


@pytest.mark.parametrize(
    ("asked_for", "kept"), [(22, 20), (23, 25), (65, 60), (68, 75), (3, 5), (240, 180)]
)
def test_a_time_that_scout_cannot_tell_becomes_the_closest_one(ask, asked_for, kept):
    found = ask(trips=[trip(minutes=asked_for)])
    assert [one.minutes for one in found.search.trips] == [kept]
    (said,) = found.unclear
    assert said == (
        f"« Travail, {asked_for} min en voiture » : Scout a mis {kept} min, la durée la plus"
        f" proche qu'il mesure. {ADDRESS}"
    )


@pytest.mark.parametrize("minutes", [0, -5])
def test_no_time_at_all_is_no_limit(ask, minutes):
    (shown,) = ask(trips=[trip(minutes=minutes)]).search.trips
    assert (shown.minutes, shown.level) == (None, Level.IGNORED)


def test_a_place_that_nobody_can_find_is_said(ask):
    """« 30 minutes from work »: of what town?"""
    found = ask(trips=[trip(to="", minutes=30), trip("École", "Trifouilly", minutes=10)])
    assert found.search.trips == ()
    where, unknown = found.unclear
    assert where == "« travail, 30 min en voiture » : dites où c'est dans le formulaire."
    assert unknown.startswith("« Trifouilly, 10 min en voiture » : Scout ne connaît aucune ville")


def test_a_trip_without_a_name_has_that_of_its_town(ask):
    assert [one.name for one in ask(trips=[trip(" ", minutes=30)]).search.trips] == ["Rezé"]


def test_two_trips_of_the_same_name_are_told_apart(ask):
    """The form would refuse them both."""
    found = ask(trips=[trip("parents", "Rezé"), trip("Parents", "Angers"), trip("parents", "Rezé")])
    assert [one.name for one in found.search.trips] == ["Parents", "Parents, Angers"]


def test_a_form_holds_five_trips(ask):
    names = ["Travail", "Parents", "École", "Gare", "Piscine", "Forêt"]
    found = ask(trips=[trip(name) for name in names])
    assert [one.name for one in found.search.trips] == names[:5]
    assert found.unclear[-1] == "« Forêt » : un formulaire garde 5 trajets différents au plus."


# --- Wishes, and what is left aside ----------------------------------------------------------


def test_wishes_keep_the_words_of_the_user_each_of_them_once(ask):
    given = ["  au\ncalme, ", "Lumineux", "lumineux.", "", "???", "pas de lotissement", "x" * 400]
    wishes = ask(wishes=given).search.wishes
    assert wishes == ("au calme", "Lumineux", "pas de lotissement", "x" * 300)


def test_no_more_wishes_than_the_form_holds(ask):
    found = ask(wishes=[f"souhait {number}" for number in range(22)])
    assert len(found.search.wishes) == 20
    assert found.unclear == (
        "« souhait 20 » : un formulaire garde 20 souhaits au plus.",
        "« souhait 21 » : un formulaire garde 20 souhaits au plus.",
    )


def test_what_nothing_says_is_given_back(ask):
    found = ask(unclear=["en Bretagne", " « avant juin ». ", "", "…"])
    assert found.unclear == (
        "« en Bretagne » : aucun critère ne correspond.",
        "« avant juin » : aucun critère ne correspond.",
    )


@pytest.mark.parametrize("words", ["location", "Location", "à louer"])
def test_a_rental_is_said_before_anything_else(ask, words):
    found = ask(criteria=cities("Ys"), unclear=["avant juin", words])
    assert found.unclear[0] == "« Location » : Scout ne cherche que des biens à acheter."
    assert len(found.unclear) == 3


def test_a_purchase_to_let_is_no_rental(ask):
    (said,) = ask(unclear=["pour le mettre en location"]).unclear
    assert said == "« pour le mettre en location » : aucun critère ne correspond."


def test_the_same_thing_is_not_said_twice(ask):
    """Claude may also quote the town that Scout does not find."""
    found = ask(criteria=cities("Ys"), unclear=["Ys", "avant juin", "avant juin"])
    assert [line.split(" : ")[0] for line in found.unclear] == ["« Ys »", "« avant juin »"]


def test_a_whole_sentence_given_back_is_cut(ask):
    (said,) = ask(unclear=["bla " * 250]).unclear
    assert len(said) < 200
    assert said.endswith("bla… » : aucun critère ne correspond.")


def test_a_sentence_made_to_be_slow_is_not(ask):
    long = "1 " * (LONGEST // 2)
    began = time.process_time()
    ask(
        criteria={"radius": asked(center=long, kilometers=3), **cities(long, "(" * LONGEST)},
        wishes=[long] * 50,
        unclear=[long] * 50,
        sentence=long,
    )
    in_time(time.process_time() - began, 2)
