"""Properties to sort, one property, and those the user follows."""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta

import pytest

from scout.core.agency import Agency
from scout.core.criteria import Commune, Communes, Criterion, Level, OneOf
from scout.core.decision import Choice, Decision
from scout.core.listing import Channel, Fact, Kind, Origin
from scout.core.mentions import SAID
from scout.core.pairs import Judge
from scout.core.portals import PASTED
from scout.core.scope import Scope
from scout.core.state import SourceInfo, Texts
from scout.core.verdict import Finding, Judgment, Verdict, decide, wish_key
from tests.fakes import START, a_search, worked_daily

NBSP = "\u202f"
DAY = timedelta(days=1)
NOTHING = {"kind": None, "city": None, "postcode": None, "insee": None}
SAFTI = SourceInfo(
    key="safti", label="Safti", home="https://safti.example", kinds=frozenset({Kind.HOUSE})
)


def judged(**findings: str) -> Verdict:
    """What a search says when these required criteria end this way."""
    judgments = tuple(
        Judgment(key, Level.REQUIRED, Finding(finding), "Raison inventée")
        for key, finding in findings.items()
    )
    return Verdict(decide(judgments), judgments)


TOO_DEAR = judged(price="not_met")


@pytest.fixture
def inbox(client, search_id):
    """One drawer of the search, as its page gets it."""

    def ask(**params) -> dict:
        response = client.get(f"/api/searches/{search_id}/inbox", params=params)
        assert response.status_code == 200, response.text
        return response.json()

    return ask


@pytest.fixture
def card(add, inbox):
    """The card of a new invented property."""

    def of(*texts: Fact, **options) -> dict:
        home = add(*texts, **options)
        return next(card for card in inbox()["estates"] if card["id"] == home)

    return of


@pytest.fixture
def page(client):
    def ask(home: int, **params) -> dict:
        response = client.get(f"/api/estates/{home}", params=params)
        assert response.status_code == 200, response.text
        return response.json()

    return ask


@pytest.fixture
def tracked(client):
    def ask(*choices: str) -> dict:
        response = client.get("/api/tracked", params={"choice": choices})
        assert response.status_code == 200, response.text
        return response.json()

    return ask


def ids(answer: dict) -> list[int]:
    return [card["id"] for card in answer["estates"]]


# --- The inbox ------------------------------------------------------------------


def test_thirty_properties_come_at_a_time(add, inbox):
    homes = [add() for _ in range(32)]
    first, second, beyond = inbox(offset=0), inbox(offset=30), inbox(offset=60)
    assert ids(first) + ids(second) == homes[::-1]
    assert (len(ids(first)), len(ids(second)), len(ids(beyond))) == (30, 2, 0)
    assert first["total"] == second["total"] == beyond["total"] == 32


def test_each_tab_holds_its_own_properties(add, inbox):
    news, stock, dear = add(), add(stock=True), add(verdict=TOO_DEAR)
    counts = {"new": 1, "stock": 1, "discarded": 1}
    for tab, home in (("new", news), ("stock", stock), ("discarded", dear)):
        answer = inbox(tab=tab)
        assert (ids(answer), answer["total"], answer["counts"]) == ([home], 1, counts)


def test_a_criterion_too_strict_shows_what_it_discards(add, inbox):
    cold = add(verdict=judged(energy_class="not_met", price="met"))
    dear, also_dear = add(verdict=TOO_DEAR), add(verdict=TOO_DEAR)
    add(verdict=judged(price="not_met", rooms="not_met"))  # no single culprit
    everything = inbox(tab="discarded")
    assert everything["total"] == 4
    assert everything["refusals"] == [
        {"key": "price", "label": "Prix", "estates": 2},
        {"key": "energy_class", "label": "Classe énergie (DPE)", "estates": 1},
    ]
    because = inbox(tab="discarded", because="price")
    assert (ids(because), because["total"]) == ([also_dear, dear], 2)
    assert because["refusals"] == everything["refusals"]
    assert ids(inbox(tab="discarded", because="energy_class")) == [cold]
    assert inbox(tab="discarded", because="price", offset=30)["total"] == 2
    assert inbox(tab="discarded", because="rooms")["total"] == 0
    assert inbox()["refusals"] == []


def test_each_search_has_its_own_opinion(add, client, store):
    other = store.searches.save(a_search(name="Autre"), START).id
    home = add()
    store.matches.save(other, {home: TOO_DEAR}, START)
    inbox = client.get(f"/api/searches/{other}/inbox", params={"tab": "discarded"}).json()
    (card,) = inbox["estates"]
    assert (card["verdict"]["search"], card["verdict"]["label"]) == ("Autre", "écartée")


def test_an_unknown_search_has_no_inbox(client):
    response = client.get("/api/searches/42/inbox")
    assert response.status_code == 404
    assert response.json()["message"].startswith("Cette recherche n'existe plus.")


