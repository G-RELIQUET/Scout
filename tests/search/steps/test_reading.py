"""What a pass asks of Claude, in which order, and what it does of each answer."""

import asyncio
from collections.abc import Callable, Sequence
from datetime import timedelta

import pytest

from scout.brain.compare_listings import Pair
from scout.brain.prompts import AT_ONCE
from scout.brain.schemas import PageRead, Reading, Sheet, Weighing
from scout.brain.score_listing import Home
from scout.core.capture import Capture, CaptureStatus
from scout.core.criteria import Between, Criterion, Level
from scout.core.errors import BrainReplyError, BudgetReachedError, StoreError
from scout.core.listing import Channel, Fact, Kind, Origin, SaleForm, Transaction
from scout.core.mailbox import AlertSeen, Card, Mailbox
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.portals import BY_KEY
from scout.core.state import RunReport, Texts
from scout.core.verdict import Finding, Opinion, Outcome, Verdict, wish_key
from scout.search import rules
from scout.search.mail.base import CardRead
from scout.search.sources.base import Page
from scout.search.sources.text import facts
from scout.search.steps import Reception, judge_again
from scout.search.steps import reading as steps
from scout.search.steps.judging import judge_property
from scout.search.steps.mailbox import keep_card
from scout.search.steps.reading import AT_A_STRETCH, CONTROL, CONTROL_CARD, Reader, ReadingPass
from scout.store.mailbox import TRIES as CARD_TRIES
from scout.store.matches import TRIES, Matches
from tests.search.steps.world import AT_LEAST_FOUR_ROOMS, DAY, HOUR, Site, World

CALM, BRIGHT = "au calme", "lumineux"
CONTROLLED = CONTROL.description.split()[0]
assert CONTROL_CARD.split()[0] == CONTROLLED
USELESS = BrainReplyError("Claude n'a pas donné de réponse utilisable.")


def five_rooms(name: str) -> tuple[Fact, ...]:
    return (Fact("rooms", 5, Origin.TEXT, f"{name} : 5 pièces"),)


def a_house(name: str, **facts: object) -> PageRead:
    said = {"kind": Kind.HOUSE, "city": "Nantes", "price": 300_000, "rooms": 5} | facts
    known = (Fact(key, value, Origin.TEXT, str(value)) for key, value in said.items())
    return PageRead(f"Maison {name}", "", tuple(known))


class Claude:
    """Finds five rooms everywhere, and peace and quiet too. Notes each question by its names."""

    def __init__(self) -> None:
        self.questions: list[tuple[str, list[str]]] = []
        self.sheets: dict[str, Sheet] = {}
        self.homes: dict[str, Home] = {}
        self.pairs: list[Pair] = []
        self.wishes: list[tuple[str, ...]] = []  # of each question about homes
        self.finding = Finding.MET
        self.likeness = Likeness.UNSURE
        self.facts: dict[str, tuple[Fact, ...]] = {}
        self.leaves_out: set[str] = set()
        self.says: Callable[[str, list[str]], str | None] = lambda name, names: (
            f"Une phrase sur {name}."
        )
        self.quotes: Callable[[str], str | None] = lambda name: f"{name} au calme"
        self.breaks: set[str] = set()  # wishes on which nothing can be asked
        self.said: dict[str, PageRead | None] = {}  # of a page, or of a listing in an alert
        self.on: Callable[[str, list[str]], None] = lambda kind, names: None

    async def read(self, sheets: Sequence[Sheet]) -> dict[int, Reading]:
        names = await self._note("read", sheets)
        return {
            place: Reading(self.facts.get(name, five_rooms(name)))
            for place, name in enumerate(names)
            if name not in self.leaves_out
        }

    async def compare(self, pairs: Sequence[Pair]) -> dict[int, Comparison]:
        names = await self._note("compare", [pair.one for pair in pairs])
        self.pairs += pairs
        return {
            place: Comparison(self.likeness, ("même véranda",))
            for place, name in enumerate(names)
            if name not in self.leaves_out
        }

    async def weigh(self, homes: Sequence[Home], wishes: Sequence[str]) -> dict[int, Weighing]:
        names = await self._note("weigh", [home.sheet for home in homes])
        if self.breaks & set(wishes):
            raise USELESS
        self.homes |= dict(zip(names, homes, strict=True))
        self.wishes.append(tuple(wishes))
        return {
            place: Weighing(
                tuple(Opinion(wish, self.finding, self.quotes(name)) for wish in wishes),
                self.says(name, names),
            )
            for place, name in enumerate(names)
            if name not in self.leaves_out
        }

    async def page(self, text: str) -> PageRead | None:
        (name,) = await self._note("page", [Sheet("", text)])
        if name in self.leaves_out:
            raise USELESS
        return self.said.get(name, a_house(name))

    async def cards(self, texts: Sequence[str]) -> dict[int, PageRead]:
        names = await self._note("cards", [Sheet("", text) for text in texts])
        return {
            place: self.said.get(name, a_house(name))
            for place, name in enumerate(names)
            if name not in self.leaves_out
        }

    async def _note(self, kind: str, sheets: Sequence[Sheet]) -> list[str]:
        names = [sheet.description.split()[0] for sheet in sheets]
        self.questions.append((kind, names))
        self.sheets |= dict(zip(names, sheets, strict=True))
        self.on(kind, names)
        await asyncio.sleep(0)
        return names

    def about(self, kind: str) -> list[list[str]]:
        return [names for asked, names in self.questions if asked == kind]

    def names(self, kind: str) -> list[str]:
        return sorted(name for names in self.about(kind) for name in names)


@pytest.fixture
def claude() -> Claude:
    return Claude()


def a_pass(world: World, claude: Claude) -> ReadingPass:
    questions = Reader(claude.read, claude.compare, claude.weigh, claude.page, claude.cards)
    return ReadingPass(world.kit, questions, Reception(world.kit))


