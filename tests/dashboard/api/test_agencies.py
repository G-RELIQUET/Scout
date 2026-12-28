"""The local agencies near the searches, as the page « Sources » gets them."""

import pytest

from scout.core.agency import Agency, Look, Standing
from scout.core.listing import Kind
from scout.core.scope import Scope
from scout.core.state import RequestPurpose, SourceInfo
from tests.fakes import START

CLAUSE = "Toute extraction, même partielle, est interdite."
CLOSED = Look(
    standing=Standing.CONDITIONS, notice="https://pont.example/mentions-legales", clause=CLAUSE
)


@pytest.fixture(autouse=True)
def near(store) -> None:
    """Three agencies: one that is read, one that forbids it, one that nobody has looked at."""
    names = {"quai": "Nantes", "pont": "Rezé", "place": None}
    store.agencies.follow(
        [
            Agency(
                site=f"{n}.example",
                name=n.title(),
                home=f"https://{n}.example/",
                offices=(),
                town=t,
            )
            for n, t in names.items()
        ],
        Scope(),
    )
    store.agencies.looked("quai.example", Look(standing=Standing.READ, reader="netty"), START)
    store.agencies.looked("pont.example", CLOSED, START)


def test_each_agency_says_whether_it_is_read_and_why_not(client):
    answer = client.get("/api/agencies").json()
    assert answer["enabled"] is True
    assert [
        (one["site"]["label"], one["standing"], one["looked_at"]) for one in answer["agencies"]
    ] == [
        ("Quai", "read", "2026-12-23T09:00:00Z"),
        ("Pont", "conditions", "2026-12-23T09:00:00Z"),
        ("Place", "new", None),
    ]
    assert [(one["notice"], one["clause"]) for one in answer["agencies"]] == [
        (None, None),
        (CLOSED.notice, CLAUSE),
        (None, None),
    ]
    assert answer["agencies"][0]["site"]["home"] == "https://quai.example/"
    assert [one["town"] for one in answer["agencies"]] == ["Nantes", "Rezé", None]


def test_agencies_are_not_among_the_networks(client):
    assert client.get("/api/sources").json() == []


def test_they_are_turned_off_and_on_all_at_once(client, store):
    answer = client.put("/api/agencies", json={"enabled": False}).json()
    assert (answer["enabled"], len(answer["agencies"])) == (False, 3)
    assert not store.agencies.are_wanted()
    assert client.put("/api/agencies", json={"enabled": True}).json()["enabled"] is True
    assert store.agencies.are_wanted()


def test_one_agency_is_turned_off_like_any_site(client, store):
    """And turned on again without a pass over the networks: the loop sees it by itself."""
    for enabled in (False, True):
        answer = client.put("/api/sources/quai.example", json={"enabled": enabled})
        assert (answer.status_code, answer.json()["enabled"]) == (200, enabled)
        shown = client.get("/api/agencies").json()["agencies"][0]["site"]["enabled"]
        assert shown is enabled
    assert store.controls.waiting() == []


def test_the_journal_of_an_agency_names_its_pages_for_what_they_are(client, store):
    """« Annonces d'une commune » is what these pages are on the site of a network."""
    assert client.get("/api/sources/quai.example/requests").json() == []
    network = SourceInfo(key="atlas", label="Atlas", home="https://atlas/", kinds=frozenset(Kind))
    store.sources.register([network])
    for site in ("quai.example", "atlas"):
        store.requests.start(site, RequestPurpose.RESULTS, f"https://{site}/", START)
    said = {
        site: client.get(f"/api/sources/{site}/requests").json()[0]["purpose_label"]
        for site in ("quai.example", "atlas")
    }
    assert said == {"quai.example": "autre page du site", "atlas": "annonces d'une commune"}