@pytest.mark.parametrize("wrong", [{"tab": "everything"}, {"offset": -1}])
def test_a_misshapen_question_is_refused(client, search_id, wrong):
    response = client.get(f"/api/searches/{search_id}/inbox", params=wrong)
    assert (response.status_code, response.json()["problems"]) == (422, [])
    assert client.get("/api/tracked", params={"offset": -1}).status_code == 422


# --- The card of a property -----------------------------------------------------


def test_a_card_shows_what_its_listing_says(card, search_id, store):
    store.sources.register([SAFTI])
    photos = ("https://photos.example/1.jpg", "https://photos.example/2.jpg")
    shown = card(
        price=312_000,
        living_area=96,
        land_area=410,
        rooms=5,
        bedrooms=3,
        energy_class="D",
        photo_count=14,
        options={"source": "safti", "photos": photos, "published_at": START - DAY},
    )
    assert shown == {
        "id": shown["id"],
        "title": "Maison inventée",
        "kind": "house",
        "kind_label": "maison",
        "city": "Nantes",
        "postcode": "44000",
        "price": 312_000,
        "price_per_m2": 3250,
        "previous_price": None,
        "price_changed_at": None,
        "living_area": 96,
        "land_area": 410,
        "rooms": 5,
        "bedrooms": 3,
        "energy_class": "D",
        "trips": [],
        "photos": list(photos),
        "photo_count": 14,
        "links": [{"source": "Safti", "url": "https://agence.example/annonces/A1", "online": True}],
        "online": True,
        "lost": False,
        "channel": "site",
        "opened": True,
        "unreadable": False,
        "first_seen_at": "2026-12-23T09:00:00Z",
        "published_at": "2026-12-22T09:00:00Z",
        "drawer": {"search_id": search_id, "tab": "new"},
        "verdict": {
            "search_id": search_id,
            "search": "Recherche inventée",
            "outcome": "kept",
            "label": "retenue",
            "score": None,
            "summary": None,
            "reasons": [
                {
                    "key": "price",
                    "label": "Prix",
                    "level": "required",
                    "finding": "met",
                    "strict": False,
                    "text": "300 000 € sur 350 000 €",
                    "quote": None,
                }
            ],
        },
        "decision": None,
    }


def test_a_card_invents_nothing(card):
    shown = card(**NOTHING, opened=False, options={"title": "", "url": None})
    assert (shown["title"], shown["opened"], shown["online"]) == ("Bien", False, True)
    assert shown["links"] == [{"source": "Exemple", "url": None, "online": True}]
    silent = {name for name, value in shown.items() if value is None}
    assert silent == {
        *("kind", "kind_label", "city", "postcode", "price", "price_per_m2", "previous_price"),
        *("price_changed_at", "living_area", "land_area", "rooms", "bedrooms", "energy_class"),
        *("photo_count", "published_at", "decision"),
    }
    assert shown["photos"] == []


def test_the_photos_of_the_demonstration_are_drawn(client, add, search_id):
    client.app.state.tools = replace(client.app.state.tools, demo=str.upper)
    home = add(options={"photos": ("https://photos.example/1", "https://photos.example/2")})
    page = client.get(f"/api/estates/{home}").json()
    drawn = ["HTTPS://PHOTOS.EXAMPLE/1", "HTTPS://PHOTOS.EXAMPLE/2"]
    assert (page["card"]["photos"], page["listings"][0]["photos"]) == (drawn, drawn)


def test_photos_are_counted_when_the_listing_does_not_say_how_many(card):
    photos = {"photos": ("https://photos.example/1.jpg", "https://photos.example/2.jpg")}
    assert card(options=photos)["photo_count"] == 2
    assert card(options=photos, photo_count=9)["photo_count"] == 9
    assert card(photo_count=0)["photo_count"] == 0


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        ({"price": 300_000, "living_area": 91.5, "land_area": 400}, 3279),
        ({"price": 90_000, "land_area": 600, "kind": "land"}, 150),
        ({"price": 300_000, "land_area": 400}, None),  # of a house, that would mislead
        ({"price": 90_000, "kind": "land"}, None),
        ({"living_area": 90}, None),
        ({"price": 90_000, "land_area": 0, "kind": "land"}, None),
    ],
)
def test_the_price_per_square_metre_needs_both_figures(card, facts, expected):
    assert card(**facts)["price_per_m2"] == expected


def test_the_last_change_of_price_shows(add, inbox, clock):
    def seen(price: int | None) -> tuple:
        add(price=price, options={"external_id": "same"})
        (card,) = inbox()["estates"]
        return card["price"], card["previous_price"], card["price_changed_at"]

    assert seen(320_000) == (320_000, None, None)
    clock.computer_sleeps(DAY)
    assert seen(310_000) == (310_000, 320_000, "2026-12-24T09:00:00Z")
    clock.computer_sleeps(DAY)
    assert seen(299_000) == (299_000, 310_000, "2026-12-25T09:00:00Z")
    clock.computer_sleeps(DAY)
    assert seen(299_000) == (299_000, 310_000, "2026-12-25T09:00:00Z")
    assert seen(None) == (None, None, None)  # « prix sur demande »