@pytest.fixture
def reading(world: World, claude: Claude) -> ReadingPass:
    """One search: four rooms at least, and peace and quiet. No site gives the rooms."""
    world.search(AT_LEAST_FOUR_ROOMS, id=1, wishes=(CALM,))
    return a_pass(world, claude)


@pytest.fixture
def ruled(world: World, claude: Claude) -> ReadingPass:
    """The same pass with the real rules, that say why."""
    world.judge = rules.judge
    world.search(AT_LEAST_FOUR_ROOMS, id=1, wishes=(CALM,))
    return a_pass(world, claude)


def online(world: World, site: Site, *names: str, text: str = "maison de ville", **states) -> None:
    for name in names:
        site.sell(name, **states).description = f"{name} : {text}."
    world.collect()


def open_again(
    world: World, site: Site, name: str, text: str = "maison de ville", **states
) -> None:
    """Its page has changed, and Scout has just read it."""
    advert = site.sell(name, **states)
    advert.description = f"{name} : {text}."
    draft = site.read_page(Page(advert.url, name))
    world.store.listings.save(draft, world.clock.now(), whole_page=True)


def run(reading: ReadingPass) -> RunReport:
    return asyncio.run(reading.run())


def verdict(world: World, name: str) -> Verdict:
    return world.store.matches.of(world.listing(name).property_id)[1]


def test_a_listing_is_read_judged_then_weighed(world, site, claude, reading):
    claude.facts["small"] = (Fact("rooms", 2, Origin.TEXT, "small : 2 pièces"),)
    online(world, site, "large", "small")
    assert world.outcomes("large") == world.outcomes("small") == {1: Outcome.TO_CHECK}
    assert run(reading) == RunReport(read=2, weighed=1)
    assert claude.questions == [("read", ["small", "large"]), ("weigh", ["large"])]

    assert world.listing("large").known.rooms == 5
    assert world.outcomes("small") == {1: Outcome.DISCARDED}
    kept = verdict(world, "large")
    assert (kept.outcome, kept.score, kept.summary) == (
        Outcome.KEPT,
        100,
        "Une phrase sur large.",
    )
    assert kept.judgments[-1].quote == "large au calme"


def test_claude_is_shown_what_the_page_already_says_and_what_was_concluded(
    world, site, claude, reading
):
    online(world, site, "A1", price=250_000)
    run(reading)
    assert claude.sheets["A1"].known == {"price"}
    assert claude.sheets["A1"].text == "\nA1 : maison de ville."
    judgments = claude.homes["A1"].judgments
    assert [(one.key, one.finding) for one in judgments[:2]] == [
        ("price", Finding.MET),
        ("rooms", Finding.MET),
    ]


def test_claude_looks_for_a_count_that_the_page_got_wrong(world, site, claude, reading):
    online(world, site, "A1", price=250_000, rooms=3, bedrooms=3)
    run(reading)
    assert claude.sheets["A1"].known == {"price", "bedrooms"}


def test_claude_looks_for_other_kinds_of_sale_than_the_one_a_field_gives(
    world, site, claude, reading
):
    """« Loué » is ticked, and « vente en viager » is only written."""
    tenanted, annuity = SaleForm.TENANTED, SaleForm.LIFE_ANNUITY
    online(world, site, "A1", rooms=5, sale_forms=frozenset({tenanted}))
    claude.facts["A1"] = (Fact("sale_forms", {annuity}, Origin.TEXT, "maison de ville"),)
    run(reading)
    assert claude.sheets["A1"].known == {"rooms"}
    assert world.listing("A1").known.sale_forms == {tenanted, annuity}


def test_what_is_out_of_the_question_is_never_asked_about(world, site, claude, reading):
    online(world, site, "dear", price=900_000)
    site.sell("wordless")
    online(world, site, "sold")
    world.store.listings.withdraw([world.listing("sold").id], world.clock.now())
    assert not reading.wanted()
    assert run(reading) == RunReport()
    assert claude.questions == []


@pytest.mark.parametrize("texts", [Texts.NOT_BY_AI, Texts.EXTRACT])
def test_a_site_that_keeps_its_texts_from_an_ai_is_obeyed(world, site, claude, reading, texts):
    online(world, site, "read_before")
    run(reading)
    claude.questions.clear()
    world.store.sources.lets("exemple", texts)
    online(world, site, "A1")
    world.search(AT_LEAST_FOUR_ROOMS, id=1, wishes=(CALM, "lumineux"))
    world.collect()  # one to read, and another wish to hold against the one read before
    assert not reading.wanted()
    assert run(reading) == RunReport()
    assert claude.questions == []
    world.store.sources.lets("exemple", Texts.FREE)
    run(reading)
    assert sorted(claude.names("read")) == ["A1"]


def test_so_is_one_that_an_update_of_scout_has_left_out(world, site, claude, reading):
    world.store.sources.lets("exemple", Texts.NOT_BY_AI)
    online(world, site, "A1")
    world.store.sources.register([])
    assert not reading.wanted()
    assert run(reading) == RunReport()
    assert claude.questions == []


def test_it_is_wanted_for_as_long_as_something_waits(world, site, claude, reading):
    assert not reading.wanted()
    online(world, site, "A1")
    assert reading.wanted()
    run(reading)
    assert not reading.wanted()
    world.search(AT_LEAST_FOUR_ROOMS, id=1, wishes=(CALM, "lumineux"))
    world.collect()  # judged again, with another wish: only the weighing is to be done again
    assert reading.wanted()
    claude.questions.clear()
    assert run(reading) == RunReport(weighed=1)
    assert claude.questions == [("weigh", ["A1"])]


