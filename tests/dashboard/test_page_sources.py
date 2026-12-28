"""The page « Sources » in a real browser: the networks, the local agencies, the big sites."""

import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise, product
from typing import Any

import pytest

from scout.core.agency import Agency, Look, Standing
from scout.core.errors import VaultError
from scout.core.listing import Kind
from scout.core.mailbox import NOBODY, Card, Mailbox, MailboxStatus
from scout.core.public import Service
from scout.core.scope import Scope
from scout.core.state import (
    ControlKind,
    LoopSnapshot,
    LoopStatus,
    PauseReason,
    RequestPurpose,
    RunOutcome,
    RunReport,
    SourceInfo,
    SourceStatus,
    TaskName,
    Texts,
)
from scout.dashboard.api.tools import Tools
from scout.search.loop import NOT_DONE
from scout.store import Store
from tests.browser import Browser, plain
from tests.dashboard.pages import at_work, served, until
from tests.fakes import START, FakeVault, a_listing, a_search

CLAUSE = "Toute extraction, même partielle, est interdite."
NOTICE = "https://pont.example/mentions-legales"
READ = Look(standing=Standing.READ, reader="netty")
CLOSED = Look(standing=Standing.CONDITIONS, notice=NOTICE, clause=CLAUSE)
NO_NOTICE = Look(standing=Standing.CONDITIONS)
REFUSED, UNREADABLE, SILENT = (
    Look(standing=one) for one in (Standing.REFUSED, Standing.UNREADABLE, Standing.SILENT)
)
ONE_OF_EACH = {
    "place": None,
    "port": SILENT,
    "parc": UNREADABLE,
    "phare": REFUSED,
    "puits": NO_NOTICE,
    "pont": CLOSED,
    "quai": READ,
}
"""The nearest first. None: nobody has looked at its site yet."""

NAMES = [
    "Lues par Scout",
    "À découvrir",
    "Leurs conditions l'interdisent",
    "Refusent les robots",
    "Aucun bien trouvé",
    "Ne répondent pas",
]
"""The groups of agencies, in order."""

GO = "Ces sites-là, vous pouvez aller les voir vous-même."
ALL_OFF = "Tous les sites sont éteints : Scout n'a nulle part où chercher. Rallumez-en au moins un."
TOP = "h1 + p"  # the sentence at the top of the page
FOUND = ".groups + .stack"  # what the field finds


def networks(store: Store, *keys: str) -> None:
    store.sources.register(
        SourceInfo(
            key=key,
            label=key.title(),
            home=f"https://{key}.example/",
            kinds=frozenset({Kind.HOUSE}),
        )
        for key in keys
    )


def an_agency(key: str, name: str | None = None, town: str | None = "Nantes") -> Agency:
    site = f"{key}.example"
    name = name or f"Agence {key}"
    return Agency(site=site, name=name, home=f"https://{site}/", offices=(), town=town)


def agencies(store: Store, looks: Mapping[str, Look | None]) -> None:
    store.agencies.follow([an_agency(key) for key in looks], Scope())
    for key, look in looks.items():
        if look:
            store.agencies.looked(f"{key}.example", look, START)


def survey(store: Store, *keys: str, listed: int = 1_200, unplaced: int = 0) -> None:
    """Their whole lists were read, without a problem."""
    for key in keys:
        store.sources.surveyed(key, START, listed=listed, unplaced=unplaced, coverage=Scope())
        store.sources.worked(key, START)


def fail(store: Store, key: str) -> None:
    store.sources.failed(key, START, SourceStatus.UNREACHABLE, "Ce site ne répond pas.")


def a_pass(store: Store) -> None:
    """One has just ended."""
    store.runs.finish(store.runs.start("sites", START), RunOutcome.DONE, RunReport(), START)


REMEMBERED = """
    window.asked = [];
    {
        const asks = window.fetch;
        window.fetch = (address, ...rest) => {
            asked.push(address);
            return asks(address, ...rest);
        };
    }
"""
"""What the page asks the server for, in ``asked``."""

PATIENT = """{
    const waits = window.setTimeout;
    window.setTimeout = (action, delay, ...rest) =>
        waits(action, delay === 10_000 && rest.length ? 60_000 : delay, ...rest);
}"""
"""The page gives ten seconds to each list. A slow and busy computer may spend them signing in."""


@contextmanager
def opened(page: Browser, store: Store, before: str = "") -> Iterator[None]:
    """« Sources » on this database, once the page knows how Scout is doing.

    ``before``: what the page runs before anything else.
    """
    source = REMEMBERED + PATIENT + before
    script = page.ask("Page.addScriptToEvaluateOnNewDocument", source=source)["identifier"]
    try:
        with served(store) as address:
            page.go(address.replace("#", "sources#"))
            page.wait("document.querySelector('.state').dataset.state")
            page.run("document.fonts.ready.then(() => null)")  # before any place is measured
            yield
    finally:
        page.ask("Page.removeScriptToEvaluateOnNewDocument", identifier=script)


NOW = "document.dispatchEvent(new Event('visibilitychange'))"  # the state is asked for at once


def asked_at_the_next_turn(page: Browser) -> list[str]:
    """What the page wants to know, once it has heard how Scout is doing."""
    page.run("window.asked = []")
    twice = f"{NOW}; asked.filter((one) => one === '/api/status').length > 1"
    until(lambda: page.run(twice), "it never asks how Scout is doing")
    return page.run("asked")


def said(page: Browser, selector: str) -> list[str]:
    """The words of each of these elements, those for screen readers included. How a date is said
    depends on today: « [date] » stands for it."""
    texts = page.run(
        f"""[...document.querySelectorAll({json.dumps(selector)})].map((one) => {{
            const copy = one.cloneNode(true);
            for (const date of copy.querySelectorAll("time")) date.textContent = "[date]";
            for (const block of copy.querySelectorAll("p, li, button")) block.append(" ");
            return copy.textContent;
        }})"""
    )
    return [plain(text) for text in texts]


def wait_until_said(page: Browser, selector: str, *texts: str) -> None:
    until(lambda: said(page, selector) == [*texts], f"{selector}: never {texts}")


def turn_until_said(page: Browser, selector: str, *texts: str) -> None:
    """The same, while the page asks again and again how Scout is doing."""
    until(
        lambda: page.run(NOW) and said(page, selector) == [*texts],
        f"{selector}: never {texts}",
    )


def is_shown(page: Browser, selector: str) -> bool:
    """One of these elements at least."""
    return page.run(
        f"""[...document.querySelectorAll({json.dumps(selector)})]
            .some((one) => one.checkVisibility())"""
    )


def unfold(page: Browser, standing: str) -> None:
    """Opens a group of agencies with the mouse. Its lines come a moment later."""
    page.click(f"[data-standing={standing}] > summary")
    page.wait(f"document.querySelector('[data-standing={standing}] .sites > li')")


def in_group(standing: str, what: str) -> str:
    return f"[data-standing={standing}] .sites > li {what}".strip()


def the_switch(key: str, place: str = "read") -> str:
    return f"[id='{place}-{key}']"


def look_for(page: Browser, words: str) -> None:
    """Typed at once in the field, in place of what it held."""
    page.run("document.getElementById('find').select()")
    page.click("#find", times=3)
    page.write(words, at_once=True)


FOCUS = "document.activeElement"


# --- The networks -----------------------------------------------------------------


def test_the_networks_in_trouble_come_first_and_the_others_fit_on_a_line(page, store):
    networks(store, "atlas", "boréal", "comète", "dune")
    survey(store, "atlas", "comète")
    home = a_listing(options={"source": "atlas"})
    store.listings.save(home, START, whole_page=True)
    fail(store, "boréal")
    store.sources.enable("comète", False)
    store.sources.refused("dune", START, START + timedelta(days=1), "Ce site a refusé Scout.")
    with opened(page, store):
        assert page.text(TOP) == "Scout consulte 3 sites, dont 2 posent problème en ce moment."
        assert said(page, ".sites .name") == ["Boréal", "Dune", "Atlas", "Comète"]
        assert said(page, ".sites .state") == [
            "Ce site ne répond pas. Scout n'a encore jamais pu le consulter.",
            "Ce site a refusé Scout. Scout réessaiera à son prochain passage. Certains sites ne"
            " veulent pas de robot : Scout respecte leur choix et continue avec les autres. Scout"
            " n'a encore jamais pu le consulter.",
            "1 annonce dans votre zone. 1 200 sur tout le site. Consulté [date].",
            "Éteint : Scout n'y cherche plus rien.",
        ]
        signs = "[...document.querySelectorAll('.sites .sign')].map((one) => one.dataset.finding)"
        assert page.run(signs) == ["trouble", "pause", "met", "off"]
        heights = "[...document.querySelectorAll('.sites > li')].map((one) => one.offsetHeight)"
        assert max(page.run(heights)[2:]) < 60, "more than a line"
        assert page.said == []


def test_a_site_that_said_when_to_come_back_is_awaited(page, store):
    networks(store, "atlas", "boréal")
    later = datetime.now(UTC) + timedelta(days=400)
    store.sources.refused("atlas", START, later, "Ce site a refusé Scout.")
    store.sources.closed("boréal", START, later, "Ce site est en travaux.")
    survey_before = "Dernière visite réussie [date] : aucune annonce dans votre zone. 40 sur tout"
    store.sources.surveyed("boréal", START, listed=40, unplaced=0, coverage=Scope())
    with opened(page, store):
        assert said(page, ".sites .line") == [
            "Ce site a refusé Scout. Prochain essai [date].",
            "Ce site est en travaux. Prochain essai [date].",
        ]
        assert said(page, ".sites .state > .small")[-1] == f"{survey_before} le site."
        page.click("#site-atlas")
        until(lambda: not store.sources.get("atlas").enabled, "never turned off")
        page.wait("!document.querySelector('#site-atlas').ariaBusy")
        page.click("#site-atlas")
        until(lambda: store.sources.get("atlas").enabled, "never turned on")
        page.wait_for("Scout consultera Atlas dès qu'il le pourra.", ".say")


def test_the_details_are_made_when_asked_for_and_tell_the_rest(page, store):
    networks(store, "atlas")
    survey(store, "atlas", unplaced=1)
    store.sources.lets("atlas", Texts.NOT_BY_AI)
    store.town_pages.want("atlas", ["Nantes", "Rezé"])
    store.town_pages.read("atlas", "Nantes", START, address="/nantes", found=3)
    for number in range(20):
        url = f"https://atlas.example/{number}"
        store.requests.start("atlas", RequestPurpose.PAGE, url, START)
    with opened(page, store):
        assert said(page, ".sites .state") == [
            "Aucune annonce dans votre zone, lue à 50 % pour l'instant. 1 200 sur tout le site,"
            " dont 1 laissée de côté. Consulté [date].",
        ]
        assert said(page, ".sites details > .stack") == [""]
        page.tab_to("Détails : Atlas")
        page.press("Enter")
        page.wait("document.querySelector('.sites table')")
        assert said(page, ".sites details p") == [
            "Ce site se lit commune par commune : Scout a lu 50 % de votre zone pour l'instant. Il"
            " continue à chaque passage, sans dépasser sa limite de pages par jour.",
            "1 annonce de ce site est laissée de côté : Scout n'a pas reconnu sa commune.",
            "Ce site demande que ses textes ne soient pas lus par une IA. Scout ne les donne donc"
            " pas à Claude, et ces annonces n'ont pas de résumé.",
            "Pages ouvertes ces dernières 24 heures : 20. Scout s'arrête à 300, pour ne pas gêner"
            " le site.",
            "Types de biens publiés : maison.",
        ]
        requests = "document.querySelectorAll('.sites tr[tabindex]')"
        assert page.run(f"{requests}.length") == 15
        page.tab_to("Voir plus de demandes")
        page.press("Enter")
        page.wait(f"{requests}.length === 20")
        assert page.run(f"{requests}[15] === {FOCUS}"), "the first that has just come"
        folded = """new Promise((go) => {
            const details = document.querySelector(".sites details");
            const journal = () => asked.filter((one) => one.includes("/requests"));
            details.addEventListener("toggle", () => go(journal()), { once: true });
            window.asked = [];
            details.open = false;
        })"""
        assert page.run(folded) == [], "it is only read when the user opens it"


def test_the_journal_says_what_the_site_answered(page, store):
    networks(store, "atlas")
    answers = {
        200: "répondu",
        302: "renvoyé ailleurs",
        304: "rien de changé",
        400: "pas compris 400",
        403: "refusé 403",
        404: "page disparue 404",
        503: "site en panne 503",
        None: "sans réponse",
    }
    for status in answers:
        one = store.requests.start("atlas", RequestPurpose.PAGE, "https://atlas.example/1", START)
        store.requests.end(one, status, START + timedelta(seconds=2))
    store.requests.start("atlas", RequestPurpose.LIST, "https://atlas.example/", datetime.now(UTC))
    with opened(page, store):
        page.click("#site-atlas ~ details > summary")
        page.wait("document.querySelector('.sites table')")
        assert said(page, ".sites tr[tabindex] td:last-child") == [
            "en cours",
            *(f"{words} · 2 s" for words in reversed(answers.values())),
        ]
        assert page.run("document.querySelectorAll('.sites tbody').length") == 2, "one for each day"


TOPS = """[...document.querySelectorAll(".sites > li, .groups summary")]
    .map((one) => one.getBoundingClientRect().top)"""


def test_a_trouble_that_comes_later_moves_no_line(page, store):
    """It fits on the line. What else there is to say is in the details."""
    networks(store, "atlas", "boréal", "comète")
    survey(store, "atlas", "boréal", "comète")
    with opened(page, store):
        places = page.run(TOPS)
        fail(store, "boréal")
        a_pass(store)
        page.run(NOW)
        page.wait_for("Ce site ne répond pas.", ".sites")
        assert page.text(TOP) == "Scout consulte 3 sites, dont 1 pose problème en ce moment."
        assert said(page, ".sites .name") == ["Atlas", "Boréal", "Comète"]
        assert said(page, ".sites .state")[1] == "Ce site ne répond pas."
        assert page.run(TOPS) == places
        page.click("#site-boréal ~ details > summary")
        page.wait("document.querySelector('.sites details p')")
        assert said(page, ".sites details p")[0] == (
            "Dernière visite réussie [date] : aucune annonce dans votre zone. 1 200 sur tout le"
            " site."
        )


def test_a_trouble_that_ends_moves_no_line(page, store):
    """The line keeps the height that its explanation took, for as long as the window is as wide."""
    networks(store, "atlas", "boréal")
    fail(store, "atlas")
    with opened(page, store):
        places = page.run(TOPS)
        survey(store, "atlas")
        a_pass(store)
        page.run(NOW)
        wait_until_said(
            page,
            ".sites .state",
            "Aucune annonce dans votre zone. 1 200 sur tout le site. Consulté [date].",
            "Pas encore consulté.",
        )
        assert page.run(TOPS) == places
        page.size(1200)
        page.wait(f"(([first, second]) => second - first)({TOPS}) < {places[1] - places[0]}")