def test_a_property_sold_on_two_sites_has_one_card(add, join, inbox, store, clock):
    store.sources.register([SAFTI])
    dear = add(price=320_000, options={"source": "safti"})
    clock.computer_sleeps(DAY)
    cheap = add(price=310_000, options={"title": "La même", "source": "ancien"})
    join(dear, cheap)
    (card,) = inbox()["estates"]
    assert (card["title"], card["price"]) == ("La même", 310_000)  # the last seen
    assert [link["source"] for link in card["links"]] == ["Ancien", "Safti"]
    (withdrawn,) = (x for x in store.board.estate(dear).listings if x.source == "ancien")
    store.listings.withdraw([withdrawn.id], clock.now())
    (card,) = inbox()["estates"]
    assert (card["title"], card["price"], card["online"]) == ("Maison inventée", 320_000, True)
    assert [link["online"] for link in card["links"]] == [True, False]


def test_a_card_tells_all_that_its_listings_know(add, join, inbox, clock):
    """The cheapest one speaks for the home. What it doesn't say comes from the others."""
    photo = "https://photos.example/1.jpg"
    first = add(
        price=320_000,
        rooms=6,
        energy_class="D",
        options={"photos": (photo,), "published_at": START - DAY, "source": "safti"},
    )
    clock.computer_sleeps(DAY)
    cheap = add(price=310_000, rooms=5, living_area=100, options={"title": "La moins chère"})
    join(first, cheap)
    (card,) = inbox()["estates"]
    assert (card["title"], card["price"], card["price_per_m2"]) == ("La moins chère", 310_000, 3100)
    assert (card["rooms"], card["energy_class"]) == (5, "D")
    assert (card["photos"], card["photo_count"]) == ([photo], 1)
    assert card["first_seen_at"] == "2026-12-23T09:00:00Z"
    assert card["published_at"] == "2026-12-22T09:00:00Z"


def test_a_property_known_from_the_start_is_no_news_because_one_more_agency_sells_it(
    add, join, inbox
):
    old, new = add(stock=True), add()
    join(old, new)
    assert ids(inbox(tab="new")) == []
    assert ids(inbox(tab="stock")) == [old]


@pytest.mark.parametrize(
    ("said", "city"),
    [
        ({"city": "l-hay-les-roses"}, "L'Haÿ-les-Roses"),
        ({"city": "ST HERBLAIN"}, "Saint-Herblain"),
        ({"city": "saint-denis"}, "Saint-Denis"),  # one name, four towns
        ({"city": "nantes", "postcode": "44800"}, "nantes"),  # which is right?
        ({"city": "le-cap-d-agde"}, "Le Cap-d'Agde"),  # a place in a town
        ({"city": "Atlantide"}, "Atlantide"),  # unknown
        ({"postcode": "44800"}, None),  # not stated: never guessed
    ],
)
def test_a_town_read_in_an_address_is_properly_written(card, said, city):
    assert card(**NOTHING | {"kind": "house"} | said)["city"] == city


def test_the_reasons_come_in_the_order_of_the_criteria_then_of_the_wishes(
    add, inbox, store, search_id
):
    quote = Judgment(
        "garden", Level.WISHED, Finding.MET, "Jardin", strict=True, quote="grand jardin clos"
    )
    others = judged(energy_class="unknown", kind="met", rooms="met").judgments
    wishes = [
        Judgment(wish_key(wish), Level.WISHED, Finding.UNKNOWN, "L'annonce n'en dit rien")
        for wish in ("Lumineux", "Au calme")
    ]
    judgments = (*wishes, quote, *others)
    home = add(verdict=Verdict(decide(others), judgments, score=81.6))
    listings = store.board.estate(home).listings
    store.matches.weighed(search_id, listings, judgments, "Belle maison.", START)
    (card,) = inbox()["estates"]
    shown = card["verdict"]
    assert (shown["outcome"], shown["label"]) == ("to_check", "à vérifier")
    assert (shown["score"], shown["summary"]) == (82, "Belle maison.")
    assert [reason["label"] for reason in shown["reasons"]] == [
        "Type de bien",
        "Pièces",
        "Jardin",
        "Classe énergie (DPE)",
        "Lumineux",
        "Au calme",
    ]
    garden = shown["reasons"][2]
    assert (garden["quote"], garden["strict"], garden["level"]) == (quote.quote, True, "wished")