def test_only_what_an_active_search_asks_is_waited_for(world, site, claude, reading):
    """A search is paused: nobody looks at its homes, and Claude costs something."""
    online(world, site, "A1")
    world.search(AT_LEAST_FOUR_ROOMS, id=1, wishes=(CALM,), active=False)
    other = world.search(AT_LEAST_FOUR_ROOMS, name="Une autre")
    world.collect()
    assert run(reading) == RunReport(read=1, weighed=1)
    assert world.store.matches.unweighed(other, 9) == []
    assert world.store.matches.unweighed(1, 9), "the one of the search that is paused"
    assert not reading.wanted()


# What Claude has already said is not asked again


def judged_again(world: World, *criteria: Criterion, wishes: tuple[str, ...] = (CALM,)) -> None:
    """The user changes their search, and Scout judges from what it knows."""
    world.search(AT_LEAST_FOUR_ROOMS, *criteria, id=1, wishes=wishes)
    asyncio.run(judge_again(world.kit))


def test_a_new_wish_is_asked_about_alone(world, site, claude, reading):
    online(world, site, "A1", "A2")
    run(reading)
    claude.finding = Finding.UNKNOWN  # it never answers twice the same
    judged_again(world, wishes=(CALM, BRIGHT))
    assert run(reading) == RunReport(weighed=2)
    assert claude.wishes == [(CALM,), (BRIGHT,)]
    findings = {one.key: one.finding for one in verdict(world, "A1").judgments}
    assert findings[wish_key(CALM)] is Finding.MET
    assert findings[wish_key(BRIGHT)] is Finding.UNKNOWN
    judged_again(world, wishes=(BRIGHT,))
    assert run(reading) == RunReport()


def test_a_home_goes_with_those_that_miss_the_same_wishes(world, site, claude, reading):
    online(world, site, "A1", "A2")
    run(reading)
    judged_again(world, wishes=(CALM, BRIGHT))
    online(world, site, "B1", "B2")
    claude.questions.clear()
    assert run(reading) == RunReport(read=2, weighed=4)
    assert claude.about("weigh") == [["B2", "B1"], ["A2", "A1"]]
    assert claude.wishes[1:] == [(CALM, BRIGHT), (BRIGHT,)]


def test_an_opinion_serves_all_the_searches(world, site, claude, reading):
    world.search(AT_LEAST_FOUR_ROOMS, name="Une autre", wishes=(BRIGHT, CALM))
    online(world, site, "A1")
    assert run(reading) == RunReport(read=1, weighed=2)
    assert claude.wishes == [(CALM,), (BRIGHT,)]


LARGE = Criterion("living_area", Level.WISHED, Between(minimum=100))


@pytest.mark.parametrize(
    ("asked", "finding"),
    [
        (Criterion("living_area", Level.WISHED, Between(minimum=70)), Finding.MET),
        (Criterion("land_area", Level.WISHED, Between(minimum=400)), Finding.UNKNOWN),
        (Criterion("age", Level.WISHED, Between(maximum=2)), Finding.NOT_MET),
    ],
)
def test_a_criterion_that_the_home_does_not_fail_asks_nothing(
    world, site, claude, ruled, asked, finding
):
    online(world, site, "A1", living_area=80)
    run(ruled)
    world.clock.computer_sleeps(timedelta(days=4))
    judged_again(world, asked)
    assert finding in {
        one.finding for one in verdict(world, "A1").judgments if one.key == asked.key
    }
    assert not ruled.wanted()
    assert verdict(world, "A1").summary == "Une phrase sur A1."


def test_a_home_that_lacks_something_new_only_gets_another_sentence(world, site, claude, ruled):
    online(world, site, "A1", living_area=80)
    run(ruled)
    judged_again(world, LARGE)
    assert verdict(world, "A1").summary is None
    claude.finding = Finding.UNKNOWN
    assert run(ruled) == RunReport(weighed=1)
    assert claude.wishes == [(CALM,), ()]
    after = verdict(world, "A1")
    assert after.summary == "Une phrase sur A1."
    assert after.judgments[-1].finding is Finding.MET, "its opinion is still there"


def test_listings_go_together_and_each_search_has_its_turn(world, site, claude, reading):
    world.search(AT_LEAST_FOUR_ROOMS, name="Une autre")
    names = [f"A{number}" for number in range(AT_ONCE * 2 + 1)]
    online(world, site, *names)
    report = run(reading)
    assert report == RunReport(read=len(names), weighed=2 * len(names))
    assert [(kind, len(asked)) for kind, asked in claude.questions] == [
        *[("read", AT_ONCE), ("weigh", AT_ONCE), ("weigh", AT_ONCE)] * 2,
        *[("read", 1), ("weigh", 1), ("weigh", 1)],
    ]
    assert claude.names("read") == sorted(names)


# An answer that can't be used


def test_a_listing_that_can_not_be_read_costs_the_others_nothing(world, site, claude, reading):
    def trouble(kind, names):
        if "odd" in names:
            raise USELESS

    claude.on = trouble
    online(world, site, "A1", "odd", "A2")
    assert run(reading) == RunReport(read=2, weighed=2)
    assert claude.about("read") == [
        ["A2", "odd", "A1"],
        ["A2"],
        ["odd"],
        [CONTROLLED],  # Claude works: this listing is to blame
        ["A1"],
        *[["odd"], [CONTROLLED]] * (TRIES - 1),  # last from now on, then no more
    ]
    assert not reading.wanted()
    assert world.outcomes("odd") == {1: Outcome.TO_CHECK}


def test_a_listing_that_claude_leaves_out_is_asked_about_again_then_left_alone(
    world, site, claude, reading
):
    claude.leaves_out = {"odd"}
    online(world, site, "A1", "odd")
    assert run(reading) == RunReport(read=1, weighed=1)
    assert claude.about("read") == [
        ["odd", "A1"],
        *[["odd"], [CONTROLLED]] * TRIES,  # alone, before it counts
    ]
    assert not reading.wanted()
    assert verdict(world, "odd").judgments[-1].reason == (
        f"« {CALM} » : Claude n'a pas réussi à se prononcer"
    )


