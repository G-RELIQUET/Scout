"""One whole pass, and what becomes of the sites in trouble."""

import asyncio
import logging
from dataclasses import replace

import pytest

from scout.core.criteria import Communes, Criterion, Level
from scout.core.errors import (
    DailyLimitError,
    PageClosedError,
    PageGoneError,
    SiteBrokenError,
    SiteChangedError,
    SiteRefusedError,
    SiteUnreachableError,
    StoreError,
)
from scout.core.french import about
from scout.core.state import RunReport, SourceStatus
from scout.core.verdict import Outcome
from scout.search.steps import collect
from scout.store import Store
from scout.store.database import Database
from tests.fakes import NANTES, START
from tests.search.steps.world import AT_MOST_TWO_DAYS_OLD, DAY, HOUR, Site, World

SILENT = SiteUnreachableError("Ce site ne répond pas.")
NOT_IN_NANTES = Criterion("excluded_cities", Level.REQUIRED, Communes((NANTES,)))


@pytest.fixture
def two_sites(tmp_path) -> World:
    world = World.open(tmp_path / "scout.db", Site("un"), Site("deux"))
    for site in world.sites:
        site.sell("A1")
    return world


# --- The whole pass -------------------------------------------------------------


def test_the_report_counts_what_was_found_and_opened(world, site):
    site.sell("A1", "A2")
    site.sell("far", place="lyon-69001")
    # What was already on sale when Scout began is no news.
    assert world.collect() == RunReport(found=2, opened=2)
    site.sell("A3")
    assert world.collect(after=HOUR) == RunReport(found=3, new=1, opened=1)


def test_a_pass_done_again_at_once_opens_nothing(world, site):
    site.sell("A1", "A2")
    world.collect()
    assert world.collect() == RunReport(found=2)
    assert world.asked == []


def test_every_site_is_read_at_once(two_sites):
    together = asyncio.Barrier(2)
    two_sites.wait = lambda: asyncio.wait_for(together.wait(), timeout=5)
    assert two_sites.collect() == RunReport(found=2, opened=2)


def test_without_an_active_search_nothing_is_done(world, site):
    site.sell("A1")
    world.search(id=1, active=False)
    assert world.collect() == RunReport(
        errors=("Aucune recherche n'est active. Réglez la vôtre dans « Ma recherche ».",)
    )
    assert world.state().tried_at is None


def test_a_search_that_covers_no_town_is_told_and_stops_nobody(world, site):
    site.sell("A1")
    lost = world.search(NOT_IN_NANTES, name="Perdue")
    report = world.collect()
    assert (report.found, len(report.errors)) == (1, 1)
    assert report.errors[0].startswith("La recherche « Perdue » ne couvre aucune commune.")
    world.search(id=1, active=False)
    report = world.collect(after=HOUR)
    assert (report.found, len(report.errors)) == (0, 1)
    assert world.state().tried_at == START, "no site was asked for nothing"
    assert world.outcomes("A1").keys() == {1}, f"search {lost} is not concerned"


def test_every_verdict_is_up_to_date_at_the_end(world, site):
    world.search(AT_MOST_TWO_DAYS_OLD, id=1)
    world.limit = 1
    site.sell("A1", "A2")
    world.collect()
    # Its page has to wait, and the user sees it all the same.
    assert (world.outcomes("A1"), world.outcomes("A2")) == (
        {1: Outcome.TO_CHECK},
        {1: Outcome.KEPT},
    )
    world.collect(after=3 * DAY)
    assert (world.outcomes("A1"), world.outcomes("A2")) == ({1: Outcome.DISCARDED},) * 2