@pytest.mark.parametrize(
    ("opened", "origin", "states"),
    [
        (False, Origin.ADDRESS, (False, False)),
        (True, Origin.ADDRESS, (True, True)),
        (True, Origin.FIELD, (True, False)),
    ],
)
def test_a_page_that_scout_could_not_read_is_told_from_the_others(
    add, inbox, page, opened, origin, states
):
    """« Pas encore lue » would be a promise."""
    home = add(opened=opened, options={"facts": (Fact("kind", "house", origin),)})
    [card], [listing] = inbox()["estates"], page(home)["listings"]
    for shown in (card, listing, page(home)["card"]):
        assert (shown["opened"], shown["unreadable"]) == states


def test_the_names_of_the_sites_are_read_once(add, inbox, store, monkeypatch):
    for _ in range(5):
        add()
    calls = []
    read = store.sources.known
    monkeypatch.setattr(store.sources, "known", lambda: calls.append(1) or read())
    assert len(ids(inbox())) == 5
    assert len(calls) == 1


# --- The page of a property -----------------------------------------------------


def test_the_page_of_a_property_says_all_that_is_known(add, page, clock, store):
    store.sources.register([SAFTI])
    quote = "exposé plein sud"
    home = add(
        Fact("orientations", ["south"], Origin.TEXT, quote=quote),
        price=320_000,
        options={"external_id": "S1", "source": "safti"},
    )
    clock.computer_sleeps(DAY)
    add(price=300_000, options={"external_id": "S1", "source": "safti"})
    answer = page(home)
    (listing,) = answer["listings"]
    assert listing["prices"] == [
        {"price": 320_000, "seen_at": "2026-12-23T09:00:00Z"},
        {"price": 300_000, "seen_at": "2026-12-24T09:00:00Z"},
    ]
    price, orientation, kind = answer["facts"]
    assert price == {
        "name": "price",
        "label": "Prix",
        "text": f"300{NBSP}000{NBSP}€",
        "origin": "champ de l'annonce",
        "quote": None,
        "others": [],
    }
    assert (orientation["label"], kind["label"]) == ("Exposition", "Type de bien")
    assert (orientation["text"], orientation["quote"]) == ("sud", quote)
    del listing["prices"]
    assert listing == {
        "id": 1,
        "source": "Safti",
        "url": "https://agence.example/annonces/A1",
        "title": "Maison inventée",
        "description": "Maison de ville avec jardin.",
        "reserve": None,
        "online": True,
        "lost": False,
        "channel": "site",
        "opened": True,
        "unreadable": False,
        "published_at": None,
        "first_seen_at": "2026-12-23T09:00:00Z",
        "last_seen_at": "2026-12-24T09:00:00Z",
        "withdrawn_at": None,
        "joined": None,
        "photos": [],
    }
    assert (answer["card"]["id"], answer["card"]["previous_price"]) == (home, 320_000)
    assert [verdict["label"] for verdict in answer["verdicts"]] == ["retenue"]


def test_a_site_that_keeps_its_texts_from_an_ai_says_so_under_them(add, page, store):
    store.sources.register([SAFTI])
    store.sources.lets("safti", Texts.NOT_BY_AI)
    (listing,) = page(add(options={"source": "safti", "description": "Maison. " * 90}))["listings"]
    assert listing["description"] == ("Maison. " * 90)
    assert listing["reserve"].startswith("Claude ne l'a pas lue")


def test_a_site_that_only_lets_an_extract_be_shown_is_obeyed(add, page, store):
    store.sources.register([SAFTI])
    store.sources.lets("safti", Texts.EXTRACT)
    long = "Belle maison de ville, avec un jardin. " * 20
    photos = tuple(f"https://photos.example/{rank}.jpg" for rank in range(4))
    home = add(options={"source": "safti", "description": long, "photos": photos})
    answer = page(home)
    (listing,) = answer["listings"]
    assert 250 < len(listing["description"]) <= 301
    assert long.startswith(listing["description"].removesuffix("…"))
    assert (listing["photos"], answer["card"]["photo_count"]) == (list(photos[:1]), 4)
    assert answer["card"]["photos"] == list(photos[:1]), "in the lists too"
    assert "La suite est sur la page de l'annonce" in listing["reserve"]
    short = add(options={"source": "safti", "description": "Maison de ville."})
    assert page(short)["listings"][0]["description"] == "Maison de ville."


GARDEN, GARAGE = "Un grand jardin clos.", "Un garage pour deux voitures."
CUT = f"{GARDEN} {'Une maison de ville. ' * 30}{GARAGE}"
"""Its site lets its first lines be shown. The garage is in those to read on its own page."""


@pytest.fixture
def cut(add, store):
    """A home whose site only lets an extract be shown, and what the rules found in all of it."""
    store.sources.register([SAFTI])
    store.sources.lets("safti", Texts.EXTRACT)
    judgments = (
        Judgment("garden", Level.WISHED, Finding.MET, "Jardin", quote=GARDEN),
        Judgment(
            "parking",
            Level.REQUIRED,
            Finding.UNKNOWN,
            f"Stationnement à vérifier, {SAID}",
            quote=GARAGE,
        ),
        Judgment("pool", Level.WISHED, Finding.NOT_MET, "Pas de piscine", quote=GARAGE),
        Judgment("price", Level.WISHED, Finding.MET, "300 000 € sur 350 000 €"),
    )
    return add(
        Fact("garden", True, Origin.WORDS, quote=GARDEN),
        Fact("parking", True, Origin.WORDS, quote=GARAGE),
        verdict=Verdict(decide(judgments), judgments),
        options={"source": "safti", "description": CUT},
    )