def test_a_home_whose_sentence_is_refused_is_asked_about_alone(world, site, claude, reading):
    """Claude lent it a defect of the others, most of the time."""
    said = claude.says
    claude.says = lambda name, names: None if name == "odd" and len(names) > 1 else said(name, [])
    online(world, site, "A1", "odd", "A2")
    assert run(reading) == RunReport(read=3, weighed=3)
    assert claude.about("weigh") == [["A2", "odd", "A1"], ["odd"]]
    assert verdict(world, "odd").summary == "Une phrase sur odd."
    assert not reading.wanted()


def test_a_home_without_any_sentence_is_weighed_all_the_same(world, site, claude, reading):
    """Alone, once. What Claude found out of the wishes is kept."""
    claude.says = lambda name, names: None
    online(world, site, "A1", "A2")
    assert run(reading) == RunReport(read=2, weighed=2)
    assert claude.about("weigh") == [["A2", "A1"], ["A2"], ["A1"]]
    assert verdict(world, "A1").summary is None
    assert verdict(world, "A1").judgments[-1].finding is Finding.MET
    assert not reading.wanted()


@pytest.mark.parametrize("kind", ["read", "weigh"])
def test_a_defect_that_one_listing_brings_out_costs_the_others_nothing(
    world, site, claude, reading, kind
):
    """It came back at every pass for ever, and nothing was read any more."""

    def trouble(asked, names):
        if asked == kind and "odd" in names:
            raise OverflowError("cannot convert float infinity to integer")

    claude.on = trouble
    online(world, site, "A1", "odd", "A2")
    assert run(reading) == RunReport(read=3 if kind == "weigh" else 2, weighed=2)
    assert not reading.wanted()


def test_an_answer_that_can_not_be_kept_costs_the_others_nothing(
    world, site, claude, reading, monkeypatch, caplog
):
    keep = ReadingPass._keep_reading

    def fragile(self, listing, answer):
        if listing.external_id == "odd":
            raise ValueError("an odd listing")
        keep(self, listing, answer)

    monkeypatch.setattr(ReadingPass, "_keep_reading", fragile)
    online(world, site, "A1", "odd", "A2")
    assert run(reading) == RunReport(read=2, weighed=2)
    assert not reading.wanted()
    assert "an answer can't be kept" in caplog.text


def test_a_full_disk_is_the_fault_of_no_listing(world, site, claude, reading, monkeypatch):
    def full(*_):
        raise StoreError("Le disque est plein.")

    online(world, site, "A1", "A2")
    with monkeypatch.context() as patch:
        patch.setattr(ReadingPass, "_keep_reading", full)
        for _ in range(TRIES + 1):
            with pytest.raises(StoreError):
                run(reading)
    assert run(reading) == RunReport(read=2, weighed=2)


@pytest.mark.parametrize("kind", ["read", "weigh"])
def test_a_claude_that_says_nothing_of_any_listing_blames_none(world, site, claude, reading, kind):
    """« {"listings": []} » to everything: one pass was enough to give all of them up."""

    def trouble(asked, names):
        claude.leaves_out = {*names} if asked == kind else set()

    claude.on = trouble
    online(world, site, "A1", "A2")
    for _ in range(TRIES + 1):
        claude.questions.clear()
        with pytest.raises(BrainReplyError):
            run(reading)
        assert claude.about(kind) == [["A2", "A1"], ["A2"], [CONTROLLED]]
    claude.on, claude.leaves_out = lambda kind, names: None, set()
    assert run(reading) == RunReport(read=2 if kind == "read" else 0, weighed=2)


def test_a_wish_that_stops_claude_only_holds_up_its_own_search(world, site, claude, reading):
    world.search(AT_LEAST_FOUR_ROOMS, id=1, wishes=("illisible",))
    other = world.search(AT_LEAST_FOUR_ROOMS, name="Une autre", wishes=(CALM,))
    names = [f"A{number}" for number in range(AT_ONCE + 1)]  # more than one question
    online(world, site, *names)
    claude.breaks = {"illisible"}
    with pytest.raises(BrainReplyError):  # so that the user is told, and Scout takes a rest
        run(reading)
    assert claude.names("read") == sorted(names)
    assert world.store.matches.unweighed(other, 99) == []
    assert len(world.store.matches.unweighed(1, 99)) == len(names)
    assert sum(CONTROLLED in asked for asked in claude.about("weigh")) == 1  # tried once a pass


@pytest.mark.parametrize("kind", ["read", "weigh"])
def test_when_claude_is_in_trouble_no_listing_is_to_blame(world, site, claude, reading, kind):
    def trouble(asked, names):
        if asked == kind:
            raise USELESS

    claude.on = trouble
    online(world, site, "A1", "A2")
    for _ in range(TRIES + 1):
        claude.questions.clear()
        with pytest.raises(BrainReplyError):
            run(reading)
        assert claude.about(kind) == [["A2", "A1"], ["A2"], [CONTROLLED]]
    claude.on = lambda kind, names: None
    assert run(reading) == RunReport(read=2 if kind == "read" else 0, weighed=2)


def test_the_limit_ends_the_pass_with_all_that_was_answered_saved(world, site, claude, reading):
    def trouble(kind, names):
        if kind == "weigh":
            raise BudgetReachedError("Votre consommation Claude a atteint la limite.")

    claude.on = trouble
    online(world, site, "A1")
    with pytest.raises(BudgetReachedError):
        run(reading)
    assert world.outcomes("A1") == {1: Outcome.KEPT}
    claude.on = lambda kind, names: None
    claude.questions.clear()
    assert run(reading) == RunReport(weighed=1)
    assert claude.about("read") == []


# A pass that ends early


