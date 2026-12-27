"""The page « Sources » in a real browser: the networks, then the local agencies."""

import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise, product

import pytest

from scout.core.agency import Agency, Look, Standing
from scout.core.listing import Kind
from scout.core.scope import Scope
from scout.core.state import (
    LoopStatus,
    PauseReason,
    RequestPurpose,
    RunOutcome,
    RunReport,
    SourceInfo,
    SourceStatus,
    Texts,
)
from scout.store import Store
from tests.browser import Browser, plain
from tests.dashboard.pages import at_work, served, until
from tests.fakes import START, a_listing, a_search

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


@contextmanager
def opened(page: Browser, store: Store, before: str = "") -> Iterator[None]:
    """« Sources » on this database, once the page knows how Scout is doing.

    ``before``: what the page runs before anything else.
    """
    source = REMEMBERED + before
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
        if (isHeld) await new Promise((go) => (window.release = go));
        return told;
    };
"""
"""The answer to one question waits for ``release``."""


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
    window.fetch = async (address, ...rest) => {
        if (silent.includes(address)) return new Promise(() => {});
        const told = await hears(address, ...rest);
        window.hasCome ||= address === "/api/sources";
        return told;
    };
    window.setTimeout = (action, delay, ...rest) => {
        const soon = () => (window.hasCome ? waits(action, 500, ...rest) : waits(soon, 50));
        return delay === 10_000 ? soon() : waits(action, delay, ...rest);
    };
"""
"""The agencies never come. Ten seconds are soon over, once the networks are there."""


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

    def beyond() -> dict[tuple[int, str], int]:
        """By how much the page sticks out, at each width."""
        found = {}
        for width, letters in product((320, 768, 1280), ("", 'Verdana, "DejaVu Sans"')):
            page.size(width)
            page.run(f"document.documentElement.style.fontFamily = {letters!r}")
            page.wait(f"innerWidth === {width}")
            found[width, letters] = page.run(
                "document.documentElement.scrollWidth - document.documentElement.clientWidth"
            )
        return found

    with opened(page, store):
        page.run("for (const one of document.querySelectorAll('main details')) one.open = true")
        page.wait("document.querySelectorAll('.groups li').length === 18")
        page.run("for (const one of document.querySelectorAll('.sites details')) one.open = true")
        page.wait("document.querySelectorAll('.sites details h4').length >= 2")
        page.wait("document.querySelectorAll('.sites table').length === 2")
        assert set(beyond().values()) == {0}, beyond()
        look_for(page, "a")
        page.wait(f"document.querySelectorAll('{FOUND} li').length === 18")
        assert set(beyond().values()) == {0}, beyond()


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
        unfold(page, "read")
        page.click(f"{the_switch('quai.example')} ~ details > summary")
        page.wait("document.querySelectorAll('.sites details .stack p').length >= 4")
        assert go_down()
        look_for(page, "quai")
        wait_until_said(page, f"{FOUND} [role=status]", "1 agence trouvée.")
        assert go_down()
