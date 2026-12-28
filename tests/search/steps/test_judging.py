"""Every property held against the searches of the user, in their latest form."""

import asyncio
import threading

import pytest

from scout.core.criteria import Between, Communes, Criterion, Level, Place, Trip
from scout.core.errors import PageClosedError
from scout.core.listing import Channel, Fact, ListingDraft, Origin
from scout.core.pairs import Comparison, Judge, Likeness
from scout.core.public import Said, Service
from scout.core.state import Texts
from scout.core.travel import questions
from scout.core.verdict import Finding, Opinion, Outcome, trip_key, wish_key
from scout.search import rules
from scout.search.steps import judge_again, judging
from scout.search.steps.judging import look_for
from scout.store.matches import TRIES
from tests.fakes import NANTES, START, a_search, a_square
from tests.search.steps.world import (
    AT_MOST_TWO_DAYS_OLD,
    DAY,
    NANTES_AND_REZE,
    Site,
    World,
    judge,
)

KEPT, DISCARDED = {1: Outcome.KEPT}, {1: Outcome.DISCARDED}
WORK = Trip("Travail", Place("Nantes", 47.2382, -1.5603), minutes=30, level=Level.REQUIRED)
SHOWN = Trip("Famille", Place("Angers", 47.4784, -0.5632))


def at_most(price: int) -> Criterion:
    return Criterion("price", Level.REQUIRED, Between(maximum=price))


@pytest.fixture
def read(world, site) -> World:
    """Five listings whose pages were read, from 100 000 to 500 000 €."""
    for number in range(1, 6):
        site.sell(f"A{number}", price=number * 100_000)
    world.collect()
    world.asked.clear()
    return world


def test_a_modified_search_is_applied_without_opening_a_page(read):
    assert [read.outcomes(f"A{n}") for n in range(1, 6)] == [KEPT] * 3 + [DISCARDED] * 2
    read.search(at_most(150_000), id=1)
    assert asyncio.run(judge_again(read.kit)) == 2
    assert [read.outcomes(f"A{n}") for n in range(1, 6)] == [KEPT] + [DISCARDED] * 4
    assert asyncio.run(judge_again(read.kit)) == 0
    assert read.asked == []


def test_each_home_gets_a_score_and_a_judgment_on_each_wish(read):
    """From what Claude has already said: nothing is asked here."""
    read.search(at_most(150_000), id=1, wishes=("au calme", "lumineux"))
    quiet = read.listing("A1")
    met = Opinion("au calme", Finding.MET, "impasse tranquille")
    read.store.opinions.save(quiet, [met], START)
    asyncio.run(judge_again(read.kit))
    verdict = read.store.matches.of(quiet.property_id)[1]
    assert [(one.key, one.finding, one.quote) for one in verdict.judgments] == [
        ("price", Finding.MET, None),
        (wish_key("au calme"), Finding.MET, "impasse tranquille"),
        (wish_key("lumineux"), Finding.UNKNOWN, None),
    ]
    assert (verdict.outcome, verdict.score) == (Outcome.KEPT, 83.3)
    discarded = read.store.matches.of(read.listing("A2").property_id)[1]
    assert (discarded.outcome, discarded.score) == (Outcome.DISCARDED, None)


def test_a_wish_that_claude_never_spoke_of_says_why(world, site):
    """« Pas encore » would be a promise: nobody is going to look at some of these."""
    site.sell("wordless")
    for name in ("waiting", "unread", "unweighed"):
        site.sell(name).description = "Maison au calme."
    world.search(at_most(400_000), id=1, wishes=("lumineux",))
    world.collect()
    for _ in range(TRIES):
        world.store.listings.not_read([world.listing("unread").id])
        world.store.matches.not_weighed(1, [world.listing("unweighed").property_id])
    asyncio.run(judge_again(world.kit))

    def said(name: str) -> str:
        return world.store.matches.of(world.listing(name).property_id)[1].judgments[-1].reason

    assert said("wordless") == "« lumineux » : cette annonce n'a pas de description"
    assert said("waiting") == "« lumineux » : Claude ne s'est pas encore prononcé"
    assert said("unread") == said("unweighed")
    assert said("unread") == "« lumineux » : Claude n'a pas réussi à se prononcer"