def test_a_pass_asked_to_end_saves_the_answer_in_progress_and_asks_nothing_more(
    world, site, claude, reading
):
    names = [f"A{number}" for number in range(AT_ONCE + 1)]
    online(world, site, *names)
    claude.on = lambda kind, names: reading.wind_down()
    assert run(reading) == RunReport(read=AT_ONCE)
    assert len(claude.questions) == 1
    claude.on = lambda kind, names: None
    assert run(reading) == RunReport(read=1, weighed=len(names))
    assert claude.names("read") == sorted(names)  # each of them once


def test_even_between_two_listings_asked_about_one_by_one(world, site, claude, reading):
    def trouble(kind, names):
        if len(names) > 1:
            raise USELESS
        reading.wind_down()

    claude.on = trouble
    online(world, site, "A1", "A2", "A3")
    assert run(reading) == RunReport(read=1)
    assert claude.questions == [("read", ["A3", "A2", "A1"]), ("read", ["A3"])]


def test_a_pass_that_is_ending_does_not_ask_whether_claude_works(world, site, claude, reading):
    claude.leaves_out = {"odd"}
    claude.on = lambda kind, names: reading.wind_down()
    online(world, site, "odd")
    assert run(reading) == RunReport()
    assert claude.questions == [("read", ["odd"])]


def test_a_pass_that_is_cut_loses_nothing(world, site, claude, reading):
    async def cut_at_the_second_question() -> None:
        asked = asyncio.Event()
        claude.on = lambda kind, names: len(claude.questions) == 2 and asked.set()
        going = asyncio.create_task(reading.run())
        await asked.wait()
        going.cancel()
        with pytest.raises(asyncio.CancelledError):
            await going

    names = [f"A{number}" for number in range(AT_ONCE)]
    online(world, site, *names)
    asyncio.run(cut_at_the_second_question())
    assert all(world.listing(name).read_at for name in names)
    claude.questions.clear()
    assert run(reading) == RunReport(weighed=AT_ONCE)


def test_a_pass_does_not_go_on_for_ever(world, site, claude, reading):
    claude.on = lambda kind, names: world.clock.computer_sleeps(AT_A_STRETCH / 4)
    online(world, site, *(f"A{number}" for number in range(AT_ONCE * 3)))
    assert run(reading) == RunReport(read=2 * AT_ONCE, weighed=2 * AT_ONCE)
    assert reading.wanted()


# What changes while Claude answers


def test_a_text_that_has_changed_is_read_again(world, site, claude, reading):
    def change(kind, names):
        if len(claude.questions) == 1:
            open_again(world, site, "A1", "maison avec garage")

    online(world, site, "A1")
    claude.on = change
    assert run(reading) == RunReport(read=1, weighed=1)
    assert claude.about("read") == [["A1"], ["A1"]]
    assert claude.sheets["A1"].description == "A1 : maison avec garage."


def test_a_home_too_dear_for_a_while_is_not_weighed_twice(world, site, claude, reading):
    def change(kind, names):
        if kind == "weigh":
            open_again(world, site, "A1", price=400_000)

    online(world, site, "A1", price=300_000)
    claude.on = change
    assert run(reading) == RunReport(read=1, weighed=1)
    assert world.outcomes("A1") == {1: Outcome.DISCARDED}
    claude.on = lambda kind, names: None
    open_again(world, site, "A1", price=290_000)
    world.collect()
    assert run(reading) == RunReport()
    assert verdict(world, "A1").summary == "Une phrase sur A1."


def test_a_sentence_about_a_home_that_has_changed_is_not_kept(world, site, claude, ruled):
    def change(kind, names):
        if claude.about("weigh") == [["A1"]]:
            open_again(world, site, "A1", living_area=70)

    judged_again(world, LARGE)
    online(world, site, "A1", living_area=80)
    claude.on = change
    assert run(ruled) == RunReport(read=1, weighed=1)
    assert claude.about("weigh") == [["A1"], ["A1"]]
    assert claude.wishes == [(CALM,), ()], "its opinion was kept: the text is the same"
    (told,) = [one.reason for one in claude.homes["A1"].judgments if one.key == "living_area"]
    assert told.startswith("70")


def test_a_home_whose_sentence_is_never_kept_is_left_alone(
    world, site, claude, reading, monkeypatch
):
    """Whatever the cause, Claude is not asked for ever."""

    def often(kind, names):
        assert len(claude.questions) < 10

    monkeypatch.setattr(Matches, "weighed", lambda *_: False)
    claude.on = often
    online(world, site, "A1")
    assert run(reading) == RunReport(read=1)
    assert claude.about("weigh") == [["A1"]] * TRIES


def test_an_opinion_on_a_text_that_has_changed_is_not_kept(world, site, claude, reading):
    def change(kind, names):
        if len(claude.about("weigh")) == 1:
            open_again(world, site, "A1", "maison sur une route passante")

    online(world, site, "A1")
    claude.on = change
    assert run(reading) == RunReport(read=2, weighed=1)
    assert claude.about("weigh") == [["A1"], ["A1"]]
    assert claude.sheets["A1"].description == "A1 : maison sur une route passante."


def test_a_text_that_changes_just_after_the_opinions_drops_the_sentence(
    world, site, claude, reading, monkeypatch
):
    def slow(kit, property_id):
        if claude.about("weigh") == [["A1"]]:
            open_again(world, site, "A1", "maison sur une route passante")
        judge_property(kit, property_id)

    monkeypatch.setattr(steps, "judge_property", slow)
    online(world, site, "A1")
    assert run(reading) == RunReport(read=2, weighed=1)
    assert claude.about("weigh") == [["A1"], ["A1"]]


# Several listings of the same home


FORGE = "maison et ancienne forge"


def in_doubt(world: World, site: Site) -> None:
    """Two listings that only Claude can tell apart: a single page gives the year."""
    online(world, site, "A1", text=FORGE, year_built=1998, living_area=112)
    online(world, site, "B1", text=FORGE, price=310_000)