def test_a_quote_never_shows_what_its_site_asks_to_leave_there(cut, client, page, inbox, tracked):
    """Many of them would give the whole text away, a sentence at a time."""
    answer, drawer = page(cut), inbox()
    client.put(f"/api/estates/{cut}/decision", json={"choice": "to_contact"})
    assert GARDEN in json.dumps(drawer, ensure_ascii=False)
    for one in (answer, drawer, tracked("to_contact")):
        assert GARAGE not in json.dumps(one, ensure_ascii=False)
    said = [(reason["text"], reason["quote"]) for reason in answer["verdicts"][0]["reasons"]]
    assert sorted(said) == [
        ("300 000 € sur 350 000 €", None),
        ("Jardin", GARDEN),
        ("Pas de piscine", None),
        ("Stationnement à vérifier sur la page de l'annonce, la suite du texte en parle", None),
    ]
    facts = {line["name"]: (line["text"], line["quote"]) for line in answer["facts"]}
    assert (facts["garden"], facts["parking"]) == (("oui", GARDEN), ("oui", None))


def test_a_quote_that_the_page_shows_anyway_stays(cut, add, join, page):
    """The other agency wrote the same thing, and its site lets it be read."""
    join(cut, add(options={"source": "ancien", "description": f"Belle vue. {GARAGE.upper()}"}))
    answer = page(cut)
    quotes = {line["name"]: line["quote"] for line in answer["facts"]}
    assert quotes["parking"] == GARAGE
    reasons = {reason["key"]: reason for reason in answer["verdicts"][0]["reasons"]}
    assert reasons["parking"]["quote"] == GARAGE
    assert reasons["parking"]["text"].endswith(SAID)


def test_every_listing_of_a_property_is_on_its_page(add, join, page, store, clock):
    home, other = add(price=320_000), add(options={"title": "", "source": "ancien"})
    join(home, other)
    first, second = store.board.estate(home).listings
    store.listings.withdraw([first.id], clock.now())
    answer = page(home)
    assert [listing["id"] for listing in answer["listings"]] == [second.id, first.id]
    assert [listing["online"] for listing in answer["listings"]] == [True, False]
    assert answer["listings"][1]["withdrawn_at"] == "2026-12-23T09:00:00Z"
    links = [link["source"] for link in answer["card"]["links"]]
    assert links == [listing["source"] for listing in answer["listings"]]
    assert all(listing["title"] for listing in answer["listings"])


def test_two_listings_of_one_site_are_told_apart(add, join, page, store):
    store.sources.register([SAFTI])
    homes = [
        add(price=price, living_area=area, options={"source": source})
        for price, area, source in [
            (300_000, 90, "safti"),
            (310_000, 91, "ancien"),
            (320_000, 92, "safti"),
        ]
    ]
    join(homes[0], homes[1])
    join(homes[0], homes[2])
    answer = page(homes[0])
    names = ["Safti n°\u00a01", "Ancien", "Safti n°\u00a02"]
    assert [listing["source"] for listing in answer["listings"]] == names
    area = next(line for line in answer["facts"] if line["name"] == "living_area")
    assert area["others"] == [f"Ancien : 91{NBSP}m²", f"Safti n°\u00a02 : 92{NBSP}m²"]
    sites = [link["source"] for link in answer["card"]["links"]]
    assert sites == ["Safti", "Ancien", "Safti"], "a card only counts them"


def test_a_property_says_why_its_listings_are_together(add, join, page):
    home, other = add(price=320_000), add(price=330_000, options={"source": "ancien"})
    assert page(home)["listings"][0]["joined"] is None
    join(home, other, Judge.CLAUDE, "même véranda")
    why = [listing["joined"] for listing in page(home)["listings"]]
    assert why == ["D'après Claude : même véranda."] * 2


def test_the_search_on_the_screen_gives_the_verdict_of_the_card(add, page, store, search_id):
    other = store.searches.save(a_search(name="Autre"), START).id
    unconcerned = store.searches.save(a_search(name="Ailleurs"), START).id
    home = add()
    store.matches.save(other, {home: TOO_DEAR}, START)
    assert page(home, search_id=other)["card"]["verdict"]["search"] == "Autre"
    assert page(home)["card"]["verdict"]["search_id"] == search_id
    assert page(home, search_id=unconcerned)["card"]["verdict"]["search_id"] == search_id
    assert [verdict["search_id"] for verdict in page(home)["verdicts"]] == [search_id, other]


