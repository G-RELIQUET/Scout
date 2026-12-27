"""What the user sends: taken as it comes, or refused at once with a reason."""

import hashlib
import hmac
from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from scout.core.agency import Agency, Look, Standing
from scout.core.capture import CaptureStatus
from scout.core.listing import Channel
from scout.core.scope import Scope
from scout.core.state import LoopSnapshot, LoopStatus
from scout.dashboard.api import install
from scout.store.captures import MOST_WAITING
from tests.fakes import START, a_listing

MINUTE = timedelta(minutes=1)
WORDS = "Maison de 120 m² avec jardin à Rezeville, au prix de 250 000 €. Trois chambres."
PORTAL = "https://www.leboncoin.fr/ad/ventes_immobilieres/2900000001"


def paste(client, text=WORDS, **more):
    return client.post("/api/captures", json={"text": text} | more)


@pytest.fixture
def send(client, store, clock):
    """The page on the screen, as if ``Gate`` had recognised the browser number 1."""
    store.browsers.pair("Chrome sur Mac", "extension", "token", clock.now())

    async def recognised(scope, receive, send) -> None:
        scope.setdefault("state", {})["browser"] = 1
        await client.app(scope, receive, send)

    extension = TestClient(recognised)

    def one(url: str = PORTAL, html: str = "<h1>Maison</h1>", **more):
        return extension.post("/api/pages", json={"url": url, "html": html} | more)

    return one


# --- A text pasted by hand -------------------------------------------------------------


def test_a_text_waits_for_the_loop(client, store):
    answer = paste(client, f"  {WORDS}\n")
    assert answer.status_code == 202
    (kept,) = store.captures.waiting(9, for_claude=False)
    assert (kept.id, kept.channel, kept.content) == (answer.json()["id"], Channel.PASTE, WORDS)
    assert kept.url is None


def test_the_address_of_a_text_is_kept_without_what_follows_the_user(client, store):
    paste(client, url=f"{PORTAL}?utm_source=mail#photos")
    (kept,) = store.captures.waiting(9, for_claude=False)
    assert kept.url == PORTAL


@pytest.mark.parametrize("url", ["leboncoin", "www.agence.example/12", "http://127.0.0.1/", "a b"])
def test_an_address_that_leads_nowhere_is_said_to_the_user(client, store, url):
    answer = paste(client, url=url)
    assert answer.status_code == 422
    assert "barre d'adresse" in answer.json()["message"]
    assert store.captures.latest(9) == []


@pytest.mark.parametrize(
    ("text", "words"),
    [("", "toute l'annonce"), ("Maison à vendre", "toute l'annonce"), ("a " * 10_001, "trop long")],
)
def test_what_can_not_be_one_listing_is_refused(client, store, text, words):
    answer = paste(client, text)
    assert answer.status_code == 422
    assert words in answer.json()["message"]
    assert store.captures.latest(9) == []


# --- The page on the screen ------------------------------------------------------------


def test_a_page_waits_for_the_loop_and_its_browser_is_remembered(send, store, clock):
    clock.computer_sleeps(MINUTE)
    answer = send(title="Maison à Rezeville", html="<h1>Maison</h1> 06 12 34 56 78")
    assert answer.status_code == 202
    assert "« Ajouter une annonce » dira ce qu'elle devient" in answer.json()["message"]
    (kept,) = store.captures.waiting(9, for_claude=False)
    assert (kept.channel, kept.url) == (Channel.EXTENSION, PORTAL)
    assert kept.title == "Maison à Rezeville"
    assert "12 34" not in kept.content, "no phone number is ever kept"
    assert store.browsers.all()[0].last_sent_at == START + MINUTE


@pytest.mark.parametrize(
    "url", ["chrome://extensions", "file:///Users/moi/annonce.html", "http://192.168.1.12/", "x"]
)
def test_only_the_page_of_a_site_can_be_sent(send, store, url):
    answer = send(url)
    assert answer.status_code == 422
    assert "site public" in answer.json()["message"]
    assert store.captures.latest(9) == []