def test_the_loop_beats_while_the_steps_read_and_write(world, site):
    """Pages to read, verdicts, the database: nothing that takes time is done in the loop."""

    class OutOfTheLoop(Database):
        def read(self):
            out_of_the_loop()
            return super().read()

        def write(self):
            out_of_the_loop()
            return super().write()

    def out_of_the_loop():
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()

    def judge(*given):
        out_of_the_loop()
        return world.judge(*given)

    def read_page(page):
        out_of_the_loop()
        return Site.read_page(site, page)

    site.read_page = read_page
    site.sell("A1", "A2", "A3", "A4", "A5")
    site.adverts["A2"].in_the_page = SiteChangedError("Cette page est illisible.")
    site.adverts["A3"].at_the_door = SiteChangedError("Cette page ne mène nulle part.")
    site.adverts["A4"].at_the_door = PageClosedError("Page fermée aux programmes.")
    site.adverts["A5"].at_the_door = PageGoneError("Cette page n'existe plus.")
    kit = replace(world.kit, store=Store(OutOfTheLoop(world.path)), judge=judge)
    assert asyncio.run(collect(kit, world.sites, world)).errors == ()
    assert world.state().status is SourceStatus.WORKING


# --- Sites left alone -----------------------------------------------------------


def test_a_disabled_site_is_left_alone(two_sites):
    two_sites.store.sources.enable("un", False)
    assert two_sites.collect() == RunReport(found=1, opened=1)
    assert two_sites.state("un").tried_at is None


def test_with_every_site_switched_off_the_connection_is_not_to_blame(two_sites):
    for site in two_sites.sites:
        two_sites.store.sources.enable(site.info.key, False)
    assert two_sites.collect() == RunReport()


def test_a_paused_site_is_left_alone_until_the_end_of_its_pause(two_sites):
    two_sites.store.sources.refused("un", START, START + DAY, "Ce site a dit non.")
    assert two_sites.collect(after=DAY - HOUR) == RunReport(found=1, opened=1)
    assert two_sites.state("un").tried_at == START
    assert two_sites.collect(after=HOUR) == RunReport(found=2, opened=1)
    state = two_sites.state("un")
    assert (state.status, state.refusals, state.paused_until) == (SourceStatus.WORKING, 0, None)


# --- Sites in trouble -----------------------------------------------------------


@pytest.mark.parametrize(
    ("failure", "status", "sentence"),
    [
        (SILENT, SourceStatus.UNREACHABLE, "Ce site ne répond pas."),
        (SiteChangedError("Sa liste a changé."), SourceStatus.CHANGED, "Sa liste a changé."),
        (SiteRefusedError("Ce site a dit non."), SourceStatus.PAUSED, "Ce site a dit non."),
        (
            PageClosedError("Page fermée."),
            SourceStatus.PAUSED,
            "Ce site demande aux programmes comme Scout de ne pas lire sa liste d'annonces."
            " Scout s'en abstient, et reviendra voir demain.",
        ),
        (
            KeyError("secret"),
            SourceStatus.CHANGED,
            "Un défaut de Scout l'empêche de lire ce site."
            " Mettez Scout à jour ; si le problème dure, signalez-le.",
        ),
    ],
)
def test_a_site_in_trouble_says_so_and_stops_nobody(two_sites, failure, status, sentence):
    two_sites.collect()
    first, second = two_sites.sites
    first.failure = failure
    second.sell("A2")
    report = two_sites.collect(after=HOUR)
    assert report == RunReport(found=2, new=1, opened=1, errors=(about("Agence un", sentence),))
    state = two_sites.state("un")
    assert (state.status, state.problem) == (status, sentence)
    assert (state.tried_at, state.surveyed_at) == (START + HOUR, START)
    assert two_sites.state("deux").status is SourceStatus.WORKING
    # What it gave before is still online: a failure is not an empty list.
    assert two_sites.online("un") == {"A1"}


def test_the_limit_of_the_day_met_before_the_end_of_a_list_is_no_trouble(two_sites):
    two_sites.collect()
    two_sites.sites[0].failure = DailyLimitError("Assez de pages pour aujourd'hui.")
    assert two_sites.collect(after=HOUR) == RunReport(found=1)
    state = two_sites.state("un")
    assert (state.status, state.problem) == (SourceStatus.WORKING, None)
    assert state.surveyed_at == START, "and its list is still to be read"
    assert two_sites.online("un") == {"A1"}


