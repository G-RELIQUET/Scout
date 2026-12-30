"""The tour of the local agencies: looked at, then visited, a few at a time."""

import asyncio
import logging
from dataclasses import replace
from datetime import timedelta

import pytest

from scout.core.agency import Agency, Clues, Look, Standing
from scout.core.errors import (
    DailyLimitError,
    PageGoneError,
    SiteRefusedError,
    SiteUnreachableError,
    StoreError,
)
from scout.core.state import RunReport, SourceInfo, SourceStatus
from scout.search.steps import AgencyTour, agencies
from scout.store.agencies import SOLD_THERE
from tests.fakes import START, worked_daily
from tests.search.steps.world import DAY, HOUR, NANTES_AND_REZE, Site, World

READ = Look(
    standing=Standing.READ, reader="invented", clues=Clues(lists=("the list",)), notice="there"
)
CLOSED = Look(
    standing=Standing.CONDITIONS, clause="Toute extraction est interdite.", notice="there"
)
NO_NOTICE = Look(standing=Standing.CONDITIONS)
REFUSED = Look(standing=Standing.REFUSED)
SILENT = Look(standing=Standing.SILENT)
UNREADABLE = Look(standing=Standing.UNREADABLE)
NO_ANSWER = SiteUnreachableError("Ce site ne répond pas.")


class Street(World):
    """Local agencies, all near the search, and what comes of looking at each one."""

    looks: dict[str, Look | Exception | list]
    looked_at: list[str]
    near: list[str]  # the names of those around the search, the nearest first
    tour: AgencyTour

    def move_in(self, *names: str, look: Look | Exception | list = READ) -> Site:
        """Returns the site of the last one."""
        for name in names:
            site = Site(name)
            site.info = SourceInfo(
                key=f"{name}.example",
                label=name.title(),
                home=f"https://www.{name}.example",
                kinds=SOLD_THERE,
            )
            self.sites.append(site)
            self.looks[name] = look
            self.near.append(name)
        return self.sites[-1]

    def read(self, *, after: timedelta = timedelta()) -> RunReport:
        self.clock.computer_sleeps(after)
        self.looked_at.clear()
        self.asked.clear()
        return asyncio.run(self.tour.run())

    def standing(self, name: str) -> Standing:
        return self.store.agencies.get(f"{name}.example").look.standing

    async def look_at(self, info, fetch, readers) -> Look:
        name = info.key.removesuffix(".example")
        self.looked_at.append(name)
        await self.wait()
        look = self.looks[name]
        look = look.pop(0) if isinstance(look, list) else look
        if isinstance(look, Exception):
            raise look
        return look

    def around(self, known, scope, towns) -> tuple[Agency, ...]:
        homes = {site.info.key: site.info for site in self.sites}
        return tuple(
            Agency(site=info.key, name=info.label, home=info.home, offices=((47.2, -1.5),))
            for name in self.near
            if (info := homes[f"{name}.example"])
        )

    key = "invented"  # the street stands for the reader too

    def source(self, info: SourceInfo, clues: Clues) -> Site:
        assert clues == READ.clues
        return next(site for site in self.sites if site.info == info)


@pytest.fixture
def street(tmp_path, monkeypatch) -> Street:
    street = Street.open(tmp_path / "scout.db")
    street.looks, street.looked_at, street.near = {}, [], []
    monkeypatch.setattr(agencies, "look_at", street.look_at)
    monkeypatch.setattr(agencies, "near", street.around)
    street.tour = AgencyTour(street.kit, street, [street], tuple)
    return street


def test_a_site_that_can_be_read_is_visited_at_once(street):
    street.move_in("quai").sell("A1", "A2")
    street.move_in("pont", look=CLOSED).sell("B1")
    # What was already on sale when Scout began is no news.
    assert street.read() == RunReport(found=2, opened=2)
    assert street.online("quai.example") == {"A1", "A2"}
    assert sorted(street.asked) == ["A1", "A2"]
    assert (street.standing("quai"), street.standing("pont")) == (Standing.READ, CLOSED.standing)
    state = street.state("quai.example")
    assert (state.status, state.tried_at) == (SourceStatus.WORKING, START)


def test_what_is_new_at_an_agency_is_found_within_twelve_hours(street):
    quai = street.move_in("quai")
    quai.sell("A1")
    street.read()
    assert not street.tour.wanted()
    quai.sell("A2")
    street.clock.computer_sleeps(12 * HOUR)
    assert street.tour.wanted()
    assert street.read() == RunReport(found=2, new=1, opened=1)
    assert street.looked_at == []