def test_an_alert_says_nothing_of_a_wish(world, site):
    """« Pas encore » would be a promise: Scout never opens the pages of a big site."""

    def seen(number: str) -> int:
        """In an alert. Its home, not judged yet."""
        said = {"price": 300_000, "city": "Nantes", "postcode": "44000"}
        draft = ListingDraft(
            source="leboncoin",
            external_id=number,
            channel=Channel.MAIL,
            facts=tuple(Fact(name, value, Origin.ADDRESS) for name, value in said.items()),
        )
        return world.store.listings.save(draft, START).listing.property_id

    world.search(at_most(400_000), id=1, wishes=("lumineux",))
    alone, with_another = seen("2900000001"), seen("2900000002")
    world.limit = 0
    site.sell("A1")  # its page will be opened tomorrow
    world.collect()
    other = world.store.board.estate(with_another).listings[0]
    found = Comparison(Likeness.SAME)
    world.store.homes.settle(world.listing("A1"), other, found, Judge.RULES, START)
    asyncio.run(judge_again(world.kit))

    def said(home: int) -> str:
        return world.store.matches.of(home)[1].judgments[-1].reason

    assert said(alone) == "« lumineux » : une alerte n'en dit rien"
    together = world.listing("A1").property_id
    assert said(together) == "« lumineux » : Claude ne s'est pas encore prononcé"


def test_a_wish_on_a_text_that_claude_may_not_read_is_left_to_the_user(world, site):
    site.sell("A1").description = "Maison au calme."
    site.sell("wordless")
    world.store.sources.lets("exemple", Texts.NOT_BY_AI)
    world.search(at_most(400_000), id=1, wishes=("lumineux",))
    world.collect()

    def said(name: str) -> str:
        return world.store.matches.of(world.listing(name).property_id)[1].judgments[-1].reason

    reason = "à vous de voir, ce site ne veut pas que Claude lise ses textes"
    assert said("A1") == f"« lumineux » : {reason}"
    assert said("wordless") == "« lumineux » : cette annonce n'a pas de description"


def test_a_home_is_only_scored_once_its_page_is_read(world, site):
    """Nor is a page that Scout may not read said to have no description."""
    site.sell("closed").at_the_door = PageClosedError("Page fermée aux programmes.")
    site.sell("open")
    world.search(at_most(400_000), id=1, wishes=("lumineux",))
    world.limit = 0
    world.collect()

    def said(name: str):
        verdict = world.store.matches.of(world.listing(name).property_id)[1]
        return verdict.score, verdict.judgments[-1].reason

    not_yet = "« lumineux » : Claude ne s'est pas encore prononcé"
    assert (said("closed"), said("open")) == ((None, not_yet), (None, not_yet))
    world.limit = 300
    world.collect()
    assert said("closed") == (None, "« lumineux » : Scout n'a pas pu lire cette annonce")
    assert said("open") == (75, "« lumineux » : cette annonce n'a pas de description")


# Several listings of the same home


@pytest.fixture
def shared(world, site) -> World:
    """Two listings of the same home, the first one at a lower price."""
    for number in (1, 2):
        advert = site.sell(f"A{number}", price=number * 1_000 + 300_000, year_built=1998)
        advert.description = "Maison de ville."
    world.search(at_most(400_000), id=1, wishes=("au calme",))
    assert world.collect().joined == 1
    return world


def of_the_wish(world: World):
    asyncio.run(judge_again(world.kit))
    return world.store.matches.of(world.listing("A1").property_id)[1].judgments[-1]


@pytest.mark.parametrize(
    ("findings", "expected"),
    [
        ((Finding.MET, Finding.NOT_MET), Finding.MET),  # the first one speaks for the home
        ((Finding.NOT_MET, Finding.MET), Finding.NOT_MET),
        ((Finding.UNKNOWN, Finding.NOT_MET), Finding.NOT_MET),  # it does not say: the other does
        ((None, Finding.MET), Finding.MET),
        ((Finding.UNKNOWN, None), Finding.UNKNOWN),
    ],
)
def test_a_wish_is_settled_by_the_first_text_that_speaks_of_it(shared, findings, expected):
    for number, finding in enumerate(findings, 1):
        if finding is not None:
            said = Opinion("au calme", finding, f"mots de A{number}")
            shared.store.opinions.save(shared.listing(f"A{number}"), [said], START)
    wish = of_the_wish(shared)
    assert wish.finding is expected
    settled_by = 1 if findings[0] is expected else 2
    assert wish.quote == f"mots de A{settled_by}"