def test_the_first_launch_fills_the_page_by_itself(page, store):
    with opened(page, store):
        page.wait_for("Aucun site pour l'instant")
        assert not is_shown(page, ".sites, #agencies")
        networks(store, "atlas")
        a_pass(store)
        page.run(NOW)
        page.wait_for("Scout consulte 1 site, sans problème en ce moment.")
        assert said(page, "h2")[:2] == ["Réseaux", "Agences locales"]


# --- The sentence at the top ------------------------------------------------------


@pytest.mark.parametrize(
    ("looks", "off", "troubled", "sentence"),
    [
        ({}, (), (), "Scout consulte 2 sites, sans problème en ce moment."),
        (
            ONE_OF_EACH,
            (),
            (),
            "Scout consulte 2 réseaux et 1 agence locale, sans problème en ce moment.",
        ),
        (
            {"quai": READ, "pont": CLOSED, "parc": READ},
            ("atlas",),
            ("boréal", "quai.example"),
            "Scout consulte 1 réseau et 2 agences locales, dont 2 posent problème en ce moment.",
        ),
        (
            {"quai": READ, "place": None},
            ("atlas", "boréal"),
            (),
            "Scout consulte 1 agence locale, sans problème en ce moment.",
        ),
        (
            {"pont": CLOSED, "place": None},
            ("atlas", "boréal"),
            (),
            "Tous les réseaux sont éteints. Scout n'a pas encore découvert les agences locales.",
        ),
        ({"pont": CLOSED, "phare": REFUSED}, ("atlas", "boréal"), (), ALL_OFF),
        ({"quai": READ}, ("atlas", "boréal", "quai.example"), (), ALL_OFF),
        ({"quai": READ, "place": None}, ("atlas", "boréal", "all agencies"), (), ALL_OFF),
        ({}, ("atlas", "boréal"), (), ALL_OFF),
    ],
    ids=[
        "no agency",
        "closed ones are no problem",
        "both in trouble",
        "agencies alone",
        "none known yet",
        "none that may be read",
        "each turned off",
        "all turned off",
        "no agency and all off",
    ],
)
def test_the_top_counts_what_scout_reads(page, store, looks, off, troubled, sentence):
    networks(store, "atlas", "boréal")
    agencies(store, looks)
    survey(store, "atlas", "boréal")
    for key in troubled:
        fail(store, key)
    for key in off:
        store.sources.enable(key, False)
    if "all agencies" in off:
        store.agencies.want(False)
    with opened(page, store):
        assert page.text(TOP) == sentence


@pytest.mark.parametrize(
    ("first", "last", "left"),
    [
        ("#site-atlas", "#agencies", "1 agence locale"),
        ("#agencies", "#site-atlas", "1 site"),
    ],
    ids=["the agencies", "a network"],
)
def test_the_last_site_turned_off_is_told(page, store, first, last, left):
    networks(store, "atlas")
    agencies(store, {"quai": READ})
    with opened(page, store):
        page.click(first)
        page.wait_for(f"Scout consulte {left}, sans problème en ce moment.", TOP)
        assert ALL_OFF not in page.text(".say"), "there is one left"
        page.click(last)
        page.wait_for(ALL_OFF, ".say")
        assert page.text(TOP) == ALL_OFF


# --- The groups of agencies -------------------------------------------------------


def test_agencies_are_together_when_scout_treats_them_alike(page, store):
    networks(store, "atlas")
    agencies(store, {**ONE_OF_EACH, "salorges": READ})
    survey(store, "quai.example")
    with opened(page, store):
        assert said(page, ".groups h3") == NAMES
        assert said(page, ".groups .count") == ["2", "1", "2", "1", "1", "1"]
        assert said(page, ".groups .told") == [
            "1 pas encore consultée.",
            "Scout les découvre petit à petit, les plus proches d'abord.",
            "Scout ne lit pas un site contre ses conditions, ni sans les connaître.",
            "Scout respecte leur choix.",
            "Scout n'y trouve aucun bien à vendre qu'il sache lire.",
            "Leur site ne répond pas, ou leur adresse mène ailleurs. Scout y revient chaque"
            " semaine.",
        ]
        assert not is_shown(page, "#find"), "there are few of them"
        assert page.said == []


def test_the_lines_of_a_group_only_exist_while_it_is_open(page, store):
    networks(store, "atlas")
    agencies(store, {f"n{number}": REFUSED for number in range(300)})
    lines = "document.querySelectorAll('.groups li').length"
    with opened(page, store):
        assert page.run(lines) == 0
        unfold(page, "refused")
        assert page.run(lines) == 300
        page.click("[data-standing=refused] > summary")
        page.wait(f"{lines} === 0")


def test_an_agency_that_is_read_has_the_line_of_a_network(page, store):
    """And its town. In trouble first, then the nearest, then those that the user turned off."""
    networks(store, "atlas")
    near = [an_agency("éteinte"), an_agency("près"), an_agency("loin", town=None), an_agency("mal")]
    store.agencies.follow(near, Scope())
    for one in near:
        store.agencies.looked(one.site, READ, START)
    survey(store, "près.example", listed=41)
    fail(store, "mal.example")
    store.sources.enable("éteinte.example", False)
    with opened(page, store):
        unfold(page, "read")
        assert said(page, "[data-standing=read] .told") == [
            "1 pose problème en ce moment. 1 pas encore consultée. 1 éteinte par vous."
        ]
        assert said(page, in_group("read", ".name")) == [
            "Agence mal Nantes",
            "Agence près Nantes",
            "Agence loin",
            "Agence éteinte Nantes",
        ]
        assert said(page, in_group("read", ".state")) == [
            "Ce site ne répond pas. Scout n'a encore jamais pu le consulter.",
            "Aucune annonce dans votre zone. 41 sur tout le site. Consultée [date].",
            "Pas encore consultée.",
            "Éteinte : Scout n'y cherche plus rien.",
        ]
        page.click(f"{the_switch('près.example')} ~ details > summary")
        wait_until_said(
            page,
            ".groups details details p",
            "Pages ouvertes ces dernières 24 heures : 0. Scout s'arrête à 300, pour ne pas gêner"
            " le site.",
            "Son site : près.example dans un nouvel onglet.",
            "Rien pour l'instant.",
        )


def test_an_agency_that_is_not_read_says_why_and_leads_to_its_site(page, store):
    networks(store, "atlas")
    agencies(store, ONE_OF_EACH)
    seen, tried = "Vérifié [date].", "Dernier essai [date]."
    unknown = (
        "Mentions légales introuvables ou illisibles : Scout ne lit pas un site sans connaître ses"
        " conditions."
    )
    quoted = f"« {CLAUSE} » Lu dans ses mentions légales dans un nouvel onglet [date]."
    groups = {
        "new": (
            "En attendant, vous pouvez aller voir leurs sites vous-même.",
            {"place": ""},
        ),
        "conditions": (GO, {"puits": f"{unknown} {seen}", "pont": quoted}),
        "refused": (GO, {"phare": seen}),
        "unreadable": (f"Certaines ont peut-être tout vendu. {GO}", {"parc": seen}),
        "silent": (GO, {"port": tried}),
    }
    with opened(page, store):
        for standing, (what_to_do, lines) in groups.items():
            unfold(page, standing)
            about = f"[data-standing={standing}] > .stack > p:not([hidden])"
            assert said(page, about) == [what_to_do]
            names = [f"Agence {key} dans un nouvel onglet Nantes" for key in lines]
            assert said(page, in_group(standing, ".name")) == names
            assert said(page, in_group(standing, ".state")) == [*lines.values()]
            ways = f"""[...document.querySelectorAll({json.dumps(in_group(standing, "a"))})]
                .map((one) => [one.href, one.target, one.relList.contains("noopener"),
                    one.relList.contains("noreferrer")])"""
            wanted = [f"https://{key}.example/" for key in lines]
            wanted += [NOTICE] if "pont" in lines else []
            assert page.run(ways) == [[way, "_blank", True, True] for way in wanted]
            dates = f"""[...document.querySelectorAll({json.dumps(in_group(standing, "time"))})]
                .map((one) => one.dateTime)"""
            looks = [ONE_OF_EACH[key] for key in lines]
            assert page.run(dates) == ["2026-12-23T09:00:00Z" for look in looks if look]
            assert not is_shown(page, in_group(standing, "input")), "nothing to turn on or off"


def test_a_site_still_to_discover_may_have_failed_once(page, store):
    networks(store, "atlas")
    agencies(store, {"place": None})
    why = "Ce site n'a pas répondu. Scout réessaiera dans quelques heures."
    store.sources.failed("place.example", START, SourceStatus.UNREACHABLE, why)
    with opened(page, store):
        assert page.text(TOP) == "Scout consulte 1 site, sans problème en ce moment."
        unfold(page, "new")
        assert said(page, in_group("new", ".state")) == [why]


# --- Without any agency -----------------------------------------------------------

NONE_NEAR = (
    "Scout ne connaît pour l'instant aucune agence locale près de vos recherches. Son annuaire est"
    " tenu par des bénévoles : il en manque."
)
OFF = (
    "Vous avez éteint les agences locales : Scout ne consulte plus leurs sites. Les annonces déjà"
    " trouvées restent dans vos listes."
)
SECTION = "section:has(#agencies)"


def test_when_there_is_no_agency_the_page_says_why(page, store):
    networks(store, "atlas")
    [search] = store.searches.all()
    store.searches.delete(search.id)
    first, last = (
        "Scout cherche aussi sur les sites des agences proches de vos recherches, quand leurs"
        " conditions le permettent.",
        "Annuaire des agences : © les contributeurs d'OpenStreetMap dans un nouvel onglet",
    )
    with opened(page, store):
        waits = "Scout cherchera les agences proches dès que votre recherche sera réglée."
        assert said(page, f"{SECTION} p:not([hidden], [hidden] *)") == [first, waits, last]
        assert page.run(f"document.querySelector('{SECTION} p a').pathname") == "/recherche"
        copyright = f"document.querySelector('{SECTION} p:last-child a').href"
        assert page.run(copyright) == "https://www.openstreetmap.org/copyright"
        pause = {"status": LoopStatus.PAUSED, "pause_reason": PauseReason.USER}
        store.loop.save(replace(store.loop.read(), **pause))  # no agency is asked for meanwhile
        store.searches.save(a_search(), START)
        page.run(NOW)
        wait_until_said(page, f"{SECTION} p:not([hidden], [hidden] *)", first, NONE_NEAR, last)
        assert not is_shown(page, ".groups")
        page.click("#agencies")
        wait_until_said(page, f"{SECTION} p:not([hidden], [hidden] *)", first, OFF, last)
        page.click("#agencies")
        wait_until_said(page, f"{SECTION} p:not([hidden], [hidden] *)", first, NONE_NEAR, last)
        page.wait_for(
            "Scout consultera les agences locales dès qu'il en connaîtra près de vos recherches.",
            ".say",
        )
        at_work(store)
        agencies(store, {"place": None})
        turn_until_said(page, ".groups > details:not([hidden]) h3", *NAMES)
        assert is_shown(page, ".groups")
        assert said(page, ".groups .count") == ["0", "1", "0", "0", "0", "0"]


# --- On and off -------------------------------------------------------------------


def test_the_agencies_are_turned_off_all_at_once_and_come_back_as_they_were(page, store):
    networks(store, "atlas")
    agencies(store, {**ONE_OF_EACH, **{f"n{number}": REFUSED for number in range(9)}})
    with opened(page, store):
        unfold(page, "read")
        look_for(page, "agence n5")
        wait_until_said(page, f"{FOUND} [role=status]", "1 agence trouvée.")
        page.click("#agencies")
        page.wait_for(OFF, SECTION)
        page.wait_for(OFF, ".say")
        assert not store.agencies.are_wanted()
        assert page.text(TOP) == "Scout consulte 1 site, sans problème en ce moment."
        assert not is_shown(page, f".groups, {FOUND}, #find")
        page.click("#agencies")
        page.wait_for("Scout consultera les agences locales à son prochain passage.", ".say")
        assert said(page, f"{FOUND} [role=status]") == ["1 agence trouvée."]
        assert is_shown(page, f"{FOUND} li")
        assert store.agencies.are_wanted()
        assert not is_shown(page, ".groups")
        assert OFF not in page.text(SECTION)
        page.click(f"{FOUND} button")
        page.wait("document.querySelector('.groups').checkVisibility()")
        assert is_shown(page, the_switch("quai.example")), "its group is still open"
        assert page.text(TOP).startswith("Scout consulte 1 réseau et 1 agence locale")


def test_one_agency_is_turned_off_and_on_where_it_is(page, store):
    networks(store, "atlas")
    agencies(store, {"quai": READ, "parc": READ})
    survey(store, "quai.example", "parc.example")
    home = a_listing(options={"source": "quai.example"})
    store.listings.save(home, START, whole_page=True)
    with opened(page, store):
        unfold(page, "read")
        page.click(the_switch("quai.example"))
        until(lambda: not store.sources.get("quai.example").enabled, "never turned off")
        page.wait_for(
            "Scout ne consulte plus Agence quai. Les annonces déjà trouvées restent dans vos"
            " listes.",
            ".say",
        )
        wait_until_said(
            page,
            in_group("read", ".state"),
            "Éteinte : Scout n'y cherche plus rien. Les annonces déjà trouvées restent dans vos"
            " listes.",
            "Aucune annonce dans votre zone. 1 200 sur tout le site. Consultée [date].",
        )
        assert said(page, "[data-standing=read] .told") == ["1 éteinte par vous."]
        assert page.text(TOP).startswith("Scout consulte 1 réseau et 1 agence locale,")
        page.click(the_switch("quai.example"))
        page.wait_for("Scout consultera Agence quai à son prochain passage.", ".say")
        assert store.sources.get("quai.example").enabled
        assert page.text(TOP).startswith("Scout consulte 1 réseau et 2 agences locales,")


def test_two_agencies_of_one_name_are_told_apart_by_their_town(page, store):
    networks(store, "atlas")
    towns = {"parc": "Nantes", "pré": "Rezé", "port": None}
    near = [an_agency(key, "Agence du Parc", town) for key, town in towns.items()]
    store.agencies.follow(near, Scope())
    for one in near:
        store.agencies.looked(one.site, READ, START)
    with opened(page, store):
        unfold(page, "read")
        names = ["Agence du Parc, Nantes", "Agence du Parc, Rezé", "Agence du Parc"]
        switches = "[...document.querySelectorAll('[data-standing=read] .switch')]"
        asked = f"{switches}.map((one) => one.ariaLabel)"
        assert sorted(page.run(asked)) == sorted(f"Consulter {name}" for name in names)
        details = said(page, "[data-standing=read] .sites summary")
        assert sorted(details) == sorted(f"Détails : {name}" for name in names)
        states = f"""{switches}.map((one) =>
            document.getElementById(one.getAttribute("aria-describedby")).innerText)"""
        assert all("pas encore" in state.lower() for state in page.run(states)), "said with it"


