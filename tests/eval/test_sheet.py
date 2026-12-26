"""The correction sheet: what it starts from, and what it writes."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from scout.brain.schemas import READ_FACTS, UNUSABLE, Reading
from scout.core.errors import BrainReplyError, BudgetReachedError
from scout.core.listing import Channel, Fact, Heating, ListingDraft, Origin
from scout.store import Store
from tests.eval import sheet
from tests.eval.cases import Case, load, save
from tests.fakes import START, a_listing

HERE = "http://127.0.0.1"


def listings(**counts):
    return [
        a_listing(options={"source": site, "external_id": f"{site}-{n}", "id": n})
        for site, count in counts.items()
        for n in range(count)
    ]


def names(chosen):
    return [listing.external_id for listing in chosen]


@pytest.mark.parametrize("said", [["--help"], ["mak"], ["make", "--help"], ["make", "5", "6"]])
def test_an_unknown_option_opens_no_page(monkeypatch, said):
    monkeypatch.setattr(sheet.webbrowser, "open", lambda address: pytest.fail("a page has opened"))
    monkeypatch.setattr(sheet, "_make", lambda count: pytest.fail("Claude would be asked"))
    with pytest.raises(SystemExit, match="make 50"):
        sheet.main(said)


def test_each_site_has_its_share():
    chosen = sheet.choose(listings(grand=40, petit=2, moyen=9), 12)
    sites = [listing.source for listing in chosen]
    assert {site: sites.count(site) for site in set(sites)} == {"petit": 2, "moyen": 5, "grand": 5}


def test_the_same_listings_are_chosen_every_time():
    all_of_them = listings(grand=40, petit=5)
    assert names(sheet.choose(all_of_them, 9)) == names(sheet.choose(all_of_them[::-1], 9))
    assert names(sheet.choose(all_of_them, 9)) != names(sheet.choose(all_of_them, 9, seed=2))


def test_there_may_be_fewer_than_wanted():
    assert len(sheet.choose(listings(petit=3), 50)) == 3


def readers(monkeypatch, *facts):
    """The models, which answer the same for every listing."""
    said = dict(zip(sheet.READERS, facts, strict=True))

    async def read_listings(brain, sheets, *, model):
        read = tuple(Fact(*fact, Origin.TEXT, "avec jardin") for fact in said[model].items())
        return {place: Reading(read) for place in range(len(sheets))}

    monkeypatch.setattr(sheet, "read_listings", read_listings)


def test_the_set_starts_from_the_first_reader(monkeypatch, tmp_path):
    seen_by_scout_alone = {"garden": True, "bedrooms": 3, "pool": False}
    readers(monkeypatch, {"bedrooms": 3}, {"garden": True, "bedrooms": 4}, seen_by_scout_alone)
    listing = a_listing(rooms=5, options={"source": "exemple", "external_id": "A/1"})
    assert asyncio.run(sheet.make(None, [listing], tmp_path)) == (1, 0)
    (case,) = load(tmp_path)
    assert (case.id, case.checked) == ("exemple-A-1", False)
    assert (case.title, case.description) == (listing.title, listing.description)
    assert case.says == {"bedrooms": 3}
    assert case.fields["rooms"] == 5
    (sent,) = TestClient(sheet.create_app(tmp_path), base_url=HERE).get("/cases").json()
    assert [reading["bedrooms"]["value"] for reading in sent["readings"]] == [3, 4, 3]
    assert sent["readings"][-1]["pool"] == {"value": False, "quote": "avec jardin"}
    assert sent["told"] == ["Pièces : 5"]


def test_what_a_person_has_corrected_is_never_made_again(monkeypatch, tmp_path):
    readers(monkeypatch, *[{"garden": True}] * 3)
    first, second = a_listing(), a_listing(options={"external_id": "A2"})
    asyncio.run(sheet.make(None, [first], tmp_path))
    corrected = Case(id="exemple-A1", title="", description="", says={"pool": True}, checked=True)
    save(corrected, tmp_path)
    assert asyncio.run(sheet.make(None, [first, second], tmp_path)) == (1, 0)
    assert load(tmp_path)[0] == corrected


def test_a_listing_that_one_model_leaves_out_is_counted(monkeypatch, tmp_path):
    async def read_listings(brain, sheets, *, model):
        return {place: Reading(()) for place in range(len(sheets)) if place or model != "haiku"}

    monkeypatch.setattr(sheet, "read_listings", read_listings)
    three = [a_listing(options={"external_id": name}) for name in ("A1", "A2", "A3")]
    assert asyncio.run(sheet.make(None, three, tmp_path)) == (2, 1)
    assert [case.id for case in load(tmp_path)] == ["exemple-A2", "exemple-A3"]


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (BrainReplyError(UNUSABLE), "Claude ne donne pas de réponse utilisable. Réessayez"),
        (BudgetReachedError("Il reprendra tout seul."), "après la remise à zéro."),
        (KeyboardInterrupt(), "Vous avez arrêté la lecture."),
    ],
)
def test_a_set_cut_short_says_what_to_do(monkeypatch, error, said):
    """Nobody goes on after this command, whatever the sentences of the loop promise."""

    async def fail(count):
        raise error

    monkeypatch.setattr(sheet, "_make", fail)
    with pytest.raises(SystemExit) as end:
        sheet.main(["make", "5"])
    assert said in end.value.code
    assert end.value.code.endswith("Ce qui est déjà prêt est gardé.")
    assert "tout seul" not in end.value.code


def test_only_listings_with_a_text_are_read(tmp_path):
    store = Store.open(tmp_path / "scout.db")
    for name, words, opened in (("A1", "Au calme.", True), ("A2", "", True), ("A3", "Vu", False)):
        draft = ListingDraft(
            source="exemple", external_id=name, channel=Channel.SITE, description=words
        )
        store.listings.save(draft, START, whole_page=opened)
    assert [one.external_id for one in sheet._described(store)] == ["A1"]


@pytest.fixture
def page(tmp_path):
    says = {"heating": frozenset({Heating.GAS}), "living_area": 95.5}
    save(Case(id="exemple-1", title="Maison", description="Au gaz.", says=says), tmp_path)
    return TestClient(sheet.create_app(tmp_path), base_url=HERE)


def test_no_other_name_leads_to_the_sheet(page):
    """A site whose name is made to lead to this computer would read these listings."""
    assert page.get("/cases", headers={"host": "exemple.example"}).status_code == 400
    assert page.get("/cases", headers={"host": "testserver"}).status_code == 400


def test_the_sheet_and_its_parts_are_served(page):
    for address in ("/", "/page/sheet.js", "/page/sheet.css", "/static/base.js"):
        assert page.get(address).status_code == 200


def test_a_correction_is_saved(page, tmp_path):
    (sent,) = page.get("/cases").json()
    kept = {name: value for name, value in sent.items() if name not in ("readings", "told")}
    changed = kept | {"says": {"heating": ["wood"]}, "open": ["views"], "checked": True}
    assert page.put("/cases/exemple-1", json=changed).status_code == 204
    (case,) = load(tmp_path)
    assert case.says == {"heating": {Heating.WOOD}}
    assert case.open == {"views"}
    assert case.checked


@pytest.mark.parametrize(
    ("address", "change", "refused"),
    [
        ("exemple-1", {"says": {"heating": ["charbon"]}}, 422),
        ("exemple-1", {"id": "exemple-2"}, 404),
        ("exemple-2", {"id": "exemple-2"}, 404),  # nothing is created from the page
    ],
)
def test_nothing_else_is_written(page, tmp_path, address, change, refused):
    before = load(tmp_path)
    case = {"id": "exemple-1", "title": "", "description": "", "says": {}}
    assert page.put(f"/cases/{address}", json=case | change).status_code == refused
    assert load(tmp_path) == before


def test_another_name_for_this_computer_is_refused(page):
    """A site that would lead its own name here could otherwise read the listings."""
    assert page.get("/cases", headers={"Host": "site.example"}).status_code == 400


def test_every_fact_that_claude_reads_can_be_corrected(page):
    facts = {fact["name"]: fact for fact in page.get("/facts").json()}
    assert set(facts) == set(READ_FACTS)
    assert all(fact["label"] for fact in facts.values())
    assert facts["garden_area"] | {"hint": ""} == {
        "name": "garden_area",
        "label": "Surface du jardin",
        "hint": "",
        "shape": "number",
        "unit": "m²",
        "options": [],
    }
    assert {name: facts[name]["shape"] for name in ("garden", "condition", "heating")} == {
        "garden": "flag",
        "condition": "one",
        "heating": "many",
    }


@pytest.mark.parametrize(
    ("name", "value", "words"),
    [
        ("garden", False, "non"),
        ("heating", ["gas", "wood"], "gaz, bois"),
        ("heating", [], "aucun"),
        ("energy_class", "D", "D"),
        ("living_area", 95.5, "95,5 m²"),
        ("land_area", 1_000_000.0, "1 000 000 m²"),
        ("year_built", 1910, "1910"),
        ("rooms", 5, "5"),
    ],
)
def test_what_the_site_gives_is_said_in_words(name, value, words):
    told = sheet._in_words(sheet.describe(name), json.loads(json.dumps(value)))
    assert told.replace("\u202f", " ") == words