def together(world: World, *names: str) -> bool:
    return len({world.listing(name).property_id for name in names}) == 1


def test_a_doubt_is_settled_once_both_are_read_then_they_are_weighed_as_one(
    world, site, claude, reading
):
    claude.likeness = Likeness.SAME
    in_doubt(world, site)
    assert run(reading) == RunReport(read=2, joined=1, weighed=1)
    assert [kind for kind, _ in claude.questions] == ["read", "compare", "weigh"]
    (pair,) = claude.pairs
    assert pair.one.text.strip() == "A1 : maison et ancienne forge."
    assert [line.replace("\u202f", " ") for line in pair.fields] == [
        "Maison, Nantes, 112 m², 5 pièces, construction de 1998, 300 000 €",
        "Maison, Nantes, 5 pièces, 310 000 €",
    ]
    assert together(world, "A1", "B1")
    shown = claude.homes["A1"].sheet
    assert shown.description == "A1 : maison et ancienne forge.\n\nB1 : maison et ancienne forge."
    assert "living_area" in shown.known
    assert verdict(world, "B1").summary == "Une phrase sur A1."
    assert not reading.wanted()


def test_a_doubt_that_claude_can_not_settle_is_asked_about_once(world, site, claude, reading):
    in_doubt(world, site)
    assert run(reading) == RunReport(read=2, weighed=2)
    assert claude.names("compare") == ["A1"]
    assert not together(world, "A1", "B1")
    world.collect(after=DAY + HOUR)  # both pages are read again, and say the same
    assert not reading.wanted()


def test_what_was_found_of_a_text_that_has_changed_is_not_kept(world, site, claude, reading):
    def change(kind, names):
        if claude.about("compare") == [["A1"]]:
            open_again(world, site, "B1", "maison avec forge et véranda", price=310_000)

    claude.on, claude.likeness = change, Likeness.SAME
    in_doubt(world, site)
    assert run(reading) == RunReport(read=3, joined=1, weighed=2)
    assert claude.about("read") == [["B1", "A1"], ["B1"]]
    assert [pair.other.text.strip() for pair in claude.pairs] == [
        "B1 : maison et ancienne forge.",
        "B1 : maison avec forge et véranda.",
    ]


def test_two_texts_with_nothing_rare_in_common_cost_no_question(world, site, claude, reading):
    claude.likeness = Likeness.SAME
    online(world, site, "A1", text="maison avec jardin clos", year_built=1998, living_area=112)
    online(world, site, "B1", text="maison avec jardin clos", price=310_000)
    assert run(reading) == RunReport(read=2, weighed=2)
    assert claude.about("compare") == []
    assert not together(world, "A1", "B1")
    assert world.store.homes.doubts(9) == [], "settled once and for all"
    assert not reading.wanted()


def test_a_comparison_that_fails_keeps_nobody_waiting(world, site, claude, reading):
    def trouble(kind, names):
        if kind == "compare":
            raise USELESS

    claude.on = trouble
    in_doubt(world, site)
    for _ in range(TRIES + 1):  # Claude is to blame, not these two: they are asked about again
        with pytest.raises(BrainReplyError):
            run(reading)
    assert verdict(world, "A1").summary and verdict(world, "B1").summary
    claude.on, claude.likeness = lambda kind, names: None, Likeness.SAME
    assert run(reading) == RunReport(joined=1, weighed=1)


def test_two_listings_that_claude_never_compares_are_left_apart(world, site, claude, reading):
    def silent(kind, names):
        claude.leaves_out = {"A1"} if kind == "compare" else set()

    claude.on = silent
    in_doubt(world, site)
    assert run(reading) == RunReport(read=2, weighed=2)
    assert claude.about("compare") == [["A1"], [CONTROLLED]] * TRIES
    assert not reading.wanted()


def test_a_home_is_weighed_again_once_its_new_text_is_read(world, site, claude, reading):
    online(world, site, "A1", year_built=1998)
    run(reading)
    claude.questions.clear()
    online(world, site, "B1", year_built=1998)
    assert together(world, "A1", "B1"), "rules were enough"
    assert world.store.matches.unweighed(1, 9) == [], "what the new one says comes first"
    assert run(reading) == RunReport(read=1, weighed=1)
    assert claude.questions == [("read", ["B1"]), ("weigh", ["A1"])]


def test_a_home_split_while_claude_answers_is_weighed_again(world, site, claude, reading):
    """The sentence would speak of the garden of the other one."""

    def change(kind, names):
        if claude.about("weigh") == [["A1"]]:
            other = world.listing("B1")
            world.store.homes.separate(other.id, other.property_id, world.clock.now())

    online(world, site, "A1", "B1", year_built=1998)
    claude.on = change
    assert run(reading) == RunReport(read=2, weighed=2)
    for name in ("A1", "B1"):
        assert verdict(world, name).summary == f"Une phrase sur {name}."
        assert claude.homes[name].sheet.description == f"{name} : maison de ville."


def test_a_home_joined_while_claude_answers_is_weighed_again(world, site, claude, reading):
    def change(kind, names):
        if sorted(names) == ["A1", "B1"] and kind == "weigh":
            one, other, same = world.listing("A1"), world.listing("B1"), Comparison(Likeness.SAME)
            world.store.homes.settle(one, other, same, Judge.RULES, world.clock.now())

    online(world, site, "A1", year_built=1998)
    online(world, site, "B1", year_built=2004)
    claude.on = change
    assert run(reading) == RunReport(read=2, weighed=1)
    assert "B1 : " in claude.homes["A1"].sheet.description
    assert not reading.wanted()