HELD = """
    const answered = window.fetch;
    window.fetch = async (address, ...rest) => {
        const told = await answered(address, ...rest);
        const isHeld = window.hold === `${rest[0].method} ${address}`;
        const others = window.release;
        if (isHeld) await new Promise((go) => (window.release = () => go(others?.())));
        return told;
    };
"""
"""The answers to one question wait for ``release``."""


def test_a_double_click_on_a_switch_turns_it_once(page, store):
    networks(store, "atlas", "boréal")
    enable, wanted = store.sources.enable, []
    store.sources.enable = lambda *given: wanted.append(given) or enable(*given)
    with opened(page, store, before=HELD):
        page.run("window.hold = 'PUT /api/sources/atlas'")
        page.click("#site-atlas", times=2)
        page.wait("window.release")
        page.run("release()")
        page.wait_for("Scout consulte 1 site, sans problème en ce moment.", TOP)
        page.wait("!document.querySelector('#site-atlas').ariaBusy")
        assert wanted == [("atlas", False)]
        after = "asked.slice(asked.indexOf('/api/sources/atlas') + 1)"
        assert "/api/status" in page.run(after), "the top bar follows at once"
        assert page.run("document.querySelector('#site-atlas').checked") is False


@pytest.mark.parametrize(
    ("list_of", "switch"),
    [("/api/sources", "#site-atlas"), ("/api/agencies", "#agencies")],
    ids=["a network", "the agencies"],
)
def test_an_answer_from_before_a_click_does_not_undo_it(page, store, list_of, switch):
    networks(store, "atlas", "boréal")
    agencies(store, {"quai": READ, "place": None})
    with opened(page, store, before=HELD):
        page.run(f"window.hold = 'GET {list_of}'")
        a_pass(store)
        page.run(NOW)
        page.wait("window.release")
        page.click(switch)
        page.wait(f"!document.querySelector('{switch}').checked")
        page.wait(f"!document.querySelector('{switch}').ariaBusy")
        page.run("window.hold = null; release(); new Promise((go) => setTimeout(go))")
        assert page.run(f"document.querySelector('{switch}').checked") is False


# --- To find an agency ------------------------------------------------------------


def test_a_field_finds_an_agency_by_its_name_or_its_town(page, store):
    networks(store, "atlas")
    named = [
        an_agency("oeuvre", "Étude de l'Œuvre", "Saint-Herblain"),
        an_agency("stella", "Stella Immo", "Rezé"),
        an_agency("pont", "Cabinet du Pont-Neuf", None),
        *(an_agency(f"n{number}", f"Agence n° {number}") for number in range(10)),
    ]
    store.agencies.follow(named, Scope())
    names = f"{FOUND} .name"
    with opened(page, store):
        assert is_shown(page, f"{FOUND} [role=status]"), "a screen reader says what enters it later"
        assert not is_shown(page, f"{FOUND} :is(button, .soft)")
        for typed, found in {
            "REZE": ["Stella Immo"],
            "etude  oeuvre": ["Étude de l'Œuvre"],
            "œuvre herblain": ["Étude de l'Œuvre"],
            "St Herblain": ["Étude de l'Œuvre"],
            "ste": ["Stella Immo"],
            "pont neuf": ["Cabinet du Pont-Neuf"],
        }.items():
            look_for(page, typed)
            until(
                lambda found=found: (
                    [one.split(" dans un nouvel onglet")[0] for one in said(page, names)] == found
                ),
                f"{typed}: never {found}",
            )
            assert said(page, f"{FOUND} [role=status]") == ["1 agence trouvée."]
            assert not is_shown(page, ".groups")
        look_for(page, "nantes")
        wait_until_said(page, f"{FOUND} [role=status]", "10 agences trouvées.")
        look_for(page, "introuvable")
        wait_until_said(
            page,
            f"{FOUND} [role=status]",
            "Aucune agence de ce nom, ni dans cette ville. L'annuaire est tenu par des bénévoles :"
            " il en manque.",
        )
        assert said(page, names) == []
        assert not is_shown(page, f"{FOUND} .soft"), "there is no site to go and see"


def test_the_field_only_comes_beyond_a_dozen_agencies(page, store):
    networks(store, "atlas")
    agencies(store, {f"n{number}": None for number in range(12)})
    with opened(page, store):
        assert not is_shown(page, "#find")
        places = page.run(TOPS)
        agencies(store, {f"n{number}": None for number in range(13)})
        page.run(NOW)
        wait_until_said(page, "[data-standing=new] .count", "13")
        assert is_shown(page, "#find")
        assert page.run(TOPS) == places, "its room was there"
        agencies(store, {f"n{number}": None for number in range(12)})
        page.run(NOW)
        wait_until_said(page, "[data-standing=new] .count", "12")
        assert is_shown(page, "#find"), "someone may be about to use it"


def test_each_agency_that_is_found_tells_its_own_fate(page, store):
    networks(store, "atlas")
    agencies(store, {**ONE_OF_EACH, **{f"n{number}": None for number in range(6)}})
    survey(store, "quai.example", listed=41)
    with opened(page, store):
        look_for(page, "agence p")
        wait_until_said(page, f"{FOUND} [role=status]", "6 agences trouvées.")
        assert said(page, f"{FOUND} .state") == [
            "Scout n'a pas encore découvert son site.",
            "Son site ne répond pas, ou son adresse mène ailleurs. Scout y revient chaque semaine.",
            "Scout n'y trouve aucun bien à vendre qu'il sache lire.",
            "Son site refuse les robots : Scout respecte ce choix.",
            "Mentions légales introuvables ou illisibles : Scout ne lit pas un site sans connaître"
            " ses conditions.",
            f"Ses conditions l'interdisent : « {CLAUSE} » Lu dans ses mentions légales dans un"
            " nouvel onglet [date].",
        ]
        assert said(page, f"{FOUND} > .soft") == [
            "Les sites que Scout ne lit pas, vous pouvez aller les voir vous-même."
        ]
        assert is_shown(page, f"{FOUND} > .soft")
        store.agencies.looked("place.example", READ, START)
        page.run(NOW)
        wait_until_said(page, f"{FOUND} li:first-child .state", "Scout lit maintenant son site.")
        look_for(page, "quai")
        wait_until_said(
            page,
            f"{FOUND} .state",
            "Aucune annonce dans votre zone. 41 sur tout le site. Consultée [date].",
        )
        assert not is_shown(page, f"{FOUND} > .soft"), "Scout reads it"
        page.click(the_switch("quai.example", "found"))
        until(lambda: not store.sources.get("quai.example").enabled, "never turned off")
        wait_until_said(page, f"{FOUND} .state", "Éteinte : Scout n'y cherche plus rien.")


def test_the_groups_come_back_as_they_were_when_the_field_is_emptied(page, store):
    networks(store, "atlas")
    agencies(store, {f"n{number}": REFUSED for number in range(13)})
    with opened(page, store):
        unfold(page, "refused")
        # Some browsers empty such a field by themselves, but not when a program presses the key.
        escape = "new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })"
        for empty in (
            lambda: page.run(f"{FOCUS}.dispatchEvent({escape})"),
            lambda: page.click(f"{FOUND} button"),
            lambda: page.press(*["Backspace"] * 3),
        ):
            look_for(page, "n12")
            wait_until_said(page, f"{FOUND} [role=status]", "1 agence trouvée.")
            assert not is_shown(page, ".groups")
            empty()
            page.wait("document.querySelector('.groups').checkVisibility()")
            assert said(page, f"{FOUND} [role=status]") == [""]
            assert not is_shown(page, f"{FOUND} :is(button, .soft, li)")
            assert page.run("document.querySelector('[data-standing=refused]').open")
            assert page.run("document.querySelectorAll('.groups li').length") == 13
            assert page.run(f"{FOCUS}.id + {FOCUS}.value") == "find", "the user may go on"


def test_the_field_stays_where_it_is_while_one_types(page, store):
    """Even when the page gets shorter than what one sees of it."""
    networks(store, "atlas")
    agencies(store, {f"n{number}": REFUSED for number in range(30)})
    field = "document.getElementById('find')"
    with opened(page, store):
        unfold(page, "refused")
        page.run(f"{field}.scrollIntoView({{ block: 'start' }})")
        page.run(f"{field}.focus({{ preventScroll: true }})")
        before = page.run(f"{field}.getBoundingClientRect().top")
        page.write("n12", at_once=True)
        wait_until_said(page, f"{FOUND} [role=status]", "1 agence trouvée.")
        assert page.run(f"{field}.getBoundingClientRect().top") == before


def test_the_field_comes_back_in_sight_when_it_is_emptied(page, store):
    """However far down the list one was."""
    networks(store, "atlas")
    agencies(store, {f"n{number}": REFUSED for number in range(30)})
    is_in_sight = """(() => {
        const { top, bottom } = document.getElementById("find").getBoundingClientRect();
        return top >= 0 && bottom <= innerHeight;
    })()"""
    page.size(1280, 400)
    with opened(page, store):
        look_for(page, "agence")
        wait_until_said(page, f"{FOUND} [role=status]", "30 agences trouvées.")
        page.run("scrollTo(0, document.body.scrollHeight)")
        page.wait(f"!{is_in_sight}")
        page.run(f"document.querySelector('{FOUND} button').click()")
        page.wait("document.querySelector('.groups').checkVisibility()")
        assert page.run(is_in_sight)
        assert page.run(f"{FOCUS}.id") == "find"


@pytest.mark.parametrize(
    ("some", "words"),
    [(31, "Voir l'autre agence"), (33, "Voir les 3 autres agences")],
    ids=["one", "three"],
)
def test_beyond_thirty_agencies_the_others_are_one_click_away(page, store, some, words):
    networks(store, "atlas")
    agencies(store, {f"n{number}": REFUSED for number in range(some)})
    lines = f"document.querySelectorAll('{FOUND} li')"
    with opened(page, store):
        look_for(page, "nantes")
        wait_until_said(page, f"{FOUND} [role=status]", f"{some} agences trouvées.")
        assert page.run(f"{lines}.length") == 30
        page.tab_to(words, most=100)
        page.press("Enter")
        assert page.run(f"{lines}.length") == some
        assert page.run(f"{lines}[30] === {FOCUS}")
        assert not is_shown(page, f"{FOUND} .next button")


# --- While Scout works ------------------------------------------------------------

WATCHED = """{
    window.written = [];
    const place = (one) => (one.closest ? one : one.parentElement).closest("li, summary, .next");
    new MutationObserver((all) => {
        for (const { target } of all) written.push(place(target)?.innerText ?? target.className);
    }).observe(document.querySelector("main"), {
        subtree: true, childList: true, characterData: true,
    });
}"""
"""Remembers where the page writes, from now on."""


def test_an_open_group_stays_as_it_is_while_agencies_come_and_go(page, store):
    networks(store, "atlas")
    before = {"place": None, "phare": None, "parc": None, "quai": REFUSED, "port": REFUSED}
    agencies(store, before)
    with opened(page, store):
        unfold(page, "new")
        unfold(page, "refused")
        places = page.run(TOPS)
        page.run("document.querySelector('a[href=\"https://phare.example/\"]').focus()")
        page.run(WATCHED)
        agencies(store, {**before, "phare": REFUSED, "port": SILENT})
        page.run(NOW)
        wait_until_said(page, ".groups .count", "0", "2", "0", "2", "0", "1")
        assert said(page, in_group("new", ".state")) == ["", "Refuse les robots.", ""]
        assert said(page, in_group("refused", ".state")) == ["Vérifié [date].", "Ne répond pas."]
        assert page.run(TOPS) == places
        assert page.run(f"{FOCUS}.href") == "https://phare.example/"
        assert {plain(text.split("\n")[0]) for text in page.run("written")} == {
            "À découvrir",
            "Agence phare",
            "Agence port",
            "Voir 1 agence de plus",
            "Ne répondent pas",
        }, "the rest is left alone"
        page.tab_to("Voir 1 agence de plus")
        page.press("Enter")
        assert said(page, in_group("refused", ".name")) == [
            f"Agence {key} dans un nouvel onglet Nantes" for key in ("quai", "port", "phare")
        ]
        last = "document.querySelector('[data-standing=refused] li:last-child')"
        assert page.run(f"{FOCUS} === {last}")
        assert not is_shown(page, "[data-standing=refused] .next button")


def test_the_keyboard_goes_on_when_there_is_no_more_agency_to_show(page, store):
    networks(store, "atlas")
    agencies(store, {"place": None, "phare": None, "quai": REFUSED})
    with opened(page, store):
        unfold(page, "refused")
        store.agencies.looked("phare.example", REFUSED, START)
        page.run(NOW)
        page.wait_for("Voir 1 agence de plus", "[data-standing=refused]")
        page.tab_to("Voir 1 agence de plus")
        store.agencies.looked("phare.example", SILENT, START)
        page.run(NOW)
        wait_until_said(page, ".groups .count", "0", "1", "0", "1", "0", "1")
        assert page.run(f"{FOCUS} === document.querySelector('[data-standing=refused] li')")


@pytest.mark.parametrize("is_looking", [False, True], ids=["in a group", "in the field"])
def test_the_keyboard_goes_on_when_all_the_agencies_go_at_once(page, store, is_looking):
    """They were turned off in another tab, under what the keyboard was on."""
    networks(store, "atlas")
    agencies(store, {f"n{number}": REFUSED for number in range(13)})
    with opened(page, store, before=AHEAD):
        if is_looking:
            page.tab_to("Retrouver une agence")
        else:
            unfold(page, "refused")
            page.tab_to("Agence n0")
        store.agencies.want(False)
        page.run("window.ahead = 60_000")
        until(lambda: page.run(NOW) and not is_shown(page, ".groups"), "never turned off")
        assert page.run(f"{FOCUS}.id") == "agencies"


def test_an_agency_that_leaves_an_open_group_says_where_it_went(page, store):
    """In a few words: even in the narrowest window, no line moves."""
    networks(store, "atlas")
    leave = {
        "quai": (READ, "Scout lit maintenant son site."),
        "pont": (CLOSED, "Ses conditions l'interdisent."),
        "phare": (REFUSED, "Refuse les robots."),
        "parc": (UNREADABLE, "Aucun bien trouvé."),
        "port": (SILENT, "Ne répond pas."),
    }
    agencies(store, dict.fromkeys(["place", *leave, "loin"]))
    with opened(page, store):
        page.size(320)
        unfold(page, "new")
        places = page.run(TOPS)
        agencies(store, {"place": None, **{key: look for key, (look, _) in leave.items()}})
        page.run(NOW)
        wait_until_said(
            page,
            in_group("new", ".state"),
            "",
            *(words for _, words in leave.values()),
            "N'est plus près de vos recherches.",
        )
        assert said(page, "[data-standing=new] .count") == ["1"]
        assert page.run(TOPS) == places