def test_a_stopped_search_no_longer_has_an_opinion(add, page, store, search_id):
    """It is not judged with any more: what it said first of all would be old."""
    other = store.searches.save(a_search(name="Autre"), START).id
    home = add()
    store.matches.save(other, {home: TOO_DEAR}, START)
    store.searches.save(replace(store.searches.get(search_id), active=False), START)
    answer = page(home, search_id=search_id)
    assert answer["card"]["verdict"]["search_id"] == other
    assert [verdict["search_id"] for verdict in answer["verdicts"]] == [other]


def test_a_property_that_no_search_concerns_has_no_verdict(add, page):
    answer = page(add(verdict=None))
    assert (answer["card"]["verdict"], answer["verdicts"]) == (None, [])


ANGERS = {"city": "Angers", "postcode": "49000", "insee": "49007"}
NOWHERE_KNOWN = {"city": "Trifouillis", "postcode": None, "insee": None}
OUT_OF_THE_ZONE = "Cette commune n'est pas dans votre zone."
NOT_THIS_KIND = "Vous ne cherchez pas ce type de bien."


@pytest.mark.parametrize(
    ("facts", "why"),
    [
        (ANGERS, OUT_OF_THE_ZONE),
        (ANGERS | {"kind": None}, OUT_OF_THE_ZONE),
        ({"kind": "apartment"}, NOT_THIS_KIND),
        ({"kind": "apartment"} | ANGERS, NOT_THIS_KIND),
        # What the search is about to judge
        ({}, None),
        ({"kind": None}, None),
        (NOWHERE_KNOWN, None),
    ],
)
def test_a_home_that_the_search_does_not_look_at_says_why(add, page, facts, why):
    """Sent by hand, or come with an alert, it is in none of the lists."""
    assert page(add(verdict=None, **facts))["outside"] == why


def test_a_home_says_so_only_when_no_search_looks_at_it(add, page, store, search_id):
    flats = Criterion("kind", Level.REQUIRED, OneOf(frozenset({"apartment"})))
    town = Commune("49007", "Angers", "49000")
    angers = Criterion("cities", Level.REQUIRED, Communes((town,)))
    flat, house = add(verdict=None, kind="apartment"), add(verdict=None, **ANGERS)
    second = store.searches.save(a_search(flats, angers, name="Studio"), START)
    neither = "Aucune de vos recherches ne vise ce type de bien à cet endroit."
    assert (page(flat)["outside"], page(house)["outside"]) == (neither, neither)
    store.searches.save(replace(second, criteria=a_search(angers).criteria), START)
    assert page(flat)["outside"] == NOT_THIS_KIND
    assert page(house)["outside"] is None, "the second one now looks at it"
    store.matches.save(second.id, {house: TOO_DEAR}, START)
    assert page(house)["outside"] is None, "discarded, and its verdict says why"
    far = add(verdict=None, city="Pornic", postcode="44210", insee="44131")
    assert page(far)["outside"] == "Cette commune n'est pas dans les zones de vos recherches."
    for search in store.searches.all():
        store.searches.save(replace(search, active=False), START)
    assert page(flat)["outside"] == "Aucune de vos recherches n'est active."


def test_a_home_no_longer_for_sale_is_not_said_to_be_out_of_the_search(add, join, page, store):
    """What its last listings say is no longer looked at."""
    sold = add(verdict=None, **ANGERS)
    store.listings.withdraw([store.board.estate(sold).listings[0].id], START)
    assert page(sold)["outside"] is None
    here, away = add(verdict=None), add(verdict=None, **ANGERS)
    store.listings.withdraw([store.board.estate(here).listings[0].id], START)
    join(here, away)
    assert page(here)["outside"] == OUT_OF_THE_ZONE, "the one still online speaks for it"


HOME = ["Pièces", "Chambres"]
BUILT = ["DPE", "Année de construction"]


@pytest.mark.parametrize(
    ("kind", "missing"),
    [
        ("house", ["Prix", "Surface habitable", "Surface du terrain", *HOME, *BUILT]),
        ("apartment", ["Prix", "Surface habitable", *HOME, "Étage", "Ascenseur", *BUILT]),
        ("land", ["Prix", "Surface du terrain"]),
        ("building", ["Prix", "Surface habitable", *BUILT]),
        ("other", ["Prix"]),
        (None, ["Prix", "Type de bien"]),
    ],
)
def test_what_a_buyer_expects_depends_on_the_kind(add, page, kind, missing):
    told = [{"label": label, "quote": None, "further": False} for label in missing]
    assert page(add(kind=kind))["missing"] == told


def test_a_count_that_makes_no_sense_is_missing(add, page):
    """As many rooms as bedrooms: neither shown, nor forgotten."""
    answer = page(add(kind="apartment", rooms=3, bedrooms=3))
    assert "Pièces" in [line["label"] for line in answer["missing"]]
    assert "Pièces" not in [line["label"] for line in answer["facts"]]