def test_there_is_something_to_do_until_every_site_is_known(street):
    street.move_in("quai", look=CLOSED)
    assert street.tour.wanted()
    street.read()
    assert not street.tour.wanted()
    street.search(NANTES_AND_REZE, id=1)
    street.move_in("pont", look=CLOSED)
    assert street.tour.wanted()
    street.read()
    assert street.looked_at == ["pont"]
    assert not street.tour.wanted()
    street.clock.computer_sleeps(30 * DAY)
    assert street.tour.wanted()
    street.store.agencies.want(False)
    assert not street.tour.wanted()


def test_without_a_search_the_agencies_followed_until_then_are_left(street):
    street.move_in("quai").sell("A1")
    street.read()
    street.search(id=1, active=False)
    assert street.tour.wanted()
    street.near.clear()  # nothing is near to nowhere
    street.read(after=12 * HOUR)
    assert street.asked == []
    assert not street.tour.wanted()
    # The next start of Scout has nothing to do either.
    street.tour = AgencyTour(street.kit, street, [street], tuple)
    street.clock.computer_sleeps(30 * DAY)
    assert not street.tour.wanted()


def test_a_home_without_a_town_in_its_address_is_opened_all_the_same(street, monkeypatch):
    """A network sells all over the country: there, it would be left aside."""
    quai = street.move_in("quai")
    quai.sell("A1")
    quai.sell("far", place="lyon-69001")
    monkeypatch.setattr(quai, "names_the_town", False)
    monkeypatch.setattr(quai, "_in_the_list", lambda advert: quai.read_address(advert.url))
    quai.adverts["A1"].states |= {"city": "Nantes", "postcode": "44000"}
    quai.adverts["far"].states |= {"city": "Lyon", "postcode": "69001"}
    street.read()
    assert sorted(street.asked) == ["A1", "far"]
    assert street.outcomes("A1", "quai.example")
    assert not street.outcomes("far", "quai.example")  # nobody asked for Lyon


# --- Sites in trouble -------------------------------------------------------------


def test_a_silent_site_is_to_blame_once_another_one_answers(street):
    street.move_in("before", look=SILENT)
    street.move_in("quai", look=CLOSED)
    street.move_in("after", look=SILENT)
    street.read()
    assert street.standing("before") is Standing.SILENT
    # Nobody answered after this one: maybe the connection was lost.
    assert street.standing("after") is Standing.NEW
    assert street.state("after.example").status is SourceStatus.UNREACHABLE
    street.read(after=5 * HOUR)
    assert street.looked_at == []
    street.read(after=HOUR)
    assert street.looked_at == ["after"]


def test_without_a_connection_no_site_is_said_to_be_gone(street):
    names = [f"a{n}" for n in range(12)]
    street.move_in(*names, look=SILENT)
    assert street.read() == RunReport()
    assert {street.standing(name) for name in names} == {Standing.NEW}
    street.move_in("quai").sell("A1")
    street.looks |= dict.fromkeys(names, UNREADABLE)
    street.tour = AgencyTour(street.kit, street, [street], tuple)  # Scout is started again
    street.read(after=6 * HOUR)
    assert {street.standing(name) for name in names} == {Standing.UNREADABLE}


@pytest.mark.parametrize("nothing", [SILENT, UNREADABLE, NO_NOTICE], ids=lambda one: one.standing)
def test_one_bad_look_does_not_lose_a_site_that_scout_reads_well(street, nothing):
    street.move_in("quai", look=[READ, nothing]).sell("A1")
    street.move_in("pont", look=CLOSED)
    street.read()
    street.read(after=30 * DAY)
    assert street.looked_at == ["quai", "pont"]
    assert street.store.agencies.get("quai.example").look == replace(READ, notice=None)
    street.read()
    assert street.state("quai.example").surveyed_at == START + 30 * DAY


def test_conditions_that_nobody_finds_any_more_close_the_site_a_week_later(street):
    street.move_in("quai", look=[READ, NO_NOTICE, NO_NOTICE, READ]).sell("A1")
    street.read()
    street.read(after=30 * DAY)
    street.read(after=7 * DAY - HOUR)
    assert (street.looked_at, street.asked) == ([], ["A1"])
    street.read(after=DAY)
    assert (street.looked_at, street.asked) == (["quai"], [])
    assert street.standing("quai") is Standing.CONDITIONS
    street.read(after=7 * DAY)
    assert (street.standing("quai"), street.asked) == (Standing.READ, ["A1"])


@pytest.mark.parametrize("found", [READ, replace(UNREADABLE, notice="there")])
def test_conditions_found_again_leave_no_doubt(street, found):
    street.move_in("quai", look=[READ, NO_NOTICE, found, NO_NOTICE]).sell("A1")
    street.read()
    for days in (30, 7):
        street.read(after=days * DAY)
        assert street.looked_at == ["quai"]
    street.read(after=29 * DAY)
    assert street.looked_at == []
    street.read(after=DAY)
    assert street.looked_at == ["quai"]
    assert street.standing("quai") is Standing.READ