def test_a_page_that_nobody_has_recognised_is_not_taken(client, store):
    """Were the door left open, this one would not be."""
    browser = TestClient(client.app, raise_server_exceptions=False)
    assert browser.post("/api/pages", json={"url": PORTAL, "html": "x"}).status_code == 500
    assert store.captures.latest(9) == []


def test_a_site_whose_conditions_forbid_a_copy_is_refused_at_once(client, send, store):
    url = "https://www.laforet.com/annonce/12"
    for answer in (send(url), paste(client, url=url)):
        assert answer.status_code == 409
        assert "interdisent de copier" in answer.json()["message"]
    assert store.captures.latest(9) == []


@pytest.mark.parametrize(("clause", "status"), [("Toute copie est interdite.", 409), (None, 202)])
def test_an_agency_that_forbids_it_is_refused_too(client, send, store, clock, clause, status):
    """One whose notice Scout has not found forbids nothing to its visitors."""
    site = "agence.example"
    one = Agency(site=site, name="Agence", home=f"https://{site}/", offices=((47.2, -1.5),))
    store.agencies.follow([one], Scope())
    store.agencies.looked(site, Look(standing=Standing.CONDITIONS, clause=clause), clock.now())
    url = f"https://www.{site}/annonces/12"
    assert [send(url).status_code, paste(client, url=url).status_code] == [status, status]
    assert len(store.captures.latest(9)) == (0 if clause else 2)


# --- When it will be read ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("runs", "status", "since", "words"),
    [
        (False, None, None, "Scout est arrêté : il la lira quand vous le relancerez."),
        (False, LoopStatus.PAUSED, START, "Scout est arrêté"),
        (True, None, None, "Scout la lit : une minute environ."),
        (True, LoopStatus.RUNNING, START, "Scout la lit : une minute environ."),
        (True, LoopStatus.PAUSED, START, "Scout est en pause : il la lira quand il reprendra."),
        (True, LoopStatus.STOPPED, START - 10 * MINUTE, "Scout la lit : une minute environ."),
        (True, LoopStatus.RUNNING, START - 10 * MINUTE, "Scout ne donne plus de nouvelles"),
        (True, LoopStatus.PAUSED, START - 10 * MINUTE, "Scout ne donne plus de nouvelles"),
    ],
)
def test_the_answer_says_when_it_will_be_read(client, store, outside, runs, status, since, words):
    outside.loop_runs = runs
    if status:
        store.loop.save(LoopSnapshot(status=status, started_at=START, heartbeat_at=since))
    assert words in paste(client).json()["message"]


def test_the_answer_says_why_claude_could_not_help(client, store, outside):
    """One in two needs Claude: « une minute environ » alone would be false."""
    outside.loop_runs, why = True, "Claude n'est pas connecté."
    basis = {"status": LoopStatus.RUNNING, "started_at": START, "heartbeat_at": START}
    store.loop.save(LoopSnapshot(**basis, brain_problem=why))
    message = paste(client).json()["message"]
    assert message.startswith(
        "Annonce reçue. Scout la lit : une minute environ. S'il n'y arrive pas"
    )
    assert message.endswith(why)


def test_nothing_more_is_taken_once_too_many_wait(client, store):
    for number in range(MOST_WAITING):
        store.captures.add(Channel.PASTE, f"{number} {WORDS}", START)
    answer = paste(client)
    assert answer.status_code == 503
    assert "attendent déjà" in answer.json()["message"]


# --- What came of it ---------------------------------------------------------------------