def test_a_list_that_waits_for_tomorrow_keeps_no_page_waiting(world, site):
    site.sell("A1", "A2")
    world.limit = 1
    world.collect()
    (first,) = world.sent
    world.limit = 300
    site.failure = DailyLimitError("La liste attendra demain.")
    assert world.collect(after=HOUR) == RunReport(opened=1)
    assert sorted(world.sent) == ["A1", "A2"]
    assert world.sent[0] == first
    state = world.state()
    assert (state.problem, state.surveyed_at, state.tried_at) == (None, START, START)


def test_a_limit_that_is_reached_everywhere_is_not_a_broken_connection(two_sites):
    for site in two_sites.sites:
        site.failure = DailyLimitError("Assez de pages pour aujourd'hui.")
    assert two_sites.collect() == RunReport()
    two_sites.sites[0].failure = SILENT
    with pytest.raises(SiteUnreachableError, match="connexion"):
        two_sites.collect(after=HOUR)


@pytest.mark.parametrize("closed", [False, True])
def test_a_refusal_is_recorded_once_and_lasts_a_day(world, site, closed):
    site.failure = PageClosedError("Page fermée.") if closed else SiteRefusedError("Non.")
    world.collect()
    state = world.state()
    assert (state.refusals, state.paused_until) == (1, START + DAY)


@pytest.mark.parametrize("failure", [KeyError("secret"), SILENT])
def test_the_log_holds_the_detail_of_a_failure(two_sites, caplog, failure):
    two_sites.sites[0].failure = failure
    two_sites.collect()
    (record,) = [one for one in caplog.records if one.levelno >= logging.WARNING]
    assert record.exc_info[0] is type(failure)
    assert record.message.startswith("un: ")


def test_a_survey_counts_even_when_the_turn_is_not_finished(world, site):
    site.sell("A1", "A2")
    seen = []
    world.on_page = lambda name: seen.append((world.state().status, world.state().surveyed_at))
    site.adverts["A1"].at_the_door = SILENT
    world.collect()
    assert seen == [(SourceStatus.NEW, START)] * 2
    assert (world.state().status, world.state().listed) == (SourceStatus.UNREACHABLE, 2)


def test_when_no_site_answers_the_connection_is_to_blame(two_sites):
    two_sites.search(AT_MOST_TWO_DAYS_OLD, id=1)
    two_sites.collect()
    for site in two_sites.sites:
        site.failure = SILENT
    with pytest.raises(SiteUnreachableError, match="Vérifiez votre connexion Internet"):
        two_sites.collect(after=3 * DAY)
    states = [two_sites.state("un"), two_sites.state("deux")]
    assert [state.status for state in states] == [SourceStatus.UNREACHABLE] * 2
    assert two_sites.outcomes("A1", "un") == {1: Outcome.DISCARDED}  # judged again all the same


@pytest.mark.parametrize(
    "failure", [SiteRefusedError("Non."), KeyError("secret"), SiteBrokenError("En panne.")]
)
def test_one_answer_is_enough_to_trust_the_connection(two_sites, failure):
    two_sites.sites[0].failure = SILENT
    two_sites.sites[1].failure = failure
    assert len(two_sites.collect().errors) == 2


def test_a_site_that_gave_its_list_did_answer(world, site):
    site.sell("A1").at_the_door = SILENT
    assert world.collect().errors == ("Agence exemple : ce site ne répond pas.",)


def test_a_full_disk_is_not_the_fault_of_a_site(two_sites, monkeypatch):
    surveyed = two_sites.store.sources.surveyed

    def full(key, *given, **options):
        if key == "un":
            raise StoreError("Le disque est plein.")
        surveyed(key, *given, **options)

    monkeypatch.setattr(two_sites.store.sources, "surveyed", full)
    with pytest.raises(StoreError, match="Le disque est plein"):
        two_sites.collect()
    assert two_sites.state("un").status is SourceStatus.NEW
    assert two_sites.state("deux").status is SourceStatus.WORKING  # the pass waited for it