def test_a_site_that_is_asked_nothing_does_not_prove_that_the_connection_works(street):
    quai = street.move_in("quai")
    street.read()
    quai.failure = DailyLimitError("La liste attendra demain.")
    street.move_in("pont", look=SILENT)
    street.tour = AgencyTour(street.kit, street, [street], tuple)  # Scout is started again
    street.read(after=12 * HOUR)
    assert street.looked_at == ["pont"]
    assert street.standing("pont") is Standing.NEW
    assert street.state("pont.example").status is SourceStatus.UNREACHABLE


@pytest.mark.parametrize("answer", [CLOSED, REFUSED], ids=lambda one: one.standing)
def test_a_site_whose_conditions_have_changed_is_left_alone(street, answer):
    street.move_in("quai", look=[READ, answer]).sell("A1")
    street.read()
    street.read(after=30 * DAY)
    assert street.standing("quai") is answer.standing
    assert street.asked == []


def test_a_site_without_a_legal_notice_is_looked_at_again_within_a_week(street):
    """It may have been under repair. A clause is no accident: a month."""
    street.move_in("quai", look=[NO_NOTICE, READ]).sell("A1")
    street.move_in("pont", look=CLOSED)
    street.read()
    street.read(after=7 * DAY - HOUR)
    assert street.looked_at == []
    assert street.read(after=HOUR).found == 1
    assert street.looked_at == ["quai"]


def test_a_site_made_again_is_looked_at_again(street):
    quai = street.move_in("quai", look=[READ, UNREADABLE])
    quai.sell("A1").in_the_page = ValueError("another page altogether")
    quai.failure = ValueError("no list any more")
    street.read()
    assert street.state("quai.example").status is SourceStatus.CHANGED
    street.read(after=DAY)
    assert street.standing("quai") is Standing.UNREADABLE


def test_a_defect_of_a_reader_stops_nothing_else(street, caplog):
    street.move_in("odd", look=ZeroDivisionError("a defect"))
    street.move_in("quai").sell("A1")
    with caplog.at_level(logging.ERROR):
        assert street.read().found == 1
    assert "odd.example: this site can't be looked at" in caplog.text
    assert street.standing("odd") is Standing.UNREADABLE


@pytest.mark.parametrize(
    ("trouble", "status"),
    [
        (NO_ANSWER, SourceStatus.UNREACHABLE),
        (TimeoutError(), SourceStatus.UNREACHABLE),
        (DailyLimitError("Assez."), SourceStatus.NEW),
    ],
    ids=["no answer", "too slow", "too long"],
)
def test_a_look_that_could_not_be_finished_is_done_again(street, trouble, status):
    street.move_in("quai", look=[trouble, READ]).sell("A1")
    street.read()
    state = street.state("quai.example")
    assert (street.standing("quai"), state.status) == (Standing.NEW, status)
    assert state.problem
    assert not street.tour.wanted()
    assert street.read(after=6 * HOUR).found == 1


def test_a_visit_without_an_answer_is_made_again_within_the_hour(street):
    quai = street.move_in("quai")
    quai.failure = NO_ANSWER
    assert street.read() == RunReport()
    assert street.state("quai.example").status is SourceStatus.UNREACHABLE
    quai.failure = None
    quai.sell("A1")
    street.clock.computer_sleeps(59 * timedelta(minutes=1))
    assert not street.tour.wanted()
    assert street.read(after=timedelta(minutes=1)).found == 1


def test_a_site_that_refuses_is_left_alone(street):
    quai = street.move_in("quai")
    quai.failure = SiteRefusedError("Ce site refuse les programmes comme Scout.")
    street.read()
    assert street.standing("quai") is Standing.READ
    assert street.state("quai.example").status is SourceStatus.PAUSED
    street.clock.computer_sleeps(DAY - HOUR)
    assert not street.tour.wanted()


def test_the_database_is_no_trouble_of_a_site(street):
    street.move_in("quai", look=StoreError("La base est pleine."))
    with pytest.raises(StoreError, match="pleine"):
        street.read()


# --- Many of them -----------------------------------------------------------------


def test_ten_sites_at_once_at_most(street):
    street.move_in(*(f"a{n}" for n in range(25)), look=CLOSED)
    together = most = 0

    async def wait():
        nonlocal together, most
        together += 1
        most = max(most, together)
        await asyncio.sleep(0)
        together -= 1

    street.wait = wait
    street.read()
    assert most == agencies.AT_ONCE == 10
    assert len(street.looked_at) == 25


def test_a_pass_ends_after_a_while_and_the_next_one_goes_on(street):
    names = [f"a{n}" for n in range(12)]
    street.move_in(*names, look=CLOSED)

    async def wait():
        street.clock.computer_sleeps(agencies.AT_A_STRETCH)
        await asyncio.sleep(0)

    street.wait = wait
    street.read()
    assert len(street.looked_at) == 1
    assert street.tour.wanted()
    street.read()
    assert street.looked_at == ["a1"]  # the next nearest


