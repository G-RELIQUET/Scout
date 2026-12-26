"""What a pass asks of Claude, in which order, and what it does of each answer."""

import asyncio
from collections.abc import Callable, Sequence
from datetime import timedelta

import pytest

from scout.brain.prompts import AT_ONCE
from scout.brain.schemas import Reading, Sheet, Weighing
from scout.brain.score_listing import Home
from scout.core.criteria import Between, Criterion, Level
from scout.core.errors import BrainReplyError, BudgetReachedError, StoreError
from scout.core.listing import Fact, Origin
from scout.core.state import RunReport
from scout.core.verdict import Finding, Opinion, Outcome, Verdict, wish_key
from scout.search import rules
from scout.search.sources.base import Page
from scout.search.steps import judge_again
from scout.search.steps import reading as steps
from scout.search.steps.judging import judge_property
from scout.search.steps.reading import AT_A_STRETCH, CONTROL, Reader, ReadingPass
from scout.store.matches import TRIES, Matches
from tests.search.steps.world import AT_LEAST_FOUR_ROOMS, Site, World

CALM, BRIGHT = "au calme", "lumineux"
CONTROLLED = CONTROL.description.split()[0]
USELESS = BrainReplyError("Claude n'a pas donné de réponse utilisable.")


def five_rooms(name: str) -> tuple[Fact, ...]:
    return (Fact("rooms", 5, Origin.TEXT, f"{name} : 5 pièces"),)


class Claude:
    """Finds five rooms everywhere, and peace and quiet too. Notes each question by its names."""

    def __init__(self) -> None:
        self.questions: list[tuple[str, list[str]]] = []
        self.sheets: dict[str, Sheet] = {}
        self.homes: dict[str, Home] = {}
        self.wishes: list[tuple[str, ...]] = []  # of each question about homes
        self.finding = Finding.MET
        self.facts: dict[str, tuple[Fact, ...]] = {}
        self.leaves_out: set[str] = set()
        self.says: Callable[[str, list[str]], str | None] = lambda name, names: (
            f"Une phrase sur {name}."
        )
        self.breaks: set[str] = set()  # wishes on which nothing can be asked
        self.on: Callable[[str, list[str]], None] = lambda kind, names: None

    async def read(self, sheets: Sequence[Sheet]) -> dict[int, Reading]:
        names = await self._note("read", sheets)
        return {
            place: Reading(self.facts.get(name, five_rooms(name)))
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
                tuple(Opinion(wish, self.finding, f"{name} au calme") for wish in wishes),
                self.says(name, names),
            )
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


@pytest.fixture
def reading(world: World, claude: Claude) -> ReadingPass:
    """One search: four rooms at least, and peace and quiet. No site gives the rooms."""
    world.search(AT_LEAST_FOUR_ROOMS, id=1, wishes=(CALM,))
    return ReadingPass(world.kit, Reader(claude.read, claude.weigh))


@pytest.fixture
def ruled(world: World, claude: Claude) -> ReadingPass:
    """The same pass with the real rules, that say why."""
    world.judge = rules.judge
    world.search(AT_LEAST_FOUR_ROOMS, id=1, wishes=(CALM,))
    return ReadingPass(world.kit, Reader(claude.read, claude.weigh))


def online(world: World, site: Site, *names: str, **states) -> None:
    for name in names:
        site.sell(name, **states).description = f"{name} : maison de ville."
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


def test_what_is_out_of_the_question_is_never_asked_about(world, site, claude, reading):
    online(world, site, "dear", price=900_000)
    site.sell("wordless")
    online(world, site, "sold")
    world.store.listings.withdraw([world.listing("sold").id], world.clock.now())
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