def test_what_a_withdrawn_listing_said_no_longer_counts(shared):
    said = Opinion("au calme", Finding.MET, "impasse")
    shared.store.opinions.save(shared.listing("A2"), [said], START)
    assert of_the_wish(shared).finding is Finding.MET
    shared.store.listings.withdraw([shared.listing("A2").id], START)
    assert of_the_wish(shared).finding is Finding.UNKNOWN


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({}, "Claude ne s'est pas encore prononcé"),
        ({"text": ""}, "Claude ne s'est pas encore prononcé"),  # the other one has a text
        ({"tries": TRIES}, "Claude ne s'est pas encore prononcé"),  # the other one is to be read
        ({"tries": TRIES, "text": ""}, "Claude n'a pas réussi à se prononcer"),
    ],
)
def test_a_home_waits_for_claude_as_long_as_one_of_its_texts_does(world, site, change, reason):
    for number in (1, 2):
        advert = site.sell(f"A{number}", year_built=1998)
        advert.description = change.get("text", "Maison.") if number == 2 else "Maison."
    world.search(at_most(400_000), id=1, wishes=("au calme",))
    assert world.collect().joined == 1
    for _ in range(change.get("tries", 0)):
        world.store.listings.not_read([world.listing("A1").id])
    assert of_the_wish(world).reason == f"« au calme » : {reason}"


def test_a_text_that_claude_may_not_read_is_not_waited_for(tmp_path):
    world = World.open(tmp_path / "scout.db", Site("un"), Site("deux"))
    for number, site in enumerate(world.sites, 1):
        site.sell(f"A{number}", year_built=1998).description = "Maison."
    world.store.sources.lets("deux", Texts.NOT_BY_AI)
    world.search(at_most(400_000), id=1, wishes=("au calme",))
    assert world.collect().joined == 1
    listing = world.listing("A1", "un")
    for _ in range(TRIES):
        world.store.listings.not_read([listing.id])
    asyncio.run(judge_again(world.kit))
    wish = world.store.matches.of(listing.property_id)[1].judgments[-1]
    assert wish.reason == "« au calme » : Claude n'a pas réussi à se prononcer"


def test_the_age_of_a_listing_changes_by_itself(read):
    read.search(AT_MOST_TWO_DAYS_OLD, id=1)
    asyncio.run(judge_again(read.kit))
    assert read.outcomes("A1") == KEPT
    read.clock.computer_sleeps(3 * DAY)
    asyncio.run(judge_again(read.kit))
    assert read.outcomes("A1") == DISCARDED


def test_only_active_searches_and_listings_online_are_looked_at(read):
    read.search(at_most(150_000))
    read.search(at_most(150_000), active=False)
    read.store.listings.withdraw([read.listing("A5").id], START)
    judged = []
    read.judge = lambda search, listing, *rest: (
        judged.append((search.id, listing.external_id)) or judge(search, listing, *rest)
    )
    asyncio.run(judge_again(read.kit))
    assert judged == [(search, f"A{n}") for search in (1, 2) for n in range(1, 5)]
    assert read.outcomes("A2") == {1: Outcome.KEPT, 2: Outcome.DISCARDED}


def test_a_listing_outside_the_zone_of_a_search_has_no_verdict(world, site):
    world.search(NANTES_AND_REZE, id=1)
    site.sell("A1")
    site.sell("around", place="reze-44400")
    world.collect()
    assert (world.outcomes("A1"), world.outcomes("around")) == (KEPT, KEPT)
    world.search(id=1)
    judged = []
    world.judge = lambda search, listing, *rest: (
        judged.append(listing.external_id) or judge(search, listing, *rest)
    )
    asyncio.run(judge_again(world.kit))
    assert (world.outcomes("A1"), world.outcomes("around")) == (KEPT, {})
    assert judged == ["A1"]


def test_a_page_that_names_an_unknown_place_does_not_make_its_listing_vanish(world, site):
    site.sell("A1", city="Quartier des Fleurs", postcode="99999")
    world.collect()
    assert world.listing("A1").known.city == "Quartier des Fleurs"
    assert world.outcomes("A1") == KEPT