def test_a_pass_that_is_cut_loses_nothing(street):
    street.move_in("quai", "pont")
    for site in street.sites:
        site.sell("A1", "A2")

    async def cut():
        second_page = asyncio.Event()
        street.on_page = lambda name: len(street.asked) > 1 and second_page.set()
        running = asyncio.create_task(street.tour.run())
        await second_page.wait()
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    asyncio.run(cut())
    seen = list(street.sent)
    assert 0 < len(seen) < 4
    assert street.tour.wanted()
    street.read()
    assert street.looked_at == []
    assert len(seen) + len(street.asked) == 4  # no page twice


def test_a_look_that_never_ends_is_cut_and_holds_nobody_up(street, monkeypatch):
    async def look_at(info, fetch, readers):
        if info.key == "quai.example":
            await asyncio.Event().wait()
        return READ

    monkeypatch.setattr(agencies, "look_at", look_at)
    monkeypatch.setattr(agencies, "_LOOK_AT_MOST", 0.05)
    street.move_in("quai")
    street.move_in("pont").sell("B1")
    assert asyncio.run(asyncio.wait_for(street.tour.run(), 20)).found == 1
    state = street.state("quai.example")
    assert (street.standing("quai"), state.status) == (Standing.NEW, SourceStatus.UNREACHABLE)


# --- Turned off by the user meanwhile ---------------------------------------------


def test_agencies_turned_off_during_a_tour_are_asked_nothing_more(street):
    street.move_in(*(f"a{n}" for n in range(12)))
    for site in street.sites:
        site.sell("A1", "A2", "A3")
    street.on_page = lambda name: len(street.asked) == 3 and street.store.agencies.want(False)
    opened = street.read().opened
    assert 3 <= opened == len(street.asked) <= 12  # those on their way were not called back
    assert not street.tour.wanted()

    street.on_page = lambda name: None
    street.store.agencies.want(True)
    assert street.tour.wanted()
    assert street.read().opened == 36 - opened  # no page twice
    assert street.standing("a11") is Standing.READ


def test_a_first_look_stops_when_its_agency_is_turned_off(street, monkeypatch):
    requests = []

    async def look_at(info, fetch, readers):
        for number in range(5):
            await fetch.file(f"{info.home}/{number}")
        return READ

    async def wait():
        requests.append(1)
        if len(requests) == 3:
            street.store.sources.enable("quai.example", False)
        await asyncio.sleep(0)

    monkeypatch.setattr(agencies, "look_at", look_at)
    street.wait = wait
    street.move_in("quai")
    assert street.read() == RunReport()
    assert len(requests) == 3
    state = street.state("quai.example")
    assert (street.standing("quai"), state.status, state.problem) == (
        Standing.NEW,
        SourceStatus.NEW,
        None,
    )
    street.store.sources.enable("quai.example", True)
    assert street.tour.wanted()


# --- What is no longer looked at --------------------------------------------------


def test_the_homes_of_an_agency_too_far_go_out_of_sight(street):
    street.move_in("quai").sell("A1")
    street.move_in("pont").sell("B1")
    street.read()
    street.near.remove("quai")
    street.search(NANTES_AND_REZE, id=1)
    street.read(after=29 * DAY)
    assert street.asked == ["B1"]  # followed, as any home that may please
    assert street.online("quai.example") == {"A1"}
    worked_daily(street.store, street.clock.now())
    street.read(after=2 * DAY)
    assert street.online("quai.example") == set()
    assert street.online("pont.example") == {"B1"}


def test_a_home_that_is_gone_is_seen_as_on_any_site(street):
    quai = street.move_in("quai")
    quai.sell("A1", "A2", "A3")
    street.read()
    quai.adverts["A2"].at_the_door = PageGoneError("Plus en ligne.")
    del quai.adverts["A3"]
    street.read(after=DAY + HOUR)
    street.read(after=DAY + HOUR)
    assert street.online("quai.example") == {"A1"}


def test_a_small_agency_may_sell_most_of_what_it_has(street):
    quai = street.move_in("quai")
    quai.sell("A1", "A2", "A3", "A4", "A5")
    street.read()
    quai.adverts = {"A5": quai.adverts["A5"]}
    street.read(after=12 * HOUR)
    street.read(after=12 * HOUR)
    assert street.state("quai.example").status is SourceStatus.WORKING
    assert street.online("quai.example") == {"A5"}


def test_a_reader_that_scout_no_longer_has(street):
    street.move_in("quai", look=[replace(READ, reader="invented"), UNREADABLE]).sell("A1")
    street.read()
    street.tour = AgencyTour(street.kit, street, [], tuple)
    street.read(after=12 * HOUR)
    assert street.looked_at == ["quai"]
