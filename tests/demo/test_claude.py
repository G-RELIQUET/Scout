"""What stands in for Claude in the demonstration: it passes the controls of the real one."""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from itertools import combinations, pairwise

import pytest

from scout.brain import read_alert, read_listing, read_page, score_listing, understand_search
from scout.brain.compare_listings import Pair
from scout.brain.proofs import quoted
from scout.brain.schemas import Sheet, presentable, search_format
from scout.brain.score_listing import Home
from scout.core.criteria import Level
from scout.core.errors import BrainError
from scout.core.geo import load_towns
from scout.core.listing import Kind, Origin
from scout.core.pairs import Likeness
from scout.core.verdict import Finding, Outcome
from scout.demo.claude import StandIn
from scout.demo.homes import Invented
from scout.demo.stage import EXAMPLE, Stage
from scout.store import Store
from scout.store.board import Tab
from tests.fakes import FakeClock, misfit
from tests.patience import in_time

OPENING = datetime(2026, 12, 23, 17, 0, tzinfo=UTC)
NANTES = "44109"
SEARCHED = [kind for kind in Kind if kind is not Kind.OTHER]


@pytest.fixture(scope="module")
def towns():
    return load_towns()


@pytest.fixture
def store(tmp_path):
    return Store.open(tmp_path / "scout.db")


class Hurried(FakeClock):
    """Nobody has to wait: each pause takes its time, and no more of the computer's."""

    async def sleep(self, seconds: float) -> None:
        self.computer_sleeps(timedelta(seconds=seconds))


@pytest.fixture
def clock():
    return Hurried(OPENING)


@pytest.fixture
def reader(store, clock):
    return StandIn(store, clock, pause=2).reader


def invented(towns, kind: Kind, seller: str = "a-site") -> list[Invented]:
    return [Invented(kind, towns.get(NANTES), index, OPENING, seller) for index in range(80)]


def sheet(made: Invented, *known: str) -> Sheet:
    return Sheet(made.title, made.description, known)


@pytest.mark.parametrize("kind", SEARCHED)
def test_what_it_reads_is_true_and_in_the_text(towns, reader, kind):
    homes = invented(towns, kind)
    readings = asyncio.run(reader.read([sheet(made) for made in homes]))
    assert len(readings) == len(homes)
    names = set()
    for place, reading in readings.items():
        truth = homes[place]._all
        for fact in reading.facts:
            names.add(fact.name)
            assert fact.origin is Origin.TEXT
            assert quoted(fact.quote, homes[place].description)
            if fact.name == "parking_spaces":  # « un garage », for as many as there are
                assert truth["parking_spaces"] >= fact.value
            else:
                assert truth[fact.name] == fact.value
    assert names or kind is Kind.BUILDING


def test_what_the_page_states_is_not_read_again(towns, reader):
    made = next(one for one in invented(towns, Kind.HOUSE) if one._all["garden"])
    known = ("garden", "land_area", "condition", "parking_spaces")
    readings = asyncio.run(reader.read([sheet(made), sheet(made, *known)]))
    assert readings[0].facts
    assert not readings[1].facts


def test_two_homes_of_one_size_do_not_cost_the_same(reader):
    text = "Maison de 120 m². Dépenses d'énergie estimées entre {} € et 1 900 € par an."
    one, same, other = (Sheet("", text.format(least), ()) for least in ("1 380", "1 380", "1 420"))
    pairs = [Pair(one, two, ("", "")) for two in (same, other)]
    answers = asyncio.run(reader.compare(pairs))
    assert [answers[place].likeness for place in (0, 1)] == [Likeness.SAME, Likeness.UNSURE]


def test_it_knows_a_home_that_another_agency_describes(towns, reader):
    ours, theirs = (invented(towns, Kind.HOUSE, seller) for seller in ("a-site", "another"))
    nothing = ("", "")
    same = [
        Pair(sheet(one), sheet(other), nothing) for one, other in zip(ours, theirs, strict=True)
    ]
    as_costly = [pair for pair in combinations(ours, 2) if pair[0]._bills == pair[1]._bills]
    assert as_costly
    others = [
        Pair(sheet(one), sheet(other), nothing) for one, other in (*pairwise(ours), *as_costly)
    ]
    answers = asyncio.run(reader.compare([*same, *others]))
    found = [answers[place].likeness for place in range(len(answers))]
    assert found == [Likeness.SAME] * len(same) + [Likeness.UNSURE] * len(others)
    assert "énergie" in answers[0].reasons[0]