@pytest.mark.parametrize(
    ("finding", "asked"),
    [(Finding.MET, ()), (Finding.NOT_MET, ()), (Finding.UNKNOWN, (CALM,))],
)
def test_another_text_may_settle_a_wish_that_the_first_one_left_open(
    world, site, claude, reading, finding, asked
):
    claude.finding = finding
    online(world, site, "A1", year_built=1998)
    run(reading)
    claude.finding = Finding.MET
    online(world, site, "B1", year_built=1998)
    run(reading)
    assert claude.wishes == [(CALM,), asked]
    after = Finding.MET if asked else finding
    assert verdict(world, "A1").judgments[-1].finding is after
    assert not reading.wanted()


@pytest.mark.parametrize("quote", [None, "mots que personne n'a écrits"])
def test_a_wish_that_no_text_settles_is_not_asked_again(world, site, claude, ruled, quote):
    claude.finding, claude.quotes = Finding.UNKNOWN, lambda name: quote
    online(world, site, "A1", year_built=1998, living_area=80)
    online(world, site, "B1", year_built=1998, living_area=80)
    world.compare = lambda *both: Comparison(Likeness.SAME)
    world.collect(after=DAY + HOUR)
    assert together(world, "A1", "B1")
    run(ruled)
    judged_again(world, LARGE)  # it lacks something new: another sentence is needed
    assert run(ruled) == RunReport(weighed=1)
    assert claude.wishes == [(CALM,), ()]


@pytest.mark.parametrize("text", ["", "B1 : maison de ville."])
def test_a_text_that_can_not_be_read_keeps_no_home_waiting(world, site, claude, reading, text):
    """None at all, or one that Claude never manages to read: it is not shown again."""
    claude.on = lambda kind, names: claude.leaves_out.update({"B1"} if kind == "read" else ())
    online(world, site, "A1", year_built=1998)
    site.sell("B1", year_built=1998).description = text
    world.collect()
    assert together(world, "A1", "B1")
    assert run(reading) == RunReport(read=1, weighed=1)
    assert claude.homes["A1"].sheet.description.startswith("A1 : maison de ville.")
    assert "B1 : " not in claude.homes["A1"].sheet.description
    assert not reading.wanted()


def test_a_wish_that_only_a_withdrawn_listing_settled_is_asked_again(world, site, claude, reading):
    claude.quotes = lambda name: "au calme"
    online(world, site, "A1", year_built=1998)
    site.sell("B1", year_built=1998).description = "B1 : maison au calme."
    world.collect()
    run(reading)
    claude.wishes.clear()
    world.store.listings.withdraw([world.listing("B1").id], world.clock.now())
    judged_again(world)
    assert verdict(world, "A1").judgments[-1].finding is Finding.UNKNOWN
    run(reading)
    assert claude.wishes == [(CALM,)]


def test_an_opinion_leaves_with_the_listing_that_proves_it(world, site, claude, reading):
    claude.quotes = lambda name: "au calme"
    online(world, site, "A1", year_built=1998)
    site.sell("B1", year_built=1998).description = "B1 : maison au calme."
    world.collect()
    run(reading)
    one, other = world.listing("A1"), world.listing("B1")
    assert one.property_id == other.property_id
    assert set(world.store.opinions.of([one.id, other.id])) == {other.id}

    world.store.homes.separate(other.id, one.property_id, world.clock.now())
    world.collect()
    findings = [verdict(world, name).judgments[-1].finding for name in ("A1", "B1")]
    assert findings == [Finding.UNKNOWN, Finding.MET]
    claude.wishes.clear()
    assert run(reading) == RunReport(weighed=2)
    assert sorted(claude.wishes) == [(), (CALM,)], "what is known of the other is not asked again"


def test_only_the_texts_that_their_sites_let_are_shown(tmp_path, claude):
    world = World.open(tmp_path / "scout.db", Site("un"), Site("deux"))
    world.search(AT_LEAST_FOUR_ROOMS, id=1, wishes=(CALM,))
    for number, site in enumerate(world.sites, 1):
        advert = site.sell(f"A{number}", year_built=1998, price=300_000 + number)
        advert.description = f"A{number} : maison de ville."
    assert world.collect().joined == 1
    reading = a_pass(world, claude)
    assert run(reading) == RunReport(read=2, weighed=1)
    assert "A2 : maison de ville." in claude.homes["A1"].sheet.description
    world.store.sources.lets("deux", Texts.NOT_BY_AI)  # it has changed its mind
    judged_again(world, wishes=(CALM, BRIGHT))
    assert run(reading) == RunReport(weighed=1)
    assert claude.homes["A1"].sheet.description == "A1 : maison de ville."


# --- What the user sends, and the alerts --------------------------------------------


def send(world: World, name: str) -> Capture:
    """A text that no rule could read."""
    captures, words = world.store.captures, f"{name} {CALM}, de belles pièces."
    sent = captures.add(Channel.PASTE, words, world.clock.now())
    captures.leave_to_claude(sent, words)
    return captures.get(sent)


ALERTS = Mailbox(address="mes.alertes@exemple.fr", server="imap.exemple.fr")


def alert(world: World, *names: str, portal: str = "pap") -> None:
    """One of today, with these listings that no rule could read."""
    mailbox, now = world.store.mailbox, world.clock.now()
    if mailbox.state() is None:
        mailbox.connect(ALERTS, now)
    cards = [Card(text=f"{name}\nMaison", url=f"https://www.pap.fr/{name}") for name in names]
    uid = 1 + len(mailbox.alerts(now - DAY))
    mailbox.saw(ALERTS, 1, uid, portal=portal, sent_at=now, cards=cards)


def seen(world: World) -> AlertSeen:
    """What came of the last alert."""
    return world.store.mailbox.alerts(world.clock.now() - DAY)[0]