def test_a_listing_that_can_not_be_judged_is_to_check_and_stops_nobody(read, caplog):
    def breaks_on_one(search, listing, *rest):
        if listing.external_id == "A5":
            raise KeyError("odd")
        return judge(search, listing, *rest)

    read.judge = breaks_on_one
    read.search(at_most(150_000), trips=(WORK, SHOWN), id=1)
    asyncio.run(judge_again(read.kit))
    assert [read.outcomes(f"A{n}") for n in range(1, 5)] == [KEPT] + [DISCARDED] * 3
    (verdict,) = read.store.matches.of(read.listing("A5").property_id).values()
    assert verdict.outcome is Outcome.TO_CHECK
    keys = [one.key for one in verdict.judgments]
    assert {"price", trip_key(WORK.name)} <= set(keys)
    assert trip_key(SHOWN.name) not in keys
    assert all("défaut de Scout" in one.reason for one in verdict.judgments)
    assert caplog.records[0].exc_info[0] is KeyError


def test_a_home_is_held_against_a_trip_once_the_ign_has_answered(world, site):
    world.judge = rules.judge
    site.sell("near", latitude=47.23456, longitude=-1.54321)
    world.search(trips=(WORK,), id=1)
    world.collect()

    def said() -> Finding:
        (verdict,) = world.store.matches.of(world.listing("near").property_id).values()
        return next(one.finding for one in verdict.judgments if one.key == trip_key(WORK.name))

    assert said() is Finding.UNKNOWN
    outlines = {
        one: Said(answer=[list(point) for point in a_square(WORK.to, 0.01 * minutes).points])
        for minutes, one in questions(WORK).items()
    }
    world.store.public.keep(Service.TRIPS, outlines, START)
    asyncio.run(judge_again(world.kit))
    assert said() is Finding.MET


def test_a_search_that_waits_for_its_trips_asks_nothing_of_the_sites(world):
    """Else they would be visited over the wide circle that stands for a trip."""
    town, no_town = a_search(), Criterion("cities", Level.IGNORED, Communes((NANTES,)))
    waits = a_search(no_town, name="Près du travail", trips=(WORK,))
    wanted = look_for(world.kit, [town, waits])
    assert wanted.scope == look_for(world.kit, [town]).scope
    assert (wanted.lost, len(wanted.waiting), wanted.unknown) == ([], 1, [])
    assert look_for(world.kit, [waits]).scope.zones == ()


def test_a_search_changed_between_two_batches_counts_for_the_next(read, monkeypatch):
    monkeypatch.setattr(judging, "_BATCH", 2)
    judged = []

    def judge_and_change(search, listing, *rest):
        if not judged:
            read.search(at_most(150_000), id=1)
        judged.append((listing.external_id, search.get("price").setting.maximum))
        return judge(search, listing, *rest)

    read.judge = judge_and_change
    asyncio.run(judge_again(read.kit))
    old, new = 350_000, 150_000
    assert judged == [("A1", old), ("A2", old), ("A3", new), ("A4", new), ("A5", new)]


def test_the_latest_search_wins_when_two_judges_cross(read):
    """A page is being judged when the user lowers the price, and everything is judged again."""
    begun, go_on = threading.Event(), threading.Event()

    def slow_judge(*given):
        if threading.current_thread() is first:
            begun.set()
            go_on.wait(5)
        return judge(*given)

    read.judge = slow_judge
    home = read.listing("A2").property_id
    first = threading.Thread(target=judging.judge_property, args=(read.kit, home))
    second = threading.Thread(target=lambda: asyncio.run(judge_again(read.kit)))
    first.start()
    assert begun.wait(5)
    read.search(at_most(150_000), id=1)
    second.start()
    second.join(0.2)  # without waiting for its turn, it would end here
    go_on.set()
    first.join(5)
    second.join(5)
    assert read.outcomes("A2") == DISCARDED


def test_a_home_is_judged_from_the_first_of_its_listings_online(read):
    cheap, dear = read.listing("A1"), read.listing("A5")
    same = Comparison(Likeness.SAME)
    assert read.store.homes.settle(cheap, dear, same, Judge.RULES, START) == {cheap.property_id}
    outcomes = []
    for withdrawn in ([], [cheap.id], [dear.id]):
        read.store.listings.withdraw(withdrawn, START)
        judging.judge_property(read.kit, cheap.property_id)
        outcomes.append(read.outcomes("A1"))
    assert outcomes == [KEPT, DISCARDED, DISCARDED]  # nobody speaks any more: left as it is