def test_what_only_a_description_says_is_quoted(add, page, read_by_claude):
    """Before Claude has read it. What it did not find there is not there."""
    home = add(options={"description": "Quatre chambres dont une au calme. DPE en cours."})
    told = {line["label"]: line["quote"] for line in page(home)["missing"]}
    assert told == {
        "Prix": None,
        "Surface habitable": None,
        "Surface du terrain": None,
        "Pièces": None,
        "Chambres": "Quatre chambres dont une au calme.",
        "DPE": "DPE en cours.",
        "Année de construction": None,
    }
    read_by_claude(home)
    after = page(home)["missing"]
    assert [line["label"] for line in after] == list(told)
    assert {line["quote"] for line in after} == {None}


def test_what_the_hidden_part_of_a_text_says_is_to_be_read_there(add, page, store):
    """« À demander à l'agence » would be wrong: the listing says it, on its own page."""
    store.sources.register([SAFTI])
    store.sources.lets("safti", Texts.EXTRACT)
    text = f"Quatre chambres dont une au calme. {'Une maison de ville. ' * 30}DPE en cours."
    missing = page(add(options={"source": "safti", "description": text}))["missing"]
    told = {line["label"]: (line["quote"], line["further"]) for line in missing}
    assert told["Chambres"] == ("Quatre chambres dont une au calme.", False)
    assert told["DPE"] == (None, True)
    assert told["Prix"] == (None, False)


def test_a_home_says_where_it_would_go_back(add, page, tracked, client, store, search_id):
    other = store.searches.save(a_search(name="Autre"), START).id
    home, dear, unconcerned = add(stock=True), add(verdict=TOO_DEAR), add(verdict=None)
    client.put(f"/api/estates/{home}/decision", json={"choice": "to_contact"})
    (card,) = tracked("to_contact")["estates"]
    assert (
        card["drawer"] == page(home)["card"]["drawer"] == {"search_id": search_id, "tab": "stock"}
    )
    assert page(dear)["card"]["drawer"] == {"search_id": search_id, "tab": "discarded"}
    assert page(unconcerned)["card"]["drawer"] is None
    store.matches.save(other, {dear: judged(price="met")}, START)
    assert page(dear)["card"]["drawer"] == {"search_id": other, "tab": "new"}, "the best of its two"


def test_nothing_is_missing_when_one_of_the_listings_says_it(add, join, page):
    known = {"price": 1, "living_area": 90, "land_area": 0, "rooms": 4, "year_built": 1987}
    home, other = add(energy_class="D"), add(**known)
    join(home, other)
    assert page(home)["missing"] == [{"label": "Chambres", "quote": None, "further": False}]


def test_an_unknown_property_has_no_page(client):
    response = client.get("/api/estates/42")
    assert response.status_code == 404
    assert response.json()["message"].startswith("Ce bien n'existe plus.")


# --- Those the user follows -----------------------------------------------------


@pytest.fixture
def sort_out(add, store):
    """Properties sorted one after the other, a day apart. Returns their ids by choice."""
    homes = {}
    for day, choice in enumerate(Choice):
        homes[choice] = add()
        store.decisions.save(
            homes[choice], Decision(choice=choice, decided_at=START + day * DAY, note="Une note")
        )
    return homes


def test_the_user_finds_what_they_follow_the_last_sorted_first(sort_out, tracked):
    answer = tracked()
    followed = ["given_up", "offer_made", "visited", "visit_planned", "to_visit", "to_contact"]
    assert ids(answer) == [sort_out[choice] for choice in followed]
    assert answer["counts"] == dict.fromkeys(Choice, 1)
    assert [card["decision"]["note"] for card in answer["estates"]] == ["Une note"] * 6
    assert [card["verdict"] for card in answer["estates"]] == [None] * 6  # no search on the screen


def test_discarded_properties_only_show_when_asked_for(sort_out, tracked):
    assert ids(tracked("discarded")) == [sort_out["discarded"]]
    assert ids(tracked("visited", "discarded")) == [sort_out["visited"], sort_out["discarded"]]
    assert tracked("discarded")["counts"] == dict.fromkeys(Choice, 1)


@pytest.mark.parametrize(
    ("place", "knows"),
    [
        ("searches/{search}/inbox", lambda answer: answer["estates"] == []),
        ("estates/{home}", lambda answer: answer["card"]["decision"]["choice"] == "discarded"),
        ("tracked?choice=discarded", lambda answer: len(answer["estates"]) == 1),
        ("map?search_id={search}", lambda answer: answer["homes"] == []),
    ],
)
def test_the_next_page_knows_what_was_just_decided(
    add, client, store, search_id, monkeypatch, place, knows
):
    """The page before sent it on its way out, and the loop is still writing."""
    home, save, waits = add(), store.decisions.save, threading.Event()

    def slow(*decision) -> bool:
        waits.set()
        time.sleep(0.3)
        return save(*decision)

    monkeypatch.setattr(store.decisions, "save", slow)
    with ThreadPoolExecutor(1) as pool:
        pool.submit(client.put, f"/api/estates/{home}/decision", json={"choice": "discarded"})
        assert waits.wait(5)
        answer = client.get(f"/api/{place.format(search=search_id, home=home)}")
    assert knows(answer.json())