def test_what_the_user_sends_goes_ahead_of_all_the_rest(world, site, claude, reading):
    """A page sent while Claude reads waits for a single answer."""
    online(world, site, "A1")
    first, later = send(world, "first"), []
    claude.on = lambda kind, names: kind == "read" and later.append(send(world, "later"))
    assert run(reading) == RunReport(read=3, weighed=3)
    kinds = [(kind, names) for kind, names in claude.questions if kind != "weigh"]
    assert kinds == [("page", ["first"]), ("read", ["A1"]), ("page", ["later"])]
    for sent in (first, *later):
        read = world.store.captures.get(sent.id)
        assert read.status is CaptureStatus.READ
        assert world.store.listings.get(read.listing_id).known.rooms == 5


def test_a_text_without_any_home_is_refused_not_asked_about_again(world, claude, reading):
    sent = send(world, "recipe")
    claude.said["recipe"] = None
    assert run(reading) == RunReport()
    assert claude.questions == [("page", ["recipe"])]
    refused = world.store.captures.get(sent.id)
    assert refused.status is CaptureStatus.FAILED
    assert "pas trouvé d'annonce" in refused.problem


def test_a_page_that_claude_never_reads_is_given_up_and_the_others_are_read(
    world, site, claude, reading
):
    online(world, site, "A1")
    odd, sound = send(world, "odd"), send(world, "sound")
    claude.leaves_out.add("odd")
    assert run(reading) == RunReport(read=2, weighed=2)
    assert claude.names("page") == sorted([*["odd"] * TRIES, *[CONTROLLED] * TRIES, "sound"])
    assert "n'a pas réussi" in world.store.captures.get(odd.id).problem
    assert world.store.captures.get(sound.id).status is CaptureStatus.READ


@pytest.mark.parametrize("found", [True, False])
def test_a_page_is_not_to_blame_when_claude_reads_none(world, site, claude, reading, found):
    """The rest is done all the same, then the pass fails: the page keeps its tries."""
    online(world, site, "A1")
    sent = send(world, "first")
    claude.leaves_out.add("first")
    if found:
        claude.leaves_out.add(CONTROLLED)
    else:  # an answer, but nothing in an ordinary listing
        claude.said[CONTROLLED] = None
    with pytest.raises(BrainReplyError):
        run(reading)
    assert claude.about("read") == [["A1"]]
    assert claude.about("page") == [["first"], [CONTROLLED]]
    waiting = world.store.captures.get(sent.id)
    assert (waiting.status, waiting.tries) == (CaptureStatus.WAITING, 0)


def test_the_listings_of_an_alert_are_read_together(world, claude, reading):
    alert(world, "one", "two")
    assert reading.wanted()
    assert run(reading) == RunReport(read=2)
    assert claude.questions == [("cards", ["one", "two"])]
    assert (seen(world).found, seen(world).unread, seen(world).waiting) == (2, 0, 0)
    (listing,) = world.store.listings.at("https://www.pap.fr/one")
    assert (listing.title, listing.channel) == ("Maison one", Channel.MAIL)
    assert (listing.known.price, listing.known.rooms) == (300_000, 5)
    assert {fact.origin for fact in listing.facts} == {Origin.ADDRESS}
    assert world.asked == []


def test_what_an_alert_says_in_a_sentence_is_read_too(world, claude, ruled):
    """Claude finds the rooms there, and says what it thinks of the wish. Without the page, a home
    has no score, and what is missing may still be found."""
    known = {"kind": Kind.HOUSE, "city": "Nantes", "price": 300_000}
    said = CardRead(title="Maison", facts=facts(Origin.ADDRESS, **known))
    words = "one, une maison lumineuse au fond d'une impasse, avec un jardin et de belles pièces."
    card = Card(text=f"Maison\nNantes\n300 000 €\n{words}", url="https://www.pap.fr/one")
    claude.finding = Finding.UNKNOWN
    keep_card(world.kit, BY_KEY["pap"], card, said, world.clock.now())
    assert ruled.wanted()
    assert run(ruled) == RunReport(read=1, weighed=1)
    (listing,) = world.store.listings.at("https://www.pap.fr/one")
    assert (listing.description, listing.known.rooms) == (words, 5)
    verdict = world.store.matches.of(listing.property_id)[1]
    reasons = {one.key: one.reason for one in verdict.judgments}
    assert reasons[wish_key(CALM)] == f"« {CALM} » : rien trouvé dans son texte"
    assert (verdict.outcome, verdict.score) == (Outcome.KEPT, None)
    assert (world.asked, ruled.wanted()) == ([], False)


@pytest.mark.parametrize(
    ("facts", "unread"),
    [
        ({"transaction": Transaction.RENT}, 0),  # nothing is missing
        ({"kind": Kind.OTHER}, 0),
        ({"city": "", "price": 1}, None),
    ],
)
def test_a_listing_of_an_alert_that_scout_does_not_keep(world, claude, reading, facts, unread):
    alert(world, "one", "two")
    if unread is None:  # too little to know which home it is
        said = tuple(one for one in a_house("one").facts if one.name in ("kind", "rooms"))
        claude.said["one"] = PageRead("Maison", "", said)
    else:
        claude.said["one"] = a_house("one", **facts)
    assert run(reading) == RunReport(read=1)
    assert (seen(world).found, seen(world).unread, seen(world).waiting) == (1, unread is None, 0)


def test_the_alert_of_a_site_that_this_scout_does_not_know(world, claude, reading):
    alert(world, "one", portal="inconnu")
    assert run(reading) == RunReport()
    assert (seen(world).found, seen(world).unread, seen(world).waiting) == (0, 1, 0)


def test_a_listing_of_an_alert_that_claude_never_reads_is_given_up(world, claude, reading):
    alert(world, "odd", "sound")
    claude.leaves_out.add("odd")
    assert run(reading) == RunReport(read=1)
    alone = [names for names in claude.about("cards") if names != ["odd", "sound"]]
    assert alone == [["odd"], [CONTROLLED]] * CARD_TRIES
    assert (seen(world).found, seen(world).unread, seen(world).waiting) == (1, 1, 0)
    assert not reading.wanted()