@pytest.mark.parametrize("kind", SEARCHED)
def test_its_sentences_and_its_opinions_could_be_those_of_claude(towns, reader, kind):
    homes = invented(towns, kind)
    wishes = EXAMPLE.wishes
    told = [Home(sheet(made), ()) for made in homes]
    weighings = asyncio.run(reader.weigh(told, wishes))
    assert len(weighings) == len(homes)
    for place, weighing in weighings.items():
        assert presentable(weighing.summary, "") == weighing.summary
        assert [opinion.wish for opinion in weighing.opinions] == list(wishes)
        for opinion in weighing.opinions:
            said = opinion.finding is not Finding.UNKNOWN
            assert said == (opinion.quote is not None)
            assert not said or quoted(opinion.quote, homes[place].description)


def test_a_wish_not_to_have_something_is_turned_round(reader):
    works = Home(Sheet("", "De gros travaux sont à prévoir, toiture et électricité.", ()), ())
    street = Home(Sheet("", "Dans une rue calme, au centre.", ()), ())
    weighings = asyncio.run(reader.weigh([works, street], ("Pas de gros travaux", "Une rue calme")))
    findings = [[one.finding for one in weighings[place].opinions] for place in (0, 1)]
    assert findings == [[Finding.NOT_MET, Finding.UNKNOWN], [Finding.UNKNOWN, Finding.MET]]


def test_it_takes_its_time_and_counts_its_tokens(towns, store, clock, reader):
    made = invented(towns, Kind.HOUSE)[:8]
    asyncio.run(reader.read([sheet(one) for one in made]))
    asyncio.run(reader.weigh([Home(sheet(one), ()) for one in made], ()))
    assert clock.now() - OPENING == timedelta(seconds=4)
    calls = store.brain_calls.since(OPENING)
    assert [call.task for call in calls] == [read_listing.TASK, score_listing.TASK]
    assert all(call.succeeded and call.duration_ms == 2_000 for call in calls)
    assert calls[0].output_tokens > calls[1].output_tokens > 0


def test_the_user_finds_everything_read(store, towns):
    """Listings with a score, a sentence, and wishes with the words that answer them."""
    Stage(store, OPENING, towns).play_the_past()
    (search,) = store.searches.all(active_only=True)
    assert store.listings.unread(100) == []
    assert store.matches.unweighed(search.id, 100) == []
    proposed = [
        estate.verdicts[search.id]
        for tab in (Tab.NEW, Tab.STOCK)
        for estate in store.board.inbox(search.id, tab).estates
    ]
    assert len(proposed) > 10
    assert all(verdict.outcome is not Outcome.DISCARDED for verdict in proposed)
    assert all(verdict.score is not None and verdict.summary for verdict in proposed)
    assert len({verdict.score for verdict in proposed}) > 3, "a score that tells nothing apart"
    on_wishes = [
        judgment for verdict in proposed for judgment in verdict.judgments if "«" in judgment.reason
    ]
    assert {judgment.finding for judgment in on_wishes} == set(Finding)
    for judgment in on_wishes:
        assert (judgment.quote is not None) == (judgment.finding is not Finding.UNKNOWN)


# --- What the user sends, and the alerts ------------------------------------------

PASTED = """Belle maison familiale
Maison 5 pièces de 112 m² à Exemple-sur-Loir (49999), 279 500 €
Trois chambres au calme, 4 chambres possibles, un garage et un jardin clos."""


def told(read) -> dict:
    """What it found, each with words of the text that prove it."""
    assert all(quoted(fact.quote, PASTED) for fact in read.facts)
    return {fact.name: fact.value for fact in read.facts}


def test_a_text_that_the_user_pastes_is_read(store, reader):
    read = asyncio.run(reader.page(PASTED))
    assert (read.title, read.description) == ("Belle maison familiale", PASTED)
    assert told(read) == {
        "kind": Kind.HOUSE,
        "price": 279_500,
        "living_area": 112,
        "rooms": 5,
        "bedrooms": 4,
        "city": "Exemple-sur-Loir",
        "postcode": "49999",
        "garden": True,
        "parking_spaces": 1,
    }
    (call,) = store.brain_calls.since(OPENING)
    assert (call.task, call.succeeded) == (read_page.TASK, True)