def test_the_last_ones_say_what_came_of_them(client, send, store):
    read, failed, waiting = (
        send(title="Page").json()["id"],
        paste(client).json()["id"],
        send("https://www.agence.example/12", title="Une maison").json()["id"],
    )
    home = store.listings.save(a_listing(options={"title": "Maison Rezeville"}), START).listing
    store.captures.became(read, home.id, START)
    store.captures.refuse(failed, "Scout n'a pas trouvé d'annonce dans ce texte.", START)
    store.captures.leave_to_claude(waiting, "Une maison", ())

    shown = client.get("/api/captures").json()
    assert [one["id"] for one in shown] == [waiting, failed, read]
    parts = ("site", "title", "status", "for_claude", "estate_id", "problem")
    assert [tuple(one[part] for part in parts) for one in shown] == [
        ("agence.example", "Une maison", CaptureStatus.WAITING, True, None, None),
        (
            None,
            "",
            CaptureStatus.FAILED,
            False,
            None,
            "Scout n'a pas trouvé d'annonce dans ce texte.",
        ),
        ("Leboncoin", "Maison Rezeville", CaptureStatus.READ, False, home.property_id, None),
    ]


# --- The browsers ----------------------------------------------------------------------------


ONE, OTHER = "une-extension-inventée", "une-autre-extension"


def wanted(name: str = "Chrome sur Mac", extension: str = ONE) -> dict[str, str]:
    return {"name": name, "extension": extension}


def test_a_paired_browser_is_given_a_token_that_is_never_said_again(client, store):
    answer = client.post("/api/browsers", json=wanted(" Chrome sur Mac "))
    assert answer.status_code == 201
    paired = answer.json()
    token = paired.pop("token")
    assert store.browsers.holds(token) == paired["id"]
    assert client.get("/api/browsers").json() == [paired]
    assert (paired["name"], paired["last_sent_at"]) == ("Chrome sur Mac", None)


def test_a_browser_paired_again_loses_its_first_token(client, store):
    first, other, second = (
        client.post("/api/browsers", json=wanted(extension=one)).json() for one in (ONE, OTHER, ONE)
    )
    ids = [one["id"] for one in client.get("/api/browsers").json()]
    assert ids == [other["id"], second["id"]]
    assert store.browsers.holds(first["token"]) is None


def test_each_token_is_new(client):
    tokens = {client.post("/api/browsers", json=wanted()).json()["token"] for _ in range(3)}
    assert len(tokens) == 3
    assert all(len(token) == 43 for token in tokens), "256 bits, in base 64"


def test_a_browser_sent_away_holds_nothing_more(client, store):
    paired = client.post("/api/browsers", json=wanted()).json()
    for _ in range(2):  # the second time, there is nothing to do
        assert client.delete(f"/api/browsers/{paired['id']}").status_code == 204
    assert store.browsers.holds(paired["token"]) is None
    assert client.get("/api/browsers").json() == []


@pytest.mark.parametrize("name", ["", "  ", "x" * 61])
def test_a_browser_has_a_name_that_can_be_shown(client, name):
    assert client.post("/api/browsers", json=wanted(name)).status_code == 422


def test_scout_shows_an_extension_that_it_gave_its_token(client, store):
    """Bound to where it listens: asked by another program, its answer is of no use there."""
    tokens = [
        client.post("/api/browsers", json=wanted(extension=one)).json()["token"]
        for one in (ONE, OTHER)
    ]
    answers = {
        place: client.post("/api/proofs", json={"asked": "0" * 36}, headers={"host": place}).json()
        for place in ("127.0.0.1:5757", "127.0.0.1:5758")
    }
    for place, answer in answers.items():
        keys = [hashlib.sha256(token.encode()).digest() for token in tokens]
        words = f"{place} {'0' * 36}".encode()
        assert answer == {"proofs": [hmac.digest(key, words, "sha256").hex() for key in keys]}
    assert answers["127.0.0.1:5757"] != answers["127.0.0.1:5758"]


@pytest.mark.parametrize("asked", ["", "0" * 15, "0" * 101, 12, None])
def test_what_is_asked_of_scout_is_long_enough_to_be_new(client, asked):
    assert client.post("/api/proofs", json={"asked": asked}).status_code == 422


def test_a_demonstration_pairs_no_browser(client, store):
    """Its data vanish at the end: the extension would send its pages to nobody."""
    app = FastAPI()
    install(app, replace(client.app.state.tools, demo=str))
    answer = TestClient(app).post("/api/browsers", json=wanted())
    assert answer.status_code == 409
    assert "démonstration" in answer.json()["message"]
    assert store.browsers.all() == []