def test_followed_properties_come_thirty_at_a_time(add, store, client):
    homes = [add() for _ in range(31)]
    for home in homes:
        store.decisions.save(home, Decision(choice=Choice.VISITED, decided_at=START))
    pages = [client.get("/api/tracked", params={"offset": n}).json() for n in (0, 30)]
    assert [ids(page) for page in pages] == [homes[:0:-1], homes[:1]]
    assert [page["counts"]["visited"] for page in pages] == [31, 31]


def test_nothing_sorted_is_an_empty_list_and_not_a_failure(tracked):
    assert tracked() == {"estates": [], "counts": dict.fromkeys(Choice, 0), "loved": 0}


def test_those_with_a_heart_are_found_whatever_their_step(sort_out, store, client, tracked):
    for choice in ("visited", "given_up"):
        before = store.decisions.get(sort_out[choice])
        store.decisions.save(sort_out[choice], replace(before, loved=True))
    loved = client.get("/api/tracked", params={"loved": True}).json()
    assert ids(loved) == [sort_out["given_up"], sort_out["visited"]]
    assert (loved["loved"], loved["counts"]) == (2, dict.fromkeys(Choice, 1))
    everyone = tracked()
    assert (everyone["loved"], len(everyone["estates"])) == (2, 6)
    assert [card["decision"]["loved"] for card in everyone["estates"]].count(True) == 2


def test_a_property_that_the_user_follows_stays_once_withdrawn(add, store, tracked, clock):
    home = add()
    store.decisions.save(home, Decision(choice=Choice.VISITED, decided_at=START))
    store.listings.withdraw([store.board.estate(home).listings[0].id], clock.now())
    (card,) = tracked()["estates"]
    assert (card["id"], card["online"], card["lost"]) == (home, False, False)


def test_a_property_out_of_sight_is_not_said_to_be_gone(add, store, tracked, client):
    home = add()
    store.decisions.save(home, Decision(choice=Choice.VISITED, decided_at=START))
    month_after = START + timedelta(days=31)
    worked_daily(store, month_after)
    store.listings.lose_sight(month_after)
    (card,) = tracked()["estates"]
    assert (card["online"], card["lost"]) == (False, True)
    (listing,) = client.get(f"/api/estates/{home}").json()["listings"]
    assert (listing["online"], listing["lost"]) == (False, True)


def test_a_home_said_sold_is_not_lost_however_old_its_last_alert(add, store, tracked):
    """« Pas revue depuis un mois » would tell to go and see: it is sold."""
    home = add()
    store.decisions.save(home, Decision(choice=Choice.VISITED, decided_at=START))
    store.listings.close(store.board.estate(home).listings[0].id, START + timedelta(days=31))
    (card,) = tracked()["estates"]
    assert (card["online"], card["lost"]) == (False, False)


def test_a_listing_bears_the_name_of_its_agency(add, store, client):
    """An agency is not one of the networks, and its key is the address of its site."""
    site = "agence-exemple.example"
    agency = Agency(site=site, name="Agence Exemple", home=f"https://{site}/", offices=())
    store.agencies.follow([agency], Scope())
    home = add(options={"source": site})
    answer = client.get(f"/api/estates/{home}").json()
    assert answer["listings"][0]["source"] == "Agence Exemple"
    assert answer["card"]["links"][0]["source"] == "Agence Exemple"


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("leboncoin", "Leboncoin"),
        ("bienici", "Bien’ici"),
        ("agence-exemple.example", "agence-exemple.example"),
        (PASTED, "Texte collé"),
        ("ancien", "Ancien"),
    ],
)
def test_a_site_that_scout_does_not_read_has_a_name_too(add, client, source, name):
    home = add(options={"source": source, "channel": Channel.EXTENSION})
    answer = client.get(f"/api/estates/{home}").json()
    assert answer["listings"][0]["source"] == answer["card"]["links"][0]["source"] == name


def test_a_home_known_by_an_alert_is_told_from_one_whose_page_will_be_read(add, inbox, page):
    alert = add(opened=False, options={"source": "pap", "channel": Channel.MAIL})
    add(opened=False)
    shown = {card["id"]: (card["channel"], card["opened"]) for card in inbox()["estates"]}
    assert sorted(shown.values()) == [("mail", False), ("site", False)]
    assert shown[alert] == ("mail", False)
    assert page(alert)["listings"][0]["channel"] == "mail"


def test_an_unknown_choice_is_refused(client):
    assert client.get("/api/tracked", params={"choice": "bought"}).status_code == 422