@pytest.mark.parametrize("text", ["", "Bonjour", "Une maison à la mer, avec un jardin clos"])
def test_a_text_without_a_price_nor_an_area_is_no_home(reader, text):
    assert asyncio.run(reader.page(text)) is None


def test_the_listings_of_an_alert_are_read_one_by_one(store, reader):
    read = asyncio.run(reader.cards([PASTED, "Bonjour"]))
    assert told(read[0])["price"] == 279_500
    assert (read[1].title, read[1].facts) == ("Bonjour", ())
    (call,) = store.brain_calls.since(OPENING)
    assert call.task == read_alert.TASK


def test_any_text_is_read_at_once(reader):
    began = time.process_time()
    for text in ("A" * 20_000, "1 " * 10_000, "Aa-" * 7_000, "Maison " * 3_000, "9" * 20_000):
        asyncio.run(reader.page(text))
    in_time(time.process_time() - began, 5)


# --- A sentence turned into a search ----------------------------------------------


def understood(reader_of_sentences, sentence: str) -> dict:
    asked = {"system": "", "schema": {}, "model": "", "effort": "low"}
    return asyncio.run(reader_of_sentences.ask(understand_search.TASK, sentence, **asked))


@pytest.mark.parametrize(
    ("sentence", "required", "wished", "wishes"),
    [
        (
            "Une maison à 15 km de Nantes, 3 chambres, 350 000 € maximum, si possible un jardin.",
            {
                "kind": {"values": ["house"]},
                "radius": {"center": "Nantes", "kilometers": 15},
                "bedrooms": {"minimum": 3},
                "price": {"maximum": 350_000},
            },
            {"garden": {}},
            [],
        ),
        (
            "Je cherche un appartement à Rezé avec deux chambres et une terrasse, au calme",
            {
                "kind": {"values": ["apartment"]},
                "cities": {"towns": [{"name": "Rezé"}]},
                "bedrooms": {"minimum": 2},
                "outdoor_spaces": {},
            },
            {},
            ["au calme"],
        ),
        (
            "À 10 kms autour de saint-nazaire, maison si possible individuelle, 250 m2 de jardin,"
            " 85 m² habitables minimum. Etiquette DPE A B et C. Max 310000 euros. 4 pièces.",
            {
                "radius": {"center": "saint-nazaire", "kilometers": 10},
                "kind": {"values": ["house"]},
                "garden": {"minimum": 250},
                "living_area": {"minimum": 85},
                "energy_class": {"worst": "C"},
                "price": {"maximum": 310_000},
                "rooms": {"minimum": 4},
            },
            {"detached": {}},
            [],
        ),
        (
            "Un appartement à Rezé, 4 pièces ou plus, au moins 80 m², DPE D ou mieux, au calme",
            {
                "kind": {"values": ["apartment"]},
                "cities": {"towns": [{"name": "Rezé"}]},
                "rooms": {"minimum": 4},
                "living_area": {"minimum": 80},
                "energy_class": {"worst": "D"},
            },
            {},
            ["au calme"],
        ),
    ],
)
def test_the_simplest_sentences_fill_the_form(store, clock, sentence, required, wished, wishes):
    answer = understood(StandIn(store, clock, pause=2), sentence)
    assert misfit(answer, search_format()) is None
    found = {level: {} for level in Level}
    for key, criterion in answer["criteria"].items():
        found[criterion["level"]][key] = criterion["setting"]
    assert found[Level.REQUIRED] == required
    assert found[Level.WISHED] == wished
    assert answer["wishes"] == wishes
    assert clock.now() > OPENING, "Claude takes its time too"


@pytest.mark.parametrize("sentence", ["", "Bonjour", "x" * 1_000, "à " * 500, "DPE A " * 160])
def test_any_sentence_gets_an_answer_at_once(store, clock, sentence):
    started = time.process_time()
    answer = understood(StandIn(store, clock, pause=0), sentence)
    assert misfit(answer, search_format()) is None
    in_time(time.process_time() - started, 1)


def test_another_question_is_refused(store, clock):
    with pytest.raises(BrainError):
        asyncio.run(StandIn(store, clock, pause=0).ask("read_page", "…", model=""))