def test_a_group_that_was_read_keeps_its_line_when_the_site_closes(page, store):
    networks(store, "atlas")
    agencies(store, {"quai": READ, "place": None})
    with opened(page, store):
        unfold(page, "read")
        page.run(f"document.querySelector({the_switch('quai.example')!r}).focus()")
        store.agencies.looked("quai.example", CLOSED, START)
        page.run(NOW)
        wait_until_said(page, in_group("read", ".state"), "Ses conditions l'interdisent.")
        assert page.run(f"{FOCUS}.id") == "read-quai.example"
        assert page.text(TOP) == "Scout consulte 1 site, sans problème en ce moment."


def test_the_keyboard_goes_on_from_the_line_whose_link_has_gone(page, store):
    networks(store, "atlas")
    agencies(store, {"pont": CLOSED, "place": None})
    with opened(page, store):
        unfold(page, "conditions")
        page.run(f"document.querySelector('a[href=\"{NOTICE}\"]').focus()")
        store.agencies.looked("pont.example", REFUSED, START)
        page.run(NOW)
        wait_until_said(page, in_group("conditions", ".state"), "Refuse les robots.")
        assert page.run(f"{FOCUS}.matches('.groups li')")


def test_the_first_tour_fills_groups_that_have_their_place(page, store):
    networks(store, "atlas")
    agencies(store, {"place": None, "parc": None, "quai": None})
    with opened(page, store):
        assert said(page, ".groups .count") == ["0", "3", "0", "0", "0", "0"]
        page.click("[data-standing=read] > summary")
        page.wait_for("Aucune pour l'instant.", "[data-standing=read]")
        store.agencies.looked("quai.example", READ, START)
        page.run(NOW)
        wait_until_said(page, in_group("read", ".state"), "Pas encore consultée.")
        assert "Aucune pour l'instant." not in page.text("[data-standing=read]")
        store.agencies.looked("parc.example", READ, START)
        page.run(NOW)
        page.wait_for("Voir 1 agence de plus", "[data-standing=read]")
        assert said(page, ".groups .count") == ["2", "1", "0", "0", "0", "0"]


def test_after_the_tour_an_empty_group_only_comes_with_its_first_agency(page, store):
    """At the end: those that the user sees do not move."""
    networks(store, "atlas")
    agencies(store, {"quai": READ, "parc": READ, "port": SILENT})
    survey(store, "parc.example")
    with opened(page, store):
        shown = ".groups > details:not([hidden]) h3"
        assert said(page, shown) == ["Lues par Scout", "Ne répondent pas"]
        store.agencies.looked("quai.example", CLOSED, START)
        page.run(NOW)
        now = "Lues par Scout", "Ne répondent pas", "Leurs conditions l'interdisent"
        wait_until_said(page, shown, *now)


AHEAD = "const now = Date.now; window.ahead = 0; Date.now = () => now() + ahead;"


def test_after_the_tour_the_agencies_are_asked_for_once_a_minute(page, store):
    networks(store, "atlas")
    agencies(store, {"quai": READ, "pont": CLOSED})
    survey(store, "quai.example")
    with opened(page, store, before=AHEAD):
        assert "/api/agencies" not in asked_at_the_next_turn(page)
        store.agencies.looked("quai.example", CLOSED, START)
        page.run("window.ahead = 60_000")
        turn_until_said(page, ".groups .count", "0", "0", "2", "0", "0", "0")


BELOW = in_group("refused", "a[href='https://n4.example/']")


@pytest.mark.parametrize(
    ("held", "is_pointed", "anchoring"),
    [
        (BELOW, True, "auto"),
        (BELOW, True, "none"),
        ("#site-réseau-6 ~ .state .line", True, "none"),
        (BELOW, False, "none"),
    ],
    ids=["the browser helps", "it does not", "a line that is written again", "the keyboard"],
)
def test_nothing_moves_when_lines_grow_above(page, store, held, is_pointed, anchoring):
    """Under the pointer, or else where the keyboard is. Some browsers do it too: never twice."""
    names = [f"réseau-{number}" for number in range(9)]
    networks(store, *names)
    agencies(store, {f"n{number}": REFUSED for number in range(9)})
    with opened(page, store):
        page.size(700, 1400)
        page.run(f"document.documentElement.style.overflowAnchor = {anchoring!r}")
        unfold(page, "refused")
        page.run(
            f"""window.held = document.querySelector({json.dumps(held)});
            window.line = held.closest("li");
            held.scrollIntoView({{ block: "end" }});"""
        )
        x, y = page.run("(({ left, top }) => [left + 5, top + 5])(held.getBoundingClientRect())")
        if not is_pointed:
            page.run("held.focus({ preventScroll: true })")
            x, y = 5, 5  # the top bar
        page.ask("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        page.wait(f"line.matches(':hover') === {json.dumps(is_pointed)}")
        top, scrolled = page.run("[line.getBoundingClientRect().top, scrollY]")
        survey(store, *names)
        a_pass(store)
        page.run(NOW)
        page.wait_for("1 200 sur tout le site.", ".sites")
        page.run("new Promise((go) => requestAnimationFrame(() => requestAnimationFrame(go)))")
        after, scrolled_after = page.run("[line.getBoundingClientRect().top, scrollY]")
        assert scrolled_after > scrolled + 100, "the lines above take more room"
        assert abs(after - top) <= 1
        assert page.run(f"line.matches(':hover') === {json.dumps(is_pointed)}")


def test_folding_a_long_group_leaves_the_window_where_it_is(page, store):
    networks(store, "atlas")
    agencies(store, {f"n{number}": REFUSED for number in range(60)})
    with opened(page, store):
        unfold(page, "refused")
        page.click("[data-standing=refused] > summary")
        page.wait("!document.querySelector('.groups li')")
        unfold(page, "refused")
        page.run("document.querySelector('.groups summary').scrollIntoView({ block: 'start' })")
        before = page.run("scrollY")
        page.press("Tab")  # the window follows the keyboard
        page.run("document.querySelector('[data-standing=refused] > summary').focus()")
        page.run(f"scrollTo(0, {before})")
        page.press("Enter")
        page.wait("!document.querySelector('.groups li')")
        assert page.run("scrollY") == before


# --- When something is missing ----------------------------------------------------

BROKEN = """
    const asks = window.fetch;
    window.broken = %s;
    window.fetch = (address, ...rest) => {
        if (!broken.includes(address)) return asks(address, ...rest);
        const answer = { message: `En panne : ${address}`, problems: [] };
        return Promise.resolve(new Response(JSON.stringify(answer), { status: 500 }));
    };
"""


def broken(*addresses: str) -> str:
    return BROKEN % json.dumps(addresses)


PROBLEM = "main .notice.alert"


def test_a_list_that_fails_leaves_the_other_one(page, store):
    networks(store, "atlas", "boréal")
    agencies(store, {"quai": READ, "pont": CLOSED})
    with opened(page, store, before=broken("/api/agencies")):
        assert said(page, PROBLEM) == ["En panne : /api/agencies Réessayer"]
        assert page.text(TOP) == "Scout consulte 2 sites, sans problème en ce moment."
        assert said(page, ".sites .name") == ["Atlas", "Boréal"]
        page.click(f"{PROBLEM} button")
        page.wait(f"!{FOCUS}.ariaBusy && {FOCUS}.closest('.notice')")
        page.run("window.broken = []")
        page.press("Enter")
        page.wait_for("Scout consulte 2 réseaux et 1 agence locale", TOP)
        assert page.run(f"{FOCUS}.textContent") == "Agences locales"
        assert said(page, ".groups .count") == ["1", "0", "1", "0", "0", "0"]


def test_a_list_that_fails_later_is_asked_for_again(page, store):
    """What is there stays until then."""
    networks(store, "atlas")
    agencies(store, {"quai": READ, "place": None})
    with opened(page, store, before=broken()):
        page.run("window.broken = ['/api/sources', '/api/agencies']")
        survey(store, "atlas")
        store.agencies.looked("place.example", REFUSED, START)
        a_pass(store)
        asked_at_the_next_turn(page)
        assert said(page, ".sites .state") == ["Pas encore consulté."]
        assert said(page, ".groups .count") == ["1", "1", "0", "0", "0", "0"]
        assert said(page, PROBLEM) == []
        page.run("window.broken = []")
        now = "Aucune annonce dans votre zone. 1 200 sur tout le site. Consulté [date]."
        turn_until_said(page, ".sites .state", now)
        turn_until_said(page, ".groups .count", "1", "0", "0", "1", "0", "0")


def test_the_journal_of_a_site_is_asked_for_again(page, store):
    networks(store, "atlas")
    journal = "/api/sources/atlas/requests?limit=15"
    with opened(page, store, before=broken(journal)):
        page.click("#site-atlas ~ details > summary")
        wait_until_said(page, PROBLEM, f"En panne : {journal} Réessayer")
        page.run("window.broken = []")
        page.click(f"{PROBLEM} button")
        page.wait_for("Rien pour l'instant.", ".sites")
        assert plain(page.run(f"{FOCUS}.textContent")) == "Rien pour l'instant."


@pytest.mark.parametrize(
    ("switch", "address"),
    [("#site-atlas", "/api/sources/atlas"), ("#agencies", "/api/agencies")],
    ids=["a network", "the agencies"],
)
def test_a_switch_comes_back_when_it_can_not_be_turned(page, store, switch, address):
    networks(store, "atlas")
    agencies(store, {"quai": READ})
    with opened(page, store, before=broken()):
        page.run(f"window.broken = [{address!r}]")
        page.click(switch)
        page.wait_for(f"En panne : {address}", ".say")
        assert page.run(f"document.querySelector('{switch}').checked") is True
        assert page.text(TOP) == (
            "Scout consulte 1 réseau et 1 agence locale, sans problème en ce moment."
        )


def test_agencies_stay_as_they_are_when_the_networks_are_asked_for_again(page, store):
    networks(store, "atlas")
    agencies(store, {"quai": READ, "place": None})
    with opened(page, store, before=broken("/api/sources")):
        assert said(page, PROBLEM) == ["En panne : /api/sources Réessayer"]
        assert page.text(TOP) == "Scout consulte 1 agence locale, sans problème en ce moment."
        unfold(page, "read")
        page.run("window.kept = document.querySelector('[data-standing=read] li')")
        a_pass(store)  # the page must not start again by itself: the group would be folded
        store.agencies.looked("place.example", REFUSED, START)
        page.run(NOW)
        wait_until_said(page, "[data-standing=refused] .count", "1")
        page.run("window.broken = []")
        assert "/api/sources" not in asked_at_the_next_turn(page), "its button does it"
        page.click(f"{PROBLEM} button")
        page.wait_for("Scout consulte 1 réseau et 1 agence locale", TOP)
        assert said(page, PROBLEM) == []
        assert page.run(f"{FOCUS}.textContent") == "Réseaux"
        assert page.run("kept === document.querySelector('[data-standing=read] li')")


def test_agencies_that_are_all_closed_do_not_stand_for_networks_that_did_not_come(page, store):
    """« Tous les sites sont éteints » would be false."""
    networks(store, "atlas")
    agencies(store, {"pont": CLOSED})
    with opened(page, store, before=broken("/api/sources")):
        assert said(page, PROBLEM) == ["En panne : /api/sources Réessayer"]
        assert page.text(TOP) == ""


def test_when_both_lists_fail_there_is_one_way_to_try_again(page, store):
    networks(store, "atlas")
    with opened(page, store, before=broken("/api/sources", "/api/agencies")):
        assert len(said(page, PROBLEM)) == 1
        page.run("window.broken = []")
        page.click(f"{PROBLEM} button")
        page.wait_for("Scout consulte 1 site, sans problème en ce moment.")


NEVER = """
    const hears = window.fetch, waits = window.setTimeout;
    window.silent = ["/api/agencies"];
    window.coming = 0;
    window.fetch = async (address, ...rest) => {
        if (silent.includes(address)) return new Promise(() => {});
        coming += 1;
        const told = await hears(address, ...rest);
        const { status, headers } = told, words = await told.text();
        coming -= 1;
        window.hasCome ||= address === "/api/sources";
        return new Response(words || null, { status, headers });
    };
    window.setTimeout = (action, delay, ...rest) => {
        const left = () => coming > 0 || !window.hasCome;
        const soon = () => (left() ? waits(soon, 50) : waits(action, 500, ...rest));
        return delay === 10_000 && silent.length ? soon() : waits(action, delay, ...rest);
    };
"""
"""The agencies never come. Ten seconds are soon over, once all that is to come is there to its
last word, and as long as something is silent: a slow computer needs them for the next try."""


def test_a_list_that_never_comes_does_not_hold_the_other_one(page, store):
    networks(store, "atlas")
    with opened(page, store, before=NEVER):
        assert said(page, ".sites .name") == ["Atlas"]
        assert said(page, PROBLEM) == [
            "Cette liste se fait attendre. Réessayez dans un instant. Réessayer"
        ]
        page.run("window.silent = []")
        page.click(f"{PROBLEM} button")
        page.wait_for(NONE_NEAR)


# --- Whatever is written there ----------------------------------------------------

HOSTILE = "<img src=x onerror=\"document.title='pris'\"><script>document.title='pris'</script>"
LONG = "Agence immobilière du Vieux Marché et des Quais de la Loire, transactions et gestion"


def test_a_site_can_not_slip_code_into_the_page(page, store):
    networks(store, "atlas")
    trap = Look(standing=Standing.CONDITIONS, notice="javascript:alert(1)", clause=HOSTILE)
    looks: dict[str, Look | None] = {"lue": READ, "fermée": trap}
    store.agencies.follow([an_agency(key, HOSTILE, HOSTILE) for key in looks], Scope())
    for key, look in looks.items():
        store.agencies.looked(f"{key}.example", look, START)
    store.sources.failed("lue.example", START, SourceStatus.CHANGED, HOSTILE)
    with opened(page, store):
        for standing in ("read", "conditions"):
            unfold(page, standing)
        assert page.text(".groups").count(HOSTILE) == 8
        assert page.run("document.querySelectorAll('main script, main img').length") == 0
        assert page.run("document.title") == "Sources · Scout"
        assert page.run("document.querySelector('.groups .state a').href") == ""
        assert page.said == []


def beyond(page: Browser) -> dict[tuple[int, str], int]:
    """By how much the page sticks out, at each width, with our letters and with wider ones."""
    found = {}
    for width, letters in product((320, 768, 1280), ("", 'Verdana, "DejaVu Sans"')):
        page.size(width)
        page.run(f"document.documentElement.style.fontFamily = {letters!r}")
        page.wait(f"innerWidth === {width}")
        found[width, letters] = page.run(
            "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
    return found


def test_nothing_is_too_wide(page, store):
    """Neither with our letters, nor with wider ones: a browser may refuse ours."""
    networks(store, "atlas", "a" * 60)
    clause = Look(
        standing=Standing.CONDITIONS, notice=NOTICE, clause="Interdiction " * 21 + "x" * 127
    )
    looks: Sequence[Look | None] = (READ, clause, REFUSED, UNREADABLE, SILENT, None)
    near = [
        an_agency(f"{key}{number}", name, town)
        for number in range(len(looks))
        for key, name, town in (
            ("longue", LONG, "Saint-Philbert-de-Grand-Lieu"),
            ("collée", "Immobilièreduvieuxmarchéetdesquaisdelaloiretransactions", None),
            ("courte", "A", "Y"),
        )
    ]
    store.agencies.follow(near, Scope())
    for number, look in enumerate(looks):
        for key in ("longue", "collée", "courte"):
            if look:
                store.agencies.looked(f"{key}{number}.example", look, START)
    survey(store, "longue0.example", listed=1_234_567, unplaced=1_234)
    fail(store, "collée0.example")
    for key in ("atlas", "longue0.example"):
        for purpose, status in product(RequestPurpose, (200, 503, None)):
            address = f"https://{key}/{'x' * 200}?annonce={'9' * 90}"
            one = store.requests.start(key, purpose, address, START)
            store.requests.end(one, status, START + timedelta(seconds=2))

    with opened(page, store):
        page.run("for (const one of document.querySelectorAll('main details')) one.open = true")
        page.wait("document.querySelectorAll('.groups li').length === 18")
        page.run("for (const one of document.querySelectorAll('.sites details')) one.open = true")
        page.wait("document.querySelectorAll('.sites details h4').length >= 2")
        page.wait("document.querySelectorAll('.sites table').length === 2")
        assert set(beyond(page).values()) == {0}, beyond(page)
        look_for(page, "a")
        page.wait(f"document.querySelectorAll('{FOUND} li').length === 18")
        assert set(beyond(page).values()) == {0}, beyond(page)


# --- Without a mouse --------------------------------------------------------------


def test_everything_is_done_without_a_mouse(page, store):
    networks(store, "atlas")
    agencies(store, {**{f"n{number}": REFUSED for number in range(12)}, "quai": READ})
    with opened(page, store):
        page.tab_to("Consulter Atlas")
        page.press(" ")
        until(lambda: not store.sources.get("atlas").enabled, "never turned off")
        assert page.run(f"{FOCUS}.id") == "site-atlas"
        page.tab_to("Consulter les agences locales")
        page.press(" ")
        page.wait_for(OFF, SECTION)
        page.press(" ")
        page.wait("document.querySelector('.groups').checkVisibility()")
        assert store.agencies.are_wanted()
        assert page.run(f"{FOCUS}.id") == "agencies"
        page.tab_to("Lues par Scout")
        page.press("Enter")
        page.wait("document.querySelector('.groups li')")
        page.tab_to("Consulter Agence quai")
        page.press(" ")
        until(lambda: not store.sources.get("quai.example").enabled, "never turned off")
        page.tab_to("Détails : Agence quai")
        page.press("Enter")
        page.tab_to("quai.example")
        page.tab_to("Refusent les robots")
        page.press("Enter")
        page.wait("document.querySelectorAll('.groups li').length === 13")
        page.tab_to("Agence n0")
        page.run("document.getElementById('agencies').focus()")
        page.tab_to("Retrouver une agence")
        page.write("n7", at_once=True)
        wait_until_said(page, f"{FOUND} [role=status]", "1 agence trouvée.")
        page.tab_to("Agence n7")
        page.run("document.getElementById('agencies').focus()")
        page.tab_to("Revenir à toutes les agences")
        page.press("Enter", repeated=5)
        page.wait("document.querySelector('.groups').checkVisibility()")
        assert page.run(f"{FOCUS}.id") == "find"


def test_titles_go_down_one_level_at_a_time(page, store):
    networks(store, "atlas")
    agencies(store, {**{f"n{number}": REFUSED for number in range(12)}, "quai": READ})
    levels = """[...document.querySelectorAll("main :is(h1, h2, h3, h4, h5)")]
        .filter((one) => one.checkVisibility()).map((one) => Number(one.tagName[1]))"""

    def go_down() -> bool:
        found = page.run(levels)
        return found[0] == 1 and all(below <= above + 1 for above, below in pairwise(found))

    with opened(page, store):
        page.click("#site-atlas ~ details > summary")
        page.wait_for("Rien pour l'instant.", ".sites")  # it comes later, and moves what is below
        unfold(page, "read")
        page.click(f"{the_switch('quai.example')} ~ details > summary")
        page.wait("document.querySelectorAll('.sites details .stack p').length >= 4")
        assert go_down()
        look_for(page, "quai")
        wait_until_said(page, f"{FOUND} [role=status]", "1 agence trouvée.")
        assert go_down()
        page.click(".opener button")
        assert go_down()


# --- The big sites: to connect a mailbox ------------------------------------------

BOX = Mailbox(address="mes-alertes@gmail.com", server="imap.gmail.com")
OWN = Mailbox(address="mes.alertes@exemple.fr", server="imap.exemple.fr")
PASSWORD = "qrst uvwx hijk lmno"  # as Google shows it
BIG = "section:has(#grands-sites)"
DOING = ".mail .state"  # how the mailbox is doing
ALOUD = "p[role=status].hidden-text"  # only for a screen reader
SENT = f"{BIG} .sites .state"  # what came of the alerts of each big site
VALUES = "[...document.querySelectorAll('main form input')].map((one) => one.value)"

FINE = "Scout consulte 1 site, sans problème en ce moment."
TRYING = "Scout essaie d'ouvrir cette boîte."
LATER = "Pas encore lue. Scout la lira à son prochain passage."
AGAIN = "Scout réessaiera tout seul."
ANSWER = "La boîte répond. Messages reçus depuis 30 jours : PAP (1)."
REFUSAL = "Gmail n'accepte pas ce mot de passe."
CANCELLED = (
    "Cette boîte s'ouvrait encore [date]. Si vous avez changé le mot de passe du compte, Google a"
    " annulé celui de Scout."
)
SILENCE = "Votre messagerie ne peut pas répondre pour l'instant."
LOCKED = "Le trousseau de l'ordinateur est verrouillé."
STAY = "Les annonces déjà trouvées restent dans vos listes."


@pytest.fixture
def given(monkeypatch) -> dict[str, Any]:
    """What the dashboard works with, besides its database: ``vault`` is its keychain. A test
    may change it before the page opens."""
    mine: dict[str, Any] = {"vault": FakeVault()}
    monkeypatch.setattr("tests.dashboard.pages.Tools", lambda **usual: Tools(**usual | mine))
    return mine


def fill_in(page: Browser, address: str, password: str = PASSWORD) -> None:
    """In place of what the form holds. The keyboard is then on the password."""
    for field, words in (("address", address), ("password", password)):
        page.run(f"document.getElementById('mail-{field}').select()")
        page.write(words, at_once=True)


def connect(page: Browser, address: str = BOX.address) -> None:
    """From the first button to the moment when the loop is asked to try it."""
    page.click(".opener button")
    fill_in(page, address)
    page.press("Enter")
    page.wait_for(TRYING, DOING)


def answer(store: Store, words: str) -> None:
    """The loop has tried it."""
    [asked] = store.controls.waiting()
    store.controls.answer(asked.id, words, START)


def test_a_mailbox_is_connected_without_a_mouse(page, store, given):
    networks(store, "atlas")
    store.agencies.want(False)  # with them, the sentence at the top is written at each turn
    with opened(page, store):
        assert page.text(TOP) == FINE
        page.tab_to("Brancher mes alertes")
        page.press("Enter")
        first = "Étape 1 : Créez une adresse pour vos alertes"
        assert plain(page.run(f"{FOCUS}.textContent")) == first
        links = """[...document.querySelectorAll(".steps a")]
            .map((one) => [one.href, one.target, one.rel])"""
        assert page.run(links) == [
            [f"https://{place}", "_blank", "noreferrer noopener"]
            for place in (
                "accounts.google.com/signup",
                "myaccount.google.com/signinoptions/two-step-verification",
                "myaccount.google.com/apppasswords",
            )
        ]
        page.tab_to("Adresse de cette boîte")
        page.write(BOX.address)
        page.tab_to("Mot de passe d'application")
        page.write(PASSWORD)
        page.press("Enter")
        wait_until_said(page, DOING, f"{TRYING} Comptez quelques secondes.")
        assert f"{TRYING} Comptez quelques secondes." in said(page, "[role=status]")
        assert page.run(f"{FOCUS}.textContent") == "Grands sites"
        assert store.mailbox.state().mailbox == BOX
        assert given["vault"] == {BOX.address: PASSWORD.replace(" ", "")}
        assert page.text(TOP) == f"{FINE} Il lira bientôt vos alertes."
        answer(store, ANSWER)
        wait_until_said(page, DOING, ANSWER)
        assert ANSWER in said(page, "[role=status]"), "a screen reader says it too"
        store.mailbox.answered(BOX, START)
        turn_until_said(page, DOING, "Lue [date].")
        assert page.text(TOP) == f"{FINE} Il lit aussi vos alertes."
        assert page.said == []


def test_what_comes_of_it_is_in_sight(page, store):
    """The steps were long, and have gone."""
    networks(store, "atlas")
    with opened(page, store):
        page.size(320, 600)
        connect(page)
        place = f"document.querySelector({DOING!r}).getBoundingClientRect()"
        assert page.run(f"{place}.top > 0 && {place}.bottom < innerHeight")


def test_the_top_leads_to_the_steps_until_there_is_a_mailbox(page, store):
    networks(store, *(f"réseau-{number}" for number in range(20)))
    with opened(page, store):
        assert said(page, "h1 ~ p")[1] == (
            "Et Leboncoin, SeLoger, PAP ou Bien'ici ? Scout lit les alertes que ces sites vous"
            " envoient : brancher mes alertes."
        )
        page.click("h1 ~ p a")
        page.wait("document.querySelector('.steps').checkVisibility()")
        place = "document.querySelector('#grands-sites').getBoundingClientRect().top"
        page.wait(f"{place} > 0 && {place} < innerHeight / 2")
        assert not is_shown(page, ".opener")
        fill_in(page, BOX.address)
        page.press("Enter")
        page.wait_for(TRYING, DOING)
        assert not is_shown(page, "h1 + p + p, .steps, .opener")


@pytest.mark.parametrize(
    ("address", "password", "locked", "field", "message"),
    [
        ("", PASSWORD, False, "address", "Indiquez l'adresse de cette boîte."),
        (BOX.address, "", False, "password", "Indiquez le mot de passe donné pour Scout."),
        (
            "mes.alertes",
            PASSWORD,
            False,
            "address",
            "Cette adresse n'est pas complète. Exemple : mes-alertes@gmail.com",
        ),
        (
            "mes.alertes@outlook.fr",
            PASSWORD,
            False,
            "address",
            "Outlook et Hotmail ne laissent plus un programme lire une boîte avec un mot de passe."
            " Créez une adresse Gmail gratuite, réservée à vos alertes.",
        ),
        (BOX.address, PASSWORD, True, "password", LOCKED),
    ],
    ids=["no address", "no password", "half an address", "Outlook", "the keychain"],
)
def test_what_is_refused_stays_in_the_form(
    page, store, given, address, password, locked, field, message
):
    given["vault"].locked = VaultError(LOCKED) if locked else None
    with opened(page, store):
        page.click(".opener button")
        fill_in(page, address, password)
        page.press("Enter")
        wait_until_said(page, f"#mail-{field}-error", message)
        about = f"[{FOCUS}.id, {FOCUS}.ariaInvalid, {FOCUS}.getAttribute('aria-describedby')]"
        name = f"mail-{field}"
        assert page.run(about) == [name, "true", f"{name}-hint {name}-error"]
        # Enter was pressed in the field of the password: there, the focus has nothing read.
        assert (message in said(page, ALOUD)) is (field == "password")
        assert page.run(VALUES) == [address, password, ""]
        assert store.mailbox.state() is None
        page.write("a")
        assert not is_shown(page, ".error"), "it goes as soon as one types"
        assert message not in said(page, ALOUD)


@pytest.mark.parametrize("last", [OWN, BOX], ids=["it is given", "another mailbox"])
def test_the_server_is_only_asked_for_when_scout_does_not_know_it(page, store, last):
    with opened(page, store):
        page.click(".opener button")
        assert "IMAP" not in page.text()
        fill_in(page, OWN.address)
        page.press("Enter")
        page.wait(f"{FOCUS}.id === 'mail-server'")
        assert said(page, "#mail-server-hint") == [
            "Scout ne connaît pas le serveur de cette boîte. Cherchez « IMAP » dans l'aide de votre"
            " messagerie, et indiquez son nom. Exemple : imap.exemple.fr"
        ]
        assert not is_shown(page, ".error"), "nobody had asked for it"
        page.press("Enter")
        wait_until_said(page, "#mail-server-error", "Indiquez ce serveur.")
        page.write("imap", at_once=True)
        page.press("Enter")
        wrong = "Ce serveur n'a pas la bonne forme. Exemple : imap.exemple.fr"
        wait_until_said(page, "#mail-server-error", wrong)
        page.write(".exemple.fr", at_once=True)
        assert page.run(VALUES) == [OWN.address, PASSWORD, OWN.server]
        if last is BOX:
            fill_in(page, BOX.address)
            assert not is_shown(page, "#mail-server")
        page.press("Enter")
        page.wait_for(TRYING, DOING)
        assert store.mailbox.state().mailbox == last


def test_the_password_is_nowhere_once_it_is_taken(page, store):
    with opened(page, store):
        page.click(".opener button")
        page.run("window.field = document.getElementById('mail-password')")
        assert page.run("[field.type, field.autocomplete]") == ["password", "off"]
        fill_in(page, BOX.address)
        page.press("Enter")
        page.wait_for(TRYING, DOING)
        everything = page.run(
            """[
                document.documentElement.outerHTML,
                location.href,
                JSON.stringify([{ ...localStorage }, { ...sessionStorage }]),
                ...performance.getEntriesByType("resource").map((one) => one.name),
            ].join(" ")"""
        )
        assert "/api/mailbox" in everything
        assert not [piece for piece in PASSWORD.split() if piece in everything]
        assert page.run("field.value") == ""


def test_two_clicks_connect_the_mailbox_once(page, store):
    with opened(page, store, before=HELD):
        page.click(".opener button")
        fill_in(page, BOX.address)
        page.run("window.hold = 'PUT /api/mailbox'; window.asked = []")
        page.click("[type=submit]", times=2)
        page.wait("window.release")
        assert page.run("asked.filter((one) => one === '/api/mailbox').length") == 1
        page.run("release()")
        page.wait_for(TRYING, DOING)
        after = "asked.slice(asked.indexOf('/api/mailbox') + 1)"
        assert "/api/status" in page.run(after), "the top bar follows at once"


def test_the_demonstration_takes_no_mailbox(page, store, given):
    given["demo"] = str
    with opened(page, store):
        page.click(".opener button")
        fill_in(page, BOX.address)
        page.press("Enter")
        page.wait_for("Ceci est une démonstration : Scout n'y lit aucune boîte.", "[role=alert]")
        assert page.run(VALUES) == [BOX.address, PASSWORD, ""]


def test_a_stopped_scout_says_when_it_will_read_the_mailbox(page, store, given):
    runs = [True]
    given["loop_is_running"] = lambda: bool(runs)
    with opened(page, store):
        runs.clear()
        page.click(".opener button")
        fill_in(page, BOX.address)
        page.press("Enter")
        stopped = "Scout est arrêté. Il ouvrira cette boîte dès que vous le relancerez."
        wait_until_said(page, DOING, stopped)
        assert stopped in said(page, ALOUD), "the form has gone without a word"
        assert store.controls.waiting() == []
        runs.append(True)
        turn_until_said(page, DOING, LATER)
        runs.clear()
        turn_until_said(page, DOING, stopped)


def test_a_scout_that_stops_during_a_try_says_so(page, store, given):
    runs = [True]
    given["loop_is_running"] = lambda: bool(runs)
    with opened(page, store):
        connect(page)
        runs.clear()
        stopped = "Scout est arrêté. Il ouvrira cette boîte dès que vous le relancerez."
        turn_until_said(page, DOING, stopped)


def test_a_mute_scout_promises_nothing(page, store):
    now = LoopSnapshot(status=LoopStatus.RUNNING, started_at=START, heartbeat_at=START)
    store.mailbox.connect(BOX, START)
    with opened(page, store):
        assert said(page, DOING) == [LATER]
        store.loop.save(replace(now, heartbeat_at=START - timedelta(hours=1)))
        turn_until_said(
            page,
            DOING,
            "Pas encore lue. Scout ne donne plus de nouvelles : la page « État » vous dira quoi"
            " faire.",
        )
        assert page.run(f"document.querySelector('{DOING} a').pathname") == "/etat"
        store.loop.save(now)
        turn_until_said(page, DOING, LATER)


WAITS = LoopSnapshot(
    status=LoopStatus.PAUSED,
    started_at=START,
    heartbeat_at=START,
    pause_reason=PauseReason.USER,
)


def test_a_paused_scout_reads_the_mailbox_later_and_tries_it_at_once(page, store):
    store.loop.save(WAITS)
    paused = "Scout est en pause. Il ouvrira cette boîte dès qu'il reprendra."
    store.mailbox.connect(BOX, START)
    with opened(page, store):
        wait_until_said(page, DOING, paused)
        store.mailbox.disconnect()
        page.go(page.run("location.href"))
        page.wait(NOW)
        connect(page)
        answer(store, ANSWER)
        wait_until_said(page, DOING, ANSWER)
        at_work(store)
        turn_until_said(page, DOING, ANSWER)


@pytest.mark.parametrize("problem", [SILENCE, f"{SILENCE} {AGAIN}"])
def test_a_scout_that_does_nothing_does_not_say_that_it_tries_again(page, store, given, problem):
    runs = [True]
    given["loop_is_running"] = lambda: bool(runs)
    store.mailbox.connect(BOX, START)
    store.mailbox.failed(BOX, MailboxStatus.UNREACHABLE, problem, START)
    with opened(page, store):
        assert said(page, DOING) == [f"{SILENCE} {AGAIN}"]
        store.loop.save(WAITS)
        waits = f"{SILENCE} Scout est en pause : il réessaiera dès qu'il reprendra."
        turn_until_said(page, DOING, waits)
        store.loop.save(replace(WAITS, heartbeat_at=START - timedelta(hours=1)))
        mute = "Scout ne donne plus de nouvelles : la page « État » vous dira quoi faire."
        turn_until_said(page, DOING, f"{SILENCE} {mute}")
        runs.clear()
        stopped = f"{SILENCE} Scout est arrêté : il réessaiera dès que vous le relancerez."
        turn_until_said(page, DOING, stopped)
        runs.append(True)
        at_work(store)
        turn_until_said(page, DOING, f"{SILENCE} {AGAIN}")


def test_a_first_reading_says_how_far_it_is(page, store):
    """The mailbox of someone who has had alerts for a month takes several passes."""
    store.mailbox.connect(BOX, START)
    at_work(store, TaskName.MAILBOX)
    with opened(page, store):
        first = "Scout lit cette boîte. La première fois, comptez quelques minutes."
        assert said(page, DOING) == [first]
        store.mailbox.saw(BOX, 1, 1, portal="pap", sent_at=START, found=1)
        at_work(store)
        partly = "Pas encore lue en entier. Scout lira la suite à son prochain passage."
        turn_until_said(page, DOING, partly)
        store.mailbox.answered(BOX, START)
        at_work(store, TaskName.MAILBOX)
        turn_until_said(page, DOING, "Lue [date].")


SOON = """{
    const waits = window.setTimeout;
    window.setTimeout = (action, delay, ...rest) =>
        waits(action, delay === 1000 ? 5 : delay, ...rest);
}"""
"""A second is soon over: the half minute that the page waits for the loop too."""


def test_a_try_may_take_long(page, store):
    with opened(page, store, before=SOON):
        connect(page)
        long = f"{TRYING} C'est plus long que d'habitude."
        wait_until_said(page, DOING, long)
        until(lambda: long in said(page, ALOUD), "it is only seen")
        page.run(f"window.once = document.querySelectorAll({ALOUD!r})")
        page.run("window.once = [...once].map((one) => one.firstChild)")
        page.run("window.asked = []")
        page.wait("asked.length > 60")  # the page waits for another half minute, and more
        assert page.run("once.every((one) => !one || one.isConnected)"), "it is said again"
        answer(store, ANSWER)
        wait_until_said(page, DOING, ANSWER)


CUT = """{
    const asks = window.fetch;
    let times = 0;
    window.fetch = (address, ...rest) =>
        address === "/api/controls/1" && (times += 1) < 3
            ? Promise.reject(new TypeError("cut")) : asks(address, ...rest);
}"""


def test_a_try_goes_on_when_the_dashboard_is_silent_for_a_while(page, store):
    with opened(page, store, before=SOON + CUT):
        connect(page)
        answer(store, ANSWER)
        wait_until_said(page, DOING, ANSWER)


def test_a_try_that_nobody_tells_of_is_left_to_the_next_pass(page, store):
    with opened(page, store, before=broken("/api/controls/1")):
        page.click(".opener button")
        fill_in(page, BOX.address)
        page.press("Enter")
        wait_until_said(page, DOING, LATER)
        until(lambda: LATER in said(page, ALOUD), "it is only seen")


SIGN = f"document.querySelector('{DOING} .sign').dataset.finding"


def test_a_try_that_breaks_is_asked_for_again(page, store):
    """Scout has not signed in: nothing is wrong with the mailbox, and nothing is known of it."""
    broke = f"{NOT_DONE} Réessayez dans quelques minutes."
    with opened(page, store, before=SOON):
        connect(page)
        assert not is_shown(page, f"{DOING} ~ div button")
        answer(store, broke)
        wait_until_said(page, DOING, broke)
        assert page.run(SIGN) == "trouble"
        page.tab_to("Réessayer")
        page.press("Enter")
        until(lambda: store.controls.waiting(), "nobody asks the loop")
        assert [one.kind for one in store.controls.waiting()] == [ControlKind.RUN_NOW]
        answer(store, "C'est noté.")
        page.wait_for("C'est noté.", ".say")
        assert said(page, DOING) == [LATER]
        assert not is_shown(page, f"{DOING} ~ div button")
        assert page.run(f"{FOCUS}.textContent") == "Grands sites", "its button has gone"
        store.mailbox.answered(BOX, START)
        turn_until_said(page, DOING, "Lue [date].")


# --- The big sites: a mailbox that can not be read --------------------------------


def test_a_password_that_is_refused_is_given_again(page, store, given):
    networks(store, "atlas")
    refusal = " ".join([REFUSAL] * 5)
    high = f"document.querySelector('{DOING}').offsetHeight"
    with opened(page, store):
        page.size(320)
        connect(page)
        store.mailbox.answered(BOX, START - timedelta(days=1))
        store.mailbox.failed(BOX, MailboxStatus.REFUSED, refusal, START)
        answer(store, refusal)
        wait_until_said(page, DOING, f"{refusal} {CANCELLED}")
        assert page.run(high) > 200
        assert page.text(TOP) == "Scout consulte 1 site, mais n'arrive pas à lire vos alertes."
        assert said(page, ".again .button") == [
            "Créer un mot de passe d'application dans un nouvel onglet",
            "Activer la validation en deux étapes dans un nouvel onglet",
            "Essayer ce mot de passe",
        ]
        assert is_shown(page, ".again a")
        assert page.run(VALUES) == [BOX.address, "", BOX.server]
        assert not is_shown(page, "#mail-server")
        page.tab_to("Nouveau mot de passe")
        page.write("un autre")
        page.press("Enter")
        page.wait_for(TRYING, DOING)
        assert given["vault"] == {BOX.address: "un autre"}
        assert not is_shown(page, ".again")
        assert page.run(high) < 100, "no room is kept for what was wrong"
        answer(store, ANSWER)
        wait_until_said(page, DOING, ANSWER)
        store.mailbox.answered(BOX, START)
        turn_until_said(page, DOING, "Lue [date].")


def test_another_mailbox_than_gmail_cancels_nothing(page, store):
    store.mailbox.connect(OWN, START)
    store.mailbox.answered(OWN, START)
    store.mailbox.failed(OWN, MailboxStatus.REFUSED, "Elle ne veut plus de Scout.", START)
    with opened(page, store):
        told = "Elle ne veut plus de Scout. Dernière lecture réussie [date]."
        assert said(page, DOING) == [told]


def test_a_new_password_is_typed_in_peace(page, store):
    store.mailbox.connect(BOX, START)
    store.mailbox.failed(BOX, MailboxStatus.REFUSED, REFUSAL, START)
    with opened(page, store, before=AHEAD):
        page.click("#mail-password")
        page.write("un aut")
        store.mailbox.saw(BOX, 1, 1, portal="pap", sent_at=START, found=2)
        page.run("window.ahead = 60_000")
        until(
            lambda: page.run(NOW) and "2 annonces lues." in said(page, SENT)[2],
            "the alert never comes",
        )
        page.write("re")
        assert page.run(VALUES) == [BOX.address, "un autre", BOX.server]


@pytest.mark.parametrize(
    ("problem", "told"),
    [(SILENCE, f"{SILENCE} {AGAIN}"), (f"{SILENCE} {AGAIN}", f"{SILENCE} {AGAIN}")],
    ids=["what comes next is added", "it is said once"],
)
def test_a_mailbox_that_was_never_reached_is_corrected(page, store, problem, told):
    store.mailbox.connect(OWN, START)
    store.mailbox.failed(OWN, MailboxStatus.UNREACHABLE, problem, START)
    with opened(page, store):
        assert said(page, DOING) == [told]
        page.tab_to("Corriger l'adresse ou le serveur")
        page.press("Enter")
        assert page.run(f"{FOCUS}.id") == "mail-address"
        assert page.run(VALUES) == [OWN.address, "", OWN.server]
        assert not is_shown(page, f"{DOING} ~ div button")
        assert not is_shown(page, ".again a"), "Google has nothing to do with it"
        page.tab_to("Mot de passe d'application")
        page.write(PASSWORD)
        page.tab_to("Serveur de réception (IMAP)")
        page.run(f"{FOCUS}.select()")
        page.write("mail.exemple.fr", at_once=True)
        page.press("Enter")
        page.wait_for(TRYING, DOING)
        assert store.mailbox.state().mailbox == replace(OWN, server="mail.exemple.fr")


def test_the_form_goes_when_there_is_nothing_left_to_correct(page, store):
    """Not under the fingers of someone who is typing."""
    store.mailbox.connect(OWN, START)
    store.mailbox.failed(OWN, MailboxStatus.UNREACHABLE, SILENCE, START)
    with opened(page, store, before=AHEAD + HEARD):
        page.click(f"{DOING} ~ div button")
        store.mailbox.answered(OWN, START)
        page.run("window.ahead = 60_000")
        hear(page)
        assert is_shown(page, "main form")
        page.run(f"{FOCUS}.blur()")
        page.run("window.ahead = 2 * 60_000")
        turn_until_said(page, DOING, "Lue [date].")
        assert not is_shown(page, "main form")


def test_a_form_that_is_open_asks_for_what_is_refused_since(page, store):
    """Its server answers at last, but not to this password."""
    asked_for = ".again :is(label[for=mail-password], .main)"
    store.mailbox.connect(OWN, START)
    store.mailbox.failed(OWN, MailboxStatus.UNREACHABLE, SILENCE, START)
    with opened(page, store, before=AHEAD):
        page.click(f"{DOING} ~ div button")
        assert said(page, asked_for) == ["Mot de passe d'application", "Brancher cette boîte"]
        page.click("#mail-password")
        page.write("un aut")
        store.mailbox.failed(OWN, MailboxStatus.REFUSED, REFUSAL, START)
        page.run("window.ahead = 60_000")
        turn_until_said(page, DOING, REFUSAL)
        assert said(page, asked_for) == ["Nouveau mot de passe", "Essayer ce mot de passe"]
        page.write("re")
        assert page.run(VALUES) == [OWN.address, "un autre", OWN.server]


def test_a_mailbox_that_was_read_once_has_nothing_to_correct(page, store):
    store.mailbox.connect(OWN, START)
    store.mailbox.answered(OWN, START)
    store.mailbox.failed(OWN, MailboxStatus.UNREACHABLE, SILENCE, START)
    with opened(page, store):
        assert said(page, DOING) == [f"{SILENCE} {AGAIN} Dernière lecture réussie [date]."]
        assert not is_shown(page, f"{DOING} ~ div button, main form")


# --- The big sites: what they have sent -------------------------------------------


def alerts(store: Store, mailbox: Mailbox) -> None:
    """Some of each kind. Scout has just read them."""
    saw = store.mailbox.saw
    saw(mailbox, 1, 1, portal="leboncoin", sent_at=START, found=3)
    saw(mailbox, 1, 2, portal="leboncoin", sent_at=START, found=1, unread=1)
    saw(mailbox, 1, 3, portal="seloger", sent_at=START, unread=2, cards=(Card(text="Maison"),))
    saw(mailbox, 1, 4, portal="pap", sent_at=START)
    saw(mailbox, 1, 5, portal="logic-immo", sent_at=START, found=1)
    store.mailbox.answered(mailbox, START)


MISSING = "Une alerte n'arrive pas ? Regardez dans les indésirables de cette boîte."
WHERE_THEY_ARE = "Ces annonces rejoignent les autres dans « Nouveautés », sauf celles"


def test_each_big_site_says_what_came_of_its_alerts(page, store):
    store.mailbox.connect(BOX, START)
    alerts(store, BOX)
    with opened(page, store):
        names = ["Leboncoin", "SeLoger", "PAP", "Bien'ici", "Logic-Immo"]
        assert said(page, f"{BIG} .sites .name") == names
        assert said(page, SENT) == [
            "4 annonces lues. Scout n'a pas su en lire une. 2 alertes en 30 jours, la dernière"
            " [date].",
            "Aucune annonce lue. Claude doit encore en lire une. Scout n'a pas su en lire 2."
            " 1 alerte en 30 jours, la dernière [date].",
            "1 message, mais aucune annonce. PAP attend peut-être que vous confirmiez l'alerte :"
            " ouvrez cette boîte.",
            "Aucune alerte reçue en 30 jours. Créer une alerte sur Bien'ici dans un nouvel onglet",
            "1 annonce lue. 1 alerte en 30 jours, la dernière [date].",
        ]
        signs = f"[...document.querySelectorAll('{BIG} .sites .sign')]"
        found = page.run(f"{signs}.map((one) => one.dataset.finding)")
        assert found == ["met", "unknown", "unknown", "unknown", "met"]
        link = f"document.querySelector('{BIG} .sites a')"
        about = page.run(f"[{link}.href, {link}.target, {link}.rel]")
        assert about == ["https://www.bienici.com/", "_blank", "noreferrer noopener"]
        assert MISSING in page.text(BIG)
        assert WHERE_THEY_ARE in page.text(BIG)
        store.mailbox.saw(BOX, 1, 6, portal="bienici", sent_at=START, found=1)
    with opened(page, store):
        assert MISSING not in page.text(BIG), "each of the four has written"
        assert "créez une alerte vers cette adresse" not in page.text(BIG)


def test_where_the_listings_are_is_only_said_when_there_are_some(page, store):
    store.mailbox.connect(BOX, START)
    store.mailbox.saw(BOX, 1, 1, portal="pap", sent_at=START, unread=1)
    store.mailbox.answered(BOX, START)
    with opened(page, store):
        assert MISSING in page.text(BIG)
        assert WHERE_THEY_ARE not in page.text(BIG)


def test_what_the_mailbox_never_gave_is_told(page, store):
    """It may be an alert, and nobody knows of which site."""
    store.mailbox.connect(BOX, START)
    store.mailbox.answered(BOX, START)
    with opened(page, store, before=AHEAD):
        assert said(page, DOING) == ["Lue [date]."]
        assert not is_shown(page, ".mail .lost")
        for uid in (1, 2):
            store.mailbox.saw(BOX, 1, uid, portal=NOBODY, sent_at=START, unread=1)
        page.run("window.ahead = 60_000")
        turn_until_said(
            page,
            ".mail .lost",
            "Scout n'a pas réussi à ouvrir 2 messages de ces 30 derniers jours. Une alerte s'y"
            " trouve peut-être : regardez dans cette boîte.",
        )
        assert is_shown(page, ".mail .lost")
        assert said(page, DOING) == ["Lue [date]."]


def test_what_one_mailbox_has_received_is_not_said_of_the_next(page, store):
    store.mailbox.connect(OWN, START)
    alerts(store, OWN)
    store.mailbox.failed(OWN, MailboxStatus.REFUSED, REFUSAL, START)
    with opened(page, store):
        assert "annonces lues" in page.text(f"{BIG} .sites")
        fill_in(page, BOX.address)
        page.press("Enter")
        page.wait_for(TRYING, DOING)
        assert said(page, SENT) == [
            f"Créer une alerte sur {name} dans un nouvel onglet"
            for name in ("Leboncoin", "SeLoger", "PAP", "Bien'ici")
        ]


def test_before_it_is_read_nothing_is_said_to_be_missing(page, store):
    store.mailbox.connect(BOX, START)
    with opened(page, store):
        assert said(page, DOING) == [LATER]
        assert said(page, SENT) == [
            f"Créer une alerte sur {name} dans un nouvel onglet"
            for name in ("Leboncoin", "SeLoger", "PAP", "Bien'ici")
        ]
        assert "créez une alerte vers cette adresse" in page.text(BIG)
        assert MISSING not in page.text(BIG)


@pytest.mark.parametrize(
    ("mailbox", "atlas", "sentence"),
    [
        ("read", "fine", f"{FINE} Il lit aussi vos alertes."),
        ("new", "fine", f"{FINE} Il lira bientôt vos alertes."),
        ("refused", "fine", "Scout consulte 1 site, mais n'arrive pas à lire vos alertes."),
        (
            "unreachable",
            "in trouble",
            "Scout consulte 1 site, dont 1 pose problème en ce moment. Il n'arrive pas à lire vos"
            " alertes.",
        ),
        ("read", "off", "Tous les sites sont éteints. Scout lit seulement vos alertes."),
        ("refused", "off", "Tous les sites sont éteints. Scout n'arrive pas à lire vos alertes."),
        ("lost", "fine", FINE),
        ("lost", "off", "Tous les sites sont éteints."),
        (
            "read",
            "off, agencies to come",
            "Tous les réseaux sont éteints. Scout n'a pas encore découvert les agences locales. Il"
            " lit vos alertes.",
        ),
        (
            "read",
            "off, agencies lost",
            "Tous les réseaux sont éteints. Scout lit vos alertes.",
        ),
    ],
)
def test_the_top_counts_the_alerts_too(page, store, mailbox, atlas, sentence):
    networks(store, "atlas")
    store.mailbox.connect(BOX, START)
    if mailbox in ("read", "unreachable"):
        store.mailbox.answered(BOX, START)
    if mailbox in ("refused", "unreachable"):
        store.mailbox.failed(BOX, MailboxStatus(mailbox), SILENCE, START)
    if atlas == "in trouble":
        fail(store, "atlas")
    if atlas.endswith("to come"):
        agencies(store, {"place": None})
    store.sources.enable("atlas", not atlas.startswith("off"))
    lost = ["/api/mailbox"] * (mailbox == "lost") + ["/api/agencies"] * atlas.endswith("lost")
    with opened(page, store, before=broken(*lost)):
        assert page.text(TOP) == sentence
        assert page.run(f"document.querySelector('{TOP} a')?.hash") == (
            None if mailbox == "lost" else "#grands-sites"
        )


def test_before_any_search_the_top_tells_of_the_alerts_too(page, store):
    [search] = store.searches.all()
    store.searches.delete(search.id)
    networks(store, "atlas", "boréal")
    store.mailbox.connect(BOX, START)
    store.mailbox.answered(BOX, START)
    with opened(page, store):
        ready = "2 sites prêts. Scout les consultera dès que votre recherche sera réglée."
        wait_until_said(page, TOP, f"{ready} Il lit déjà vos alertes.")


def test_with_alerts_the_last_site_turned_off_is_like_any_other(page, store):
    networks(store, "atlas")
    store.mailbox.connect(BOX, START)
    store.mailbox.answered(BOX, START)
    with opened(page, store):
        page.click("#site-atlas")
        page.wait_for("Scout ne consulte plus Atlas.", ".say")
        assert page.text(TOP) == "Tous les sites sont éteints. Scout lit seulement vos alertes."


def test_the_address_is_copied_as_it_is(page, store):
    """Its apostrophe is not curved, as those of the page are."""
    address = "l'alerte@exemple.fr"
    store.mailbox.connect(replace(OWN, address=address), START)
    with opened(page, store):
        page.run(
            "document.querySelector('main').prepend(window.paper = document.createElement('input'))"
        )
        page.tab_to("Copier l'adresse")
        page.press("Enter")
        page.wait_for("Adresse copiée.", ".say")
        assert page.run("String(getSelection())") == ""
        page.run("paper.focus()")
        page.ask("Input.dispatchKeyEvent", type="keyDown", key="v", commands=["paste"])
        assert page.run("paper.value") == address
        page.run("document.execCommand = () => false")
        page.click(".mail .tools button")
        page.wait_for("Votre navigateur ne l'a pas copiée. Elle est sélectionnée", ".say")
        assert page.run("String(getSelection())") == address


# --- The big sites: to leave the mailbox, or take another one ---------------------


def test_a_mailbox_is_only_left_once_confirmed(page, store, given):
    networks(store, "atlas")
    with opened(page, store):
        connect(page)
        page.tab_to("Ne plus lire cette boîte")
        page.press("Enter")
        page.wait("document.querySelector('dialog[open]')")
        told = f"Scout oubliera cette adresse et son mot de passe. {STAY}"
        assert said(page, "#confirm-text") == [told]
        page.press("Enter")  # « Annuler »
        page.wait("!document.querySelector('dialog')")
        assert store.mailbox.state() is not None
        page.press("Enter")  # the keyboard has not moved
        page.wait("document.querySelector('dialog[open]')")
        page.tab_to("Ne plus la lire")
        page.press("Enter")
        page.wait_for(f"Scout ne lit plus cette boîte. {STAY}", ".say")
        assert store.mailbox.state() is None
        assert given["vault"] == {}
        assert page.run(f"{FOCUS}.textContent") == "Grands sites"
        assert page.text(TOP) == FINE
        assert is_shown(page, ".opener button")
        assert not is_shown(page, ".mail, .steps")


@pytest.mark.parametrize("width", [600, 320])
def test_a_double_click_does_not_answer_the_question_that_it_asks(page, store, width):
    """In a narrow window, the answer opens right under the pointer."""
    networks(store, "atlas", "boréal", "comète", "dune")
    store.mailbox.connect(BOX, START)
    sure = "document.querySelector('dialog[open] .danger')"
    with opened(page, store):
        page.size(width, 700)
        x, y = page.run(
            """(() => {
                const leave = document.querySelector(".mail .tools > :last-child");
                leave.scrollIntoView({ block: "center" });
                const { left, bottom } = leave.getBoundingClientRect();
                return [left + 40, bottom - 5];
            })()"""
        )
        page.click_at(x, y, times=2)
        assert page.run(f"{sure}?.matches(':hover')")
        page.click_at(x, y)
        assert page.run(f"{sure} === null")
        until(lambda: store.mailbox.state() is None, "a plain click answers nothing")


def test_nothing_that_was_typed_stays_behind_a_mailbox_that_is_left(page, store):
    """Out of sight, it would also keep the next one from being shown."""
    store.mailbox.connect(BOX, START)
    store.mailbox.failed(BOX, MailboxStatus.REFUSED, REFUSAL, START)
    with opened(page, store, before=AHEAD):
        page.click("#mail-password")
        page.write("qrst")
        page.click(".mail .tools > :last-child")
        page.wait("document.querySelector('dialog[open]')")
        page.click("dialog .danger")
        page.wait_for(f"Scout ne lit plus cette boîte. {STAY}", ".say")
        assert page.run(VALUES) == ["", "", ""]
        store.mailbox.connect(OWN, START)  # in another tab
        page.run("window.ahead = 60_000")
        turn_until_said(page, ".address", OWN.address)


def not_forgotten(mailbox: str) -> str:
    return (
        f"Scout ne lit plus {mailbox}, mais n'a pas pu effacer son mot de passe du trousseau de"
        f" l'ordinateur. {LOCKED}"
    )


IS_BELOW = """(([words, close]) => close.top >= words.bottom && close.right < innerWidth)(
    [...document.querySelectorAll("[role=alert] :is(p, button)")]
        .map((one) => one.getBoundingClientRect()))"""
"""The button of a message is in sight, under its words."""


def keep(name: str) -> None:
    """A keychain that forgets nothing."""
    raise VaultError(LOCKED)


def test_a_password_that_is_not_forgotten_is_told(page, store, given):
    given["vault"].forget = keep
    store.mailbox.connect(BOX, START)
    with opened(page, store):
        page.size(320)
        page.click(".mail .tools > :last-child")
        page.wait("document.querySelector('dialog[open]')")
        page.click("dialog .danger")
        wait_until_said(page, "[role=alert] p", not_forgotten("cette boîte"))
        pill = "document.querySelector('[role=alert] p')"
        assert page.run(f"{pill}.scrollHeight <= {pill}.clientHeight"), "all of it is in sight"
        page.run("document.documentElement.style.fontSize = '200%'")
        above = "document.querySelector('[role=alert] .pill').getBoundingClientRect().top < 0"
        assert not page.run(above), "nobody could scroll to its first words"
        assert is_shown(page, ".opener button"), "the mailbox is gone all the same"
        page.click("[role=alert] button")
        assert page.run(f"{FOCUS}.textContent") == "Grands sites"


def test_a_mailbox_that_can_not_be_left_stays(page, store):
    store.mailbox.connect(BOX, START)
    with opened(page, store, before=broken()):
        page.run("window.broken = ['/api/mailbox']")
        page.click(".mail .tools > :last-child")
        page.wait("document.querySelector('dialog[open]')")
        page.click("dialog .danger")
        wait_until_said(page, "[role=alert] p", "En panne : /api/mailbox")
        assert said(page, DOING) == [LATER]


@pytest.mark.parametrize("is_known", [True, False], ids=["known", "from another tab"])
def test_another_mailbox_is_taken_although_the_first_is_not_forgotten(page, store, given, is_known):
    """The keychain only tells its passwords apart by their addresses."""
    given["vault"].forget = keep
    if is_known:
        store.mailbox.connect(OWN, START)
        store.mailbox.failed(OWN, MailboxStatus.REFUSED, REFUSAL, START)
    with opened(page, store):
        page.size(320)
        if not is_known:
            page.click(".opener button")
            store.mailbox.connect(OWN, START)
        fill_in(page, BOX.address)
        page.press("Enter")
        left = not_forgotten("l'ancienne boîte")
        wait_until_said(page, "[role=alert] p", f"{OWN.address} : {left}" if is_known else left)
        assert page.run(IS_BELOW), "an address does not push the button out"
        assert said(page, ".address") == [BOX.address]
        answer(store, ANSWER)
        wait_until_said(page, DOING, ANSWER)


# --- The big sites: while Scout works ---------------------------------------------


def test_a_mailbox_that_does_not_come_leaves_the_lists(page, store):
    networks(store, "atlas")
    store.mailbox.connect(BOX, START)
    with opened(page, store, before=broken("/api/mailbox")):
        assert said(page, PROBLEM) == ["En panne : /api/mailbox Réessayer"]
        assert said(page, ".sites .name") == ["Atlas"]
        assert not is_shown(page, ".opener, .mail, h1 + p + p"), "is there one? Nobody knows"
        page.click(f"{PROBLEM} button")
        page.wait(f"!{FOCUS}.ariaBusy && {FOCUS}.closest('.notice')")
        page.run("window.broken = []")
        page.press("Enter")
        page.wait_for(BOX.address, ".mail")
        assert said(page, PROBLEM) == []
        assert page.run(f"{FOCUS}.textContent") == "Grands sites"
        assert page.text(TOP) == f"{FINE} Il lira bientôt vos alertes."


def test_a_mailbox_that_does_not_come_is_asked_for_again(page, store):
    store.mailbox.connect(BOX, START)
    with opened(page, store, before=AHEAD + broken("/api/mailbox")):
        assert said(page, PROBLEM) == ["En panne : /api/mailbox Réessayer"]
        page.run("window.broken = []")
        page.run("window.ahead = 60_000")
        turn_until_said(page, ".address", BOX.address)
        assert said(page, PROBLEM) == []


HEARD = """{
    const hears = window.fetch;
    window.fetch = async (address, ...rest) => {
        const told = await hears(address, ...rest);
        if (address !== "/api/mailbox" || rest[0].method !== "GET") return told;
        const read = told.json.bind(told);
        told.json = () => read().finally(() => setTimeout(() => (window.heard = true)));
        return told;
    };
}"""
"""``heard``: the page has had an answer about the mailbox, and is done with it."""


def hear(page: Browser, first: str = "") -> None:
    """``first`` goes with it: an answer that came between the two would be forgotten."""
    page.run(f"window.heard = false; {first}")
    until(lambda: page.run(f"{NOW}; heard"), "it never asks for the mailbox")


@pytest.mark.parametrize("is_first", [False, True], ids=["each turn", "the first launch"])
def test_a_mailbox_that_fails_later_stays_as_it_was(page, store, is_first):
    store.mailbox.connect(BOX, START)
    with opened(page, store, before=broken() + HEARD):
        page.run("window.broken = ['/api/mailbox']")
        store.mailbox.answered(BOX, START)
        if is_first:  # the whole page is drawn again
            networks(store, "atlas")
            a_pass(store)
        hear(page)
        if is_first:
            page.wait_for("Atlas", ".sites .name")
        assert said(page, DOING) == [LATER]
        assert said(page, PROBLEM) == []
        page.run("window.broken = []")
        turn_until_said(page, DOING, "Lue [date].")


def test_a_mailbox_that_was_read_is_asked_for_once_a_minute(page, store):
    store.mailbox.connect(BOX, START)
    with opened(page, store, before=AHEAD):
        assert "/api/mailbox" in asked_at_the_next_turn(page), "Scout is about to read it"
        store.mailbox.answered(BOX, START)
        turn_until_said(page, DOING, "Lue [date].")
        assert "/api/mailbox" not in asked_at_the_next_turn(page)
        store.mailbox.failed(BOX, MailboxStatus.REFUSED, REFUSAL, START)
        page.run("window.ahead = 60_000")
        turn_until_said(page, DOING, f"{REFUSAL} {CANCELLED}")
        assert "/api/mailbox" not in asked_at_the_next_turn(page), "not before another minute"


@pytest.mark.parametrize("what", ["mailbox", "agencies", "services"])
def test_a_slow_answer_is_waited_for_and_pushes_nothing_back(page, store, what):
    """On a slow computer, the page asked again before it was answered, and then counted its
    minute from the last answer to come: what was new waited for one more."""
    networks(store, "atlas")
    agencies(store, {"pont": CLOSED})
    store.mailbox.connect(OWN, START)
    store.mailbox.answered(OWN, START)
    with opened(page, store, before=AHEAD + HELD):
        page.run(f"window.hold = 'GET /api/{what}'; window.ahead = 60_000")
        until(lambda: page.run(f"{NOW}; Boolean(window.release)"), "it never asks")
        assert f"/api/{what}" not in asked_at_the_next_turn(page), "its answer is on its way"
        # Not ``asked_at_the_next_turn``: it forgets a question that comes just before it looks.
        page.run("window.hold = null; window.ahead = 120_000; window.asked = []; window.release()")
        again = f"{NOW}; asked.includes('/api/{what}')"
        until(lambda: page.run(again), "a late answer has pushed the next question back")


def test_nobody_is_interrupted_while_typing(page, store):
    """A mailbox is connected meanwhile, in another tab."""
    with opened(page, store, before=AHEAD + HEARD):
        page.click(".opener button")
        page.click("#mail-address")
        store.mailbox.connect(BOX, START)

        def is_left_alone(minute: int) -> bool:
            hear(page, f"window.ahead = {minute} * 60_000")
            return is_shown(page, "main form") and not is_shown(page, ".mail")

        assert is_left_alone(1), "one is about to type"
        page.write("mes.alertes")
        page.run(f"{FOCUS}.blur()")
        assert is_left_alone(2), "one has gone to the page of Google"
        page.run("document.getElementById('mail-address').value = ''")
        page.click("#mail-password")
        page.write("qrst")
        page.run(f"{FOCUS}.blur()")
        assert is_left_alone(3)
        page.run("document.getElementById('mail-password').value = ''")
        page.run("window.ahead = 4 * 60_000")
        turn_until_said(page, ".address", BOX.address)


@pytest.mark.parametrize("place", ["#mail-address", ".steps a"])
def test_the_first_launch_leaves_the_steps_alone(page, store, place):
    with opened(page, store):
        page.wait_for("Aucun site pour l'instant")
        page.click(".opener button")
        page.click("#mail-address")
        page.write("mes.al")
        page.run(f"document.querySelector({place!r}).focus()")
        networks(store, "atlas")
        a_pass(store)
        page.run(NOW)
        page.wait_for(FINE)
        assert page.run(f"{FOCUS}.matches({place!r})")
        assert page.run(VALUES)[0] == "mes.al"


@pytest.mark.parametrize("place", [".opener button", ".steps a", ".steps h3"])
def test_the_keyboard_goes_on_when_a_mailbox_comes_from_another_tab(page, store, place):
    with opened(page, store, before=AHEAD):
        if place != ".opener button":
            page.click(".opener button")
        page.run(f"document.querySelector({place!r}).focus()")
        store.mailbox.connect(BOX, START)
        page.run("window.ahead = 60_000")
        turn_until_said(page, ".address", BOX.address)
        assert page.run(f"{FOCUS}.textContent") == "Grands sites"


def test_the_keyboard_goes_on_when_the_mailbox_has_news(page, store):
    store.mailbox.connect(OWN, START)
    store.mailbox.failed(OWN, MailboxStatus.UNREACHABLE, SILENCE, START)
    with opened(page, store, before=AHEAD):
        page.tab_to("Créer une alerte sur PAP")
        store.mailbox.saw(OWN, 1, 1, portal="pap", sent_at=START, found=2)
        page.run("window.ahead = 60_000")
        turn_until_said(
            page, f"{BIG} li:nth-child(3) .words > span:first-child", "2 annonces lues."
        )
        assert page.run(f"{FOCUS}.querySelector('.name').textContent") == "PAP"
        page.run(f"document.querySelector('{DOING} ~ div button').focus()")
        store.mailbox.answered(OWN, START)
        page.run("window.ahead = 120_000")
        turn_until_said(page, DOING, "Lue [date].")
        assert page.run(f"{FOCUS}.textContent") == "Grands sites", "its button has gone"


def test_only_what_is_new_of_the_mailbox_is_written(page, store):
    networks(store, "atlas")
    store.mailbox.connect(BOX, START)
    store.mailbox.saw(BOX, 1, 1, portal="leboncoin", sent_at=START, found=3)
    with opened(page, store, before=HEARD):
        page.run(WATCHED)
        hear(page)
        assert page.run("written") == []
        store.mailbox.saw(BOX, 1, 2, portal="pap", sent_at=START, found=1)
        page.run(NOW)
        page.wait_for("1 annonce lue.", BIG)
        assert {text.split("\n")[0] for text in page.run("written")} == {"PAP"}


@pytest.mark.parametrize("is_first", [False, True], ids=["each minute", "the first launch"])
def test_an_older_answer_does_not_undo_a_mailbox(page, store, is_first):
    with opened(page, store, before=AHEAD + HEARD + HELD):
        page.run("window.hold = 'GET /api/mailbox'")
        if is_first:  # the whole page is drawn again
            networks(store, "atlas")
            a_pass(store)
        else:
            page.run("window.ahead = 60_000")
        page.run(NOW)
        page.wait("window.release")
        page.run("window.hold = null; window.heard = false")
        connect(page)
        page.wait("heard")  # it asks again at once
        page.run("window.heard = false; release()")
        page.wait("heard")
        assert said(page, ".address") == [BOX.address]
        assert is_shown(page, ".mail")


def test_the_end_of_a_try_does_not_bring_a_mailbox_back(page, store):
    """It was left while the page asked how it is doing."""
    with opened(page, store, before=HEARD + HELD):
        connect(page)
        [asked] = store.controls.waiting()
        page.run(f"window.hold = 'GET /api/controls/{asked.id}'")
        answer(store, ANSWER)
        page.wait("window.release")
        page.run("window.answers = release; window.release = null")
        page.run("window.hold = 'GET /api/mailbox'; answers()")
        page.wait("window.release")
        page.run("window.hold = null")
        page.click(".mail .tools > :last-child")
        page.wait("document.querySelector('dialog[open]')")
        page.click("dialog .danger")
        page.wait_for(f"Scout ne lit plus cette boîte. {STAY}", ".say")
        page.run("window.heard = false; release()")
        page.wait("heard")
        assert not is_shown(page, ".mail")


@pytest.mark.parametrize(
    ("held", "is_pointed"),
    [("a[href='/ajouter']", True), ("#mail-password", False)],
    ids=["the pointer", "the keyboard"],
)
def test_nothing_moves_when_the_mailbox_has_news(page, store, held, is_pointed):
    networks(store, "atlas")
    store.mailbox.connect(BOX, START)
    store.mailbox.failed(BOX, MailboxStatus.REFUSED, REFUSAL, START)
    with opened(page, store, before=AHEAD):
        page.size(700, 1000)
        page.run("document.documentElement.style.overflowAnchor = 'none'")
        page.run(f"window.held = document.querySelector({held!r})")
        page.run("held.focus(); held.scrollIntoView({ block: 'center' })")
        place = "held.getBoundingClientRect()"
        x, y = page.run(f"(({{ left, top }}) => [left + 5, top + 5])({place})")
        if not is_pointed:
            x, y = 5, 5  # the top bar
        page.ask("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        page.wait(f"held.matches(':hover') === {json.dumps(is_pointed)}")
        top, scrolled = page.run(f"[{place}.top, scrollY]")
        long = " ".join([REFUSAL] * 12)
        store.mailbox.failed(BOX, MailboxStatus.REFUSED, long, START)
        page.run("window.ahead = 60_000")
        turn_until_said(page, DOING, long)
        page.run("new Promise((go) => requestAnimationFrame(() => requestAnimationFrame(go)))")
        after, scrolled_after = page.run(f"[{place}.top, scrollY]")
        assert scrolled_after > scrolled + 50, "what is wrong takes more room"
        assert abs(after - top) <= 1


# --- The big sites: whatever is written there -------------------------------------


def test_a_mailbox_can_not_slip_code_into_the_page(page, store):
    trap = Mailbox(address=HOSTILE, server=HOSTILE)
    store.mailbox.connect(trap, START)
    store.mailbox.failed(trap, MailboxStatus.UNREACHABLE, HOSTILE, START)
    with opened(page, store):
        assert said(page, ".address") == [HOSTILE]
        assert said(page, DOING) == [f"{HOSTILE} {AGAIN}"]
        page.click(f"{DOING} ~ div button")
        assert page.run(VALUES) == [HOSTILE, "", HOSTILE]
        fill_in(page, BOX.address)
        page.press("Enter")
        page.wait_for(TRYING, DOING)
        answer(store, HOSTILE)
        wait_until_said(page, DOING, HOSTILE)
        assert page.run("document.querySelectorAll('main script, main img').length") == 0
        assert page.run("document.title") == "Sources · Scout"
        assert page.said == []


def test_the_big_sites_are_never_too_wide(page, store):
    long = Mailbox(address=f"{'a' * 64}@{'b' * 60}.example", server=f"{'c' * 60}.example")
    networks(store, "atlas")
    with opened(page, store):
        page.click(".opener button")
        fill_in(page, long.address)
        page.press("Enter")
        page.wait(f"{FOCUS}.id === 'mail-server'")
        page.press("Enter")
        wait_until_said(page, "#mail-server-error", "Indiquez ce serveur.")
        assert set(beyond(page).values()) == {0}, beyond(page)
        page.leave()
    store.mailbox.connect(long, START)
    alerts(store, long)
    store.mailbox.failed(long, MailboxStatus.REFUSED, f"{REFUSAL} {'x' * 127}", START)
    with opened(page, store):
        assert said(page, ".address") == [long.address]
        assert set(beyond(page).values()) == {0}, beyond(page)


# --- The public services ----------------------------------------------------------------------

SERVICES = ".services .state"
NONE_YET = "Scout les ajoutera la prochaine fois qu'il sera lancé : ils apparaîtront ici."
SILENT_SERVICE = "Ce service ne répond pas. Scout réessaiera tout seul."


def public_services(store: Store) -> None:
    """With the one network: all of them are told at once, at each launch."""
    atlas, *public = [
        SourceInfo(key=key, label=key, home=f"https://{key}.example/", kinds=frozenset())
        for key in ("atlas", *Service)
    ]
    store.sources.register([atlas], services=public)


def test_before_the_first_launch_the_services_are_to_come(page, store):
    networks(store, "atlas")
    with opened(page, store):
        assert said(page, "section:nth-of-type(3) p:not([hidden])")[1:] == [NONE_YET]


def test_each_service_says_what_it_is_for_and_what_it_sees(page, store):
    public_services(store)
    with opened(page, store):
        assert said(page, ".services .name") == ["Trajets", "Ventes passées", "Risques"]
        assert said(page, SERVICES) == ["Pas encore interrogé."] * 3
        assert "L'IGN voit ces adresses, sans leur nom" in said(page, ".services .about")[0]
        page.click("#service-trips")
        wait_until_said(
            page,
            SERVICES,
            "Éteint : Scout ne lui demande plus rien. Ce que Scout savait déjà reste.",
            "Pas encore interrogé.",
            "Pas encore interrogé.",
        )
        assert store.sources.services()[Service.TRIPS].enabled is False
        page.click("#service-trips")
        until(lambda: store.sources.services()[Service.TRIPS].enabled, "never turned on again")


@pytest.mark.parametrize(
    ("loop", "told"),
    [
        (LoopStatus.RUNNING, SILENT_SERVICE),
        (
            LoopStatus.STOPPED,
            "Ce service ne répond pas. Scout est arrêté : il réessaiera dès que vous le"
            " relancerez.",
        ),
        (
            LoopStatus.PAUSED,
            "Ce service ne répond pas. Scout est en pause : il réessaiera dès qu'il reprendra.",
        ),
    ],
)
def test_a_service_in_trouble_promises_nothing_that_scout_can_not_do(
    page, store, given, loop, told
):
    public_services(store)
    store.sources.failed(Service.RISKS, START, SourceStatus.UNREACHABLE, SILENT_SERVICE)
    given["loop_is_running"] = lambda: loop is not LoopStatus.STOPPED
    why = PauseReason.USER if loop is LoopStatus.PAUSED else None
    store.loop.save(replace(WAITS, status=loop, pause_reason=why))
    with opened(page, store):
        turn_until_said(page, "#service-risks-state", told)
