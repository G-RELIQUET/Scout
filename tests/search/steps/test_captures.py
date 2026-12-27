"""What the user sends: a page of a big site, one of a site that Scout reads, a text."""

import asyncio
import logging
from datetime import timedelta

import pytest

from scout.brain.schemas import PageRead
from scout.core.agency import Agency, Clues, Look, Standing
from scout.core.capture import CaptureStatus
from scout.core.errors import PageClosedError, SiteChangedError, StoreError
from scout.core.listing import Channel, Fact, Kind, ListingDraft, Origin, Seller
from scout.core.portals import BY_KEY, PASTED, WITHOUT_CONSENT
from scout.core.scope import Scope, Zone
from scout.core.state import RunReport, Texts
from scout.core.verdict import Outcome
from scout.search.local.netty import Netty
from scout.search.mail.base import NAMELESS, Card, CardRead
from scout.search.sources.text import facts
from scout.search.steps.captures import CapturePass, Reception
from scout.search.steps.mailbox import keep_card
from scout.store.matches import TRIES
from tests.search.steps.world import DAY, HOUR, Site, World

PORTAL = "https://www.leboncoin.fr/ad/ventes_immobilieres/2900000001"
AGENCY = "https://www.agence-inventee.example"
WORDS = (
    "À deux pas du tramway, cette maison claire donne sur un jardin arboré. Elle offre un séjour"
    " traversant, une cuisine ouverte, quatre chambres et un garage. Toiture refaite."
)
OFFER = f"{WORDS} Prix : 300 000 €."
PRICE, AREA, TEXT = "<p>300 000 €</p>", "<p>Surface habitable : 112 m²</p>", f"<p>{WORDS}</p>"
PHOTO = "https://photos.example/2900000001/facade.jpg"
OTHER_PHOTO = "https://photos.example/2900000001/jardin.jpg"


def a_page(*pieces: str, title: str = "Maison 5 pièces à Nantes (44000)") -> str:
    return f"<body><nav>Acheter Louer</nav><h1>{title}</h1>{''.join(pieces)}</body>"


WHOLE = a_page(PRICE, AREA, TEXT)
IN_PROSE = a_page(PRICE, TEXT, "<p>Honoraires à la charge du vendeur</p>", title="Bienvenue")
"""Neither its town nor its kind is where rules look for them."""


@pytest.fixture
def site() -> Site:
    return Site()


@pytest.fixture
def world(tmp_path, site) -> World:
    return World.open(tmp_path / "scout.db", site)


def reception(world: World) -> Reception:
    return Reception(world.kit, world.sites, (Netty(),))


def leave(world, content=WHOLE, url=PORTAL, *, title="", channel=Channel.EXTENSION) -> int:
    """What the user sends. Scout may be off, and read it days later."""
    return world.store.captures.add(channel, content, world.clock.now(), url=url, title=title)


def at_last(world, sent):
    """The same, once rules have read it."""
    reception(world).read(world.store.captures.get(sent))
    return world.store.captures.get(sent)


def send(world, *what, **options):
    return at_last(world, leave(world, *what, **options))


def paste(world, text=OFFER, url=None):
    return send(world, text, url, channel=Channel.PASTE)


def from_claude(world, capture, *facts, title="Maison 5 pièces", description="", **fields):
    """The same capture, once Claude has found that in it."""
    said = {"kind": Kind.HOUSE, "city": "Nantes", "postcode": "44000", "price": 300_000} | fields
    known = (Fact(k, v, Origin.TEXT, str(v)) for k, v in said.items() if v is not None)
    read = PageRead(title=title, description=description, facts=(*known, *facts))
    reception(world).keep(capture, read)
    return world.store.captures.get(capture.id)


def became(world, capture):
    assert capture.status is CaptureStatus.READ, capture.problem
    return world.store.listings.get(capture.listing_id)


def refusal(capture) -> str:
    assert (capture.status, capture.listing_id) == (CaptureStatus.FAILED, None)
    assert capture.content == ""
    return capture.problem


# --- By rules --------------------------------------------------------------------


def test_a_page_of_a_big_site_becomes_a_listing_without_asking_it_anything(world):
    photos = f'<img src="{PHOTO}"><img src="{OTHER_PHOTO}">'
    listing = became(world, send(world, a_page(photos, PRICE, AREA, TEXT)))
    assert (listing.source, listing.external_id) == ("leboncoin", "2900000001")
    assert (listing.channel, listing.url) == (Channel.EXTENSION, PORTAL)
    assert (listing.known.price, listing.known.living_area) == (300_000, 112)
    assert (listing.known.city, listing.known.rooms) == ("Nantes", 5)
    assert WORDS in listing.description
    assert listing.photos == (PHOTO, OTHER_PHOTO)
    assert listing.page_read
    assert world.store.matches.of(listing.property_id)[1].outcome is Outcome.KEPT
    assert world.asked == []  # its site was asked nothing
    assert world.store.listings.unread(9) == [listing]  # Claude reads its description later


def test_what_its_words_settle_is_known_at_once(world):
    text = f"<p>Maison individuelle. {WORDS}</p>"
    assert became(world, send(world, a_page(PRICE, AREA, text))).known.detached is True


def test_the_same_page_a_week_later_tells_of_its_new_price(world):
    first = became(world, send(world))
    world.clock.computer_sleeps(7 * DAY)
    again = became(world, send(world, a_page("<p>280 000 €</p>", AREA, TEXT)))
    assert again.id == first.id
    assert [point.price for point in again.prices] == [300_000, 280_000]


@pytest.mark.parametrize(
    "missing",
    [
        a_page("<p>Prix sur demande</p>", AREA, TEXT),
        a_page(PRICE, TEXT),
        a_page(PRICE, AREA),
        a_page(PRICE, AREA, TEXT, title="Maison 5 pièces"),
        a_page(PRICE, AREA, TEXT, title="Votre futur chez-vous à Nantes (44000)"),
        a_page("<p>Trois pièces à saisir, 210\u202f000\u00a0€ à débattre</p>", title="Bienvenue"),
    ],
)
def test_a_page_that_rules_read_in_part_is_left_to_claude(world, missing):
    capture = send(world, missing)
    assert (capture.status, capture.for_claude) == (CaptureStatus.WAITING, True)
    assert "<" not in capture.content
    assert world.store.waits_for_claude()
    assert world.store.listings.known("leboncoin") == {}


def test_claude_is_shown_what_the_user_saw_and_its_photos_are_kept(world):
    photos = f'<img src="{PHOTO}"><img src="{OTHER_PHOTO}">'
    capture = send(world, a_page(photos, TEXT * 2, PRICE), title="Annonce 12 - Un site")
    assert capture.content.startswith("Annonce 12 - Un site\n\nMaison 5 pièces à Nantes (44000)\n")
    assert WORDS in capture.content
    assert "Acheter" not in capture.content
    assert became(world, from_claude(world, capture)).photos == (PHOTO, OTHER_PHOTO)


# --- By Claude -------------------------------------------------------------------


def test_what_claude_finds_makes_the_same_listing_as_the_rules(world):
    capture = send(world, IN_PROSE)
    garden = Fact("garden", True, Origin.TEXT, "un jardin arboré")
    area = Fact("living_area", 112.0, Origin.TEXT, "112 m²")
    listing = became(world, from_claude(world, capture, garden, area, description=WORDS))
    assert (listing.source, listing.external_id) == ("leboncoin", "2900000001")
    assert (listing.title, listing.description) == ("Maison 5 pièces", WORDS)
    assert listing.url == PORTAL
    assert {fact.name: fact.origin for fact in listing.facts} == {
        "kind": Origin.FIELD,
        "city": Origin.FIELD,
        "postcode": Origin.FIELD,
        "price": Origin.FIELD,  # that of a later alert may take its place
        "garden": Origin.TEXT,
        "living_area": Origin.TEXT,
    }
    assert world.store.matches.of(listing.property_id)[1].outcome is Outcome.KEPT
    assert listing.read_at is not None
    assert world.store.listings.unread(9) == []  # nobody reads the same words twice


def test_a_page_where_claude_finds_nothing_more_is_not_asked_about_again(world):
    capture = send(world, IN_PROSE)
    assert became(world, from_claude(world, capture, description=WORDS)).read_at is not None
    assert world.store.listings.unread(9) == []


@pytest.mark.parametrize(
    ("fields", "said"),
    [
        ({"transaction": "rent"}, "logement à vendre"),
        ({"kind": Kind.OTHER}, "logement à vendre"),
        ({"price": None}, "trop peu"),
        ({"city": None, "postcode": None}, "trop peu"),
    ],
)
def test_what_is_no_home_for_sale_is_refused_with_the_reason(world, fields, said):
    capture = send(world, IN_PROSE)
    assert said in refusal(from_claude(world, capture, **fields))
    assert world.store.listings.known("leboncoin") == {}


def test_a_life_annuity_has_no_price_and_is_a_listing_all_the_same(world):
    capture = send(world, a_page("<p>Viager occupé</p>", TEXT, title="Bienvenue"))
    annuity = Fact("sale_forms", frozenset({"life_annuity"}), Origin.TEXT, "viager")
    assert became(world, from_claude(world, capture, annuity, price=None)).known.sale_forms


def test_a_home_whose_price_is_on_request_is_a_listing_all_the_same(world):
    """The user has chosen it: it is shown, its price to be asked for."""
    listing = became(
        world, from_claude(world, paste(world, f"{WORDS} Nous consulter."), price=None)
    )
    assert listing.known.price is None
    assert world.store.matches.of(listing.property_id)[1].outcome is Outcome.TO_CHECK


def test_a_page_without_any_home_says_what_to_do_next(world):
    several = "<p>Maison 5 pièces, 300 000 €</p><p>Villa 6 pièces, 410 000 €</p>"
    capture = send(world, a_page(several, title="Maisons à vendre"))
    reception(world).keep(capture, None)
    assert "la page d'un seul bien" in refusal(world.store.captures.get(capture.id))
    text = paste(world, "Une maison de poupée, prix 1 200 euros")
    reception(world).keep(text, None)
    assert "Copiez toute l'annonce" in refusal(world.store.captures.get(text.id))


@pytest.mark.parametrize(("channel", "said"), [("extension", "collez-le"), ("paste", "un seul")])
def test_a_page_that_claude_never_answers_about_ends_up_refused(world, channel, said):
    capture = send(world, OFFER, channel=Channel(channel))
    for _ in range(TRIES - 1):
        reception(world).give_up(capture)
    assert world.store.captures.get(capture.id).status is CaptureStatus.WAITING
    reception(world).give_up(capture)
    assert said in refusal(world.store.captures.get(capture.id))


# --- What nobody is shown ----------------------------------------------------------

LETTER = (
    "<h1>Re: résultats de tes analyses</h1><p>De : Camille Inventée. 2 pièces jointes, 214 Ko</p>"
    "<p>Bonjour Dominique, le traitement commence lundi. Il coûte 1 250 €. N'en parle pas.</p>"
)
ACCOUNT = "<h1>Compte courant</h1><p>Solde : 12 204,17 €</p><p>Pension : - 350,00 €</p>"


@pytest.mark.parametrize(
    "content", [LETTER, ACCOUNT, a_page(AREA, TEXT), a_page(PRICE, title="Bienvenue")]
)
def test_a_page_that_can_not_be_an_offer_is_shown_to_nobody(world, content):
    """The icon was clicked in the wrong tab: what is there is not for Claude."""
    capture = send(world, content, "https://mon-espace.example/recus/42")
    assert "avec son prix et sa surface" in refusal(capture)
    assert not world.store.waits_for_claude()


def test_no_slip_is_feared_at_the_address_of_a_listing(world):
    """There, a page that says nothing of a sale is read all the same. Elsewhere, the user is told
    how to have it read: a text pasted by hand is no slip."""
    bare = a_page(PRICE, TEXT, title="Bienvenue")
    assert send(world, bare).for_claude
    assert "copiez son texte" in refusal(send(world, bare, f"{AGENCY}/12"))
    assert paste(world, OFFER, f"{AGENCY}/12").for_claude


@pytest.mark.parametrize("text", ["Une recette de cuisine", WORDS, "Total de la facture : 1 250 €"])
def test_a_text_that_can_not_be_an_offer_is_shown_to_nobody(world, text):
    assert "le prix d'un logement" in refusal(paste(world, text))
    assert not world.store.waits_for_claude()


@pytest.mark.parametrize(
    "host", ["mail.google.com", "outlook.cloud.microsoft", "webmail.entreprise.example"]
)
def test_the_page_of_a_mailbox_is_refused_whatever_it_shows(world, host):
    """An alert is open there, with a price and a size, and so may be the letters around it."""
    capture = send(world, a_page(PRICE, AREA, TEXT), f"https://{host}/mail/u/0/#inbox/1")
    assert "sur son site" in refusal(capture)


def test_a_page_too_long_to_be_read_says_what_to_do(world, monkeypatch):
    def gives_up(*_, **__):
        raise SiteChangedError("Trop longue.")

    monkeypatch.setattr("scout.search.steps.captures.read_any", gives_up)
    monkeypatch.setattr("scout.search.steps.captures.left_to_read", gives_up)
    assert "Copiez le texte de l'annonce" in refusal(send(world))


# --- A pasted text ----------------------------------------------------------------


def test_a_text_is_always_left_to_claude_word_for_word(world):
    text = f"Maison 5 pièces 112 m²\nNantes 44000\n300 000 €\n\n{WORDS}"
    capture = paste(world, text)
    assert (capture.for_claude, capture.content) == (True, text)
    listing = became(world, from_claude(world, capture))
    assert (listing.source, listing.channel, listing.url) == (PASTED, Channel.PASTE, None)
    assert listing.description == text  # Claude gave no limits to its description


def test_the_same_text_pasted_twice_is_one_listing(world):
    first = became(world, from_claude(world, paste(world, f"{OFFER}\n")))
    again = became(world, from_claude(world, paste(world, f"  {OFFER.upper()}")))
    other = became(world, from_claude(world, paste(world, f"{OFFER} Cave.")))
    assert first.id == again.id != other.id


def test_a_text_with_its_address_is_the_listing_of_this_page(world):
    listing = became(world, from_claude(world, paste(world, OFFER, PORTAL)))
    assert (listing.source, listing.external_id) == ("leboncoin", "2900000001")
    assert (listing.channel, listing.url) == (Channel.PASTE, PORTAL)
    assert became(world, send(world)).id == listing.id


def sized(area: float) -> Fact:
    return Fact("living_area", area, Origin.TEXT, f"{area} m²")


RESULTS = "https://www.leboncoin.fr/recherche?category=9&locations=Nantes"


@pytest.mark.parametrize("address", [RESULTS, f"{AGENCY}/ventes?page=2"])
@pytest.mark.parametrize(
    ("area", "other"),
    [
        (180.0, {}),
        (112.0, {"kind": Kind.APARTMENT}),
        (112.0, {"city": "Rezé", "postcode": "44400"}),
    ],
)
def test_two_homes_pasted_with_the_address_of_their_list_stay_two(world, address, area, other):
    """The second would take the place of the first, and nobody would hear of it."""
    first = became(world, from_claude(world, paste(world, OFFER, address), sized(112.0)))
    text = f"Un autre bien. {OFFER}"
    second = became(world, from_claude(world, paste(world, text, address), sized(area), **other))
    assert second.id != first.id
    assert (second.url, second.source) == (first.url, first.source)
    assert world.store.listings.get(first.id).known.living_area == 112
    again = became(world, from_claude(world, paste(world, text, address), sized(area), **other))
    assert again.id == second.id


def test_a_text_pasted_again_with_its_address_tells_of_its_new_price(world):
    address = f"{AGENCY}/ventes/maison-12"
    first = became(world, from_claude(world, paste(world, OFFER, address), sized(112.0)))
    cheaper = OFFER.replace("300 000", "240 000")
    capture = paste(world, cheaper, address)
    again = became(world, from_claude(world, capture, sized(111.6), price=240_000))
    assert again.id == first.id
    assert [point.price for point in again.prices] == [300_000, 240_000]


FLAT = (
    "Au quatrième étage d'une résidence calme, trois pièces avec balcon plein sud, cave et place"
    " de parking en sous-sol. Écoles et commerces au pied de l'immeuble. Prix : 199 000 €."
)


@pytest.mark.parametrize(
    ("first", "then"),
    [
        ({"price": 250_000}, {"price": 199_000}),  # neither text gives an area
        ({"price": 199_000}, {"price": 199_000}),
        ({"price": 250_000, "living_area": 65.0}, {"price": 199_000, "living_area": 66.0}),
        ({"price": 199_000, "living_area": 65.0}, {"price": 199_000, "living_area": 66.0}),
    ],
)
def test_two_flats_of_a_list_are_often_alike_and_stay_two(world, first, then):
    flat = {"kind": Kind.APARTMENT, "rooms": 3}
    one = became(world, from_claude(world, paste(world, OFFER, RESULTS), **flat, **first))
    two = became(world, from_claude(world, paste(world, FLAT, RESULTS), **flat, **then))
    assert one.id != two.id
    assert world.store.listings.get(one.id) == one


def test_a_text_whose_words_have_changed_is_told_by_its_price_and_its_area(world):
    said = {"kind": Kind.APARTMENT, "living_area": 65.0, "rooms": 3, "price": 199_000}
    one = became(world, from_claude(world, paste(world, OFFER, RESULTS), **said))
    assert became(world, from_claude(world, paste(world, FLAT, RESULTS), **said)).id == one.id


def test_the_same_few_words_pasted_twice_with_an_address_are_one_listing(world):
    """Too few to be compared, and no area is said."""
    text = "Studio au calme, 74 500 €, Nantes"
    one, two = (from_claude(world, paste(world, text, RESULTS), price=74_500) for _ in range(2))
    assert became(world, one).id == became(world, two).id


def test_a_new_price_goes_to_the_right_home_of_a_list(world):
    """Not to the first one that was pasted with this address, nor to a third one."""
    flat = {"kind": Kind.APARTMENT, "living_area": 65.0}
    house = became(world, from_claude(world, paste(world, OFFER, RESULTS), sized(112.0)))
    first = became(world, from_claude(world, paste(world, FLAT, RESULTS), price=199_000, **flat))
    cheaper = paste(world, FLAT.replace("199 000", "189 000"), RESULTS)
    again = became(world, from_claude(world, cheaper, price=189_000, **flat))
    assert (again.id, [point.price for point in again.prices]) == (first.id, [199_000, 189_000])
    assert world.store.listings.get(house.id).known.price == 300_000


ONE_FOR_ALL = f"{AGENCY}/nos-biens"
"""The address of every home of a site that has a single one."""
SMALL = a_page(
    "<p>199 000 €</p>",
    "<p>Surface habitable : 74 m²</p>",
    f"<p>{FLAT}</p>",
    title="Appartement 3 pièces à Nantes (44000)",
)


def test_two_homes_of_a_site_that_has_a_single_address_stay_two(world):
    """What the user thinks of the first one must not go to the second."""
    house, flat = (became(world, send(world, page, ONE_FOR_ALL)) for page in (WHOLE, SMALL))
    assert house.property_id != flat.property_id
    assert world.store.listings.get(house.id) == house
    for page, known in ((SMALL, flat), (WHOLE, house)):
        assert became(world, send(world, page, ONE_FOR_ALL)).id == known.id


def test_an_address_that_its_site_has_listed_is_that_of_one_home(world):
    """Of a page that Scout has not opened yet, it knows next to nothing."""
    address, now = f"{AGENCY}/annonces/12", world.clock.now()
    host = "agence-inventee.example"
    listed = ListingDraft(source=host, external_id="N12", channel=Channel.SITE, url=address)
    known = world.store.listings.save(listed, now).listing
    sent = became(world, send(world, url=address))
    assert (sent.id, sent.external_id) == (known.id, "N12")


@pytest.mark.parametrize(
    "changed",
    [
        a_page("<p>280 000 €</p>", AREA, TEXT),
        a_page("<p>280 000 €</p>", AREA, f"<p>Baisse de prix ! {FLAT}</p>"),
        a_page(PRICE, "<p>Surface habitable : 114 m²</p>", f"<p>{FLAT}</p>"),
    ],
    ids=["its price", "its price and its words", "its area and its words"],
)
def test_a_page_that_changes_is_still_the_page_of_the_same_home(world, changed):
    first = became(world, send(world, url=f"{AGENCY}/annonces/12"))
    assert became(world, send(world, changed, f"{AGENCY}/annonces/12")).id == first.id


@pytest.mark.parametrize(
    ("price", "text", "same"),
    [
        ("<p>280 000 €</p>", TEXT, True),
        (PRICE, f"<p>{FLAT}</p>", True),
        ("<p>280 000 €</p>", f"<p>{FLAT}</p>", False),
    ],
)
def test_a_home_whose_rooms_are_counted_anew_is_another_one_only_if_the_rest_says_so(
    world, price, text, same
):
    first = became(world, send(world, url=ONE_FOR_ALL))
    page = a_page(price, AREA, text, title="Maison 6 pièces à Nantes (44000)")
    assert (became(world, send(world, page, ONE_FOR_ALL)).id == first.id) is same


def test_a_page_that_no_longer_counts_its_rooms_is_still_that_of_the_same_home(world):
    first = became(world, send(world, url=ONE_FOR_ALL))
    page = a_page("<p>280 000 €</p>", AREA, f"<p>{FLAT}</p>", title="Maison à Nantes (44000)")
    again = became(world, send(world, page, ONE_FOR_ALL))
    assert (again.id, again.known.price) == (first.id, 280_000)


def test_an_address_that_names_one_listing_leaves_no_doubt(world):
    """Its seller has corrected the area: there is no other home at this address."""
    first = became(world, from_claude(world, paste(world, OFFER, PORTAL), sized(112.0)))
    again = became(world, from_claude(world, paste(world, f"Vu. {OFFER}", PORTAL), sized(180.0)))
    assert (again.id, again.known.living_area) == (first.id, 180)


# --- What Scout knows already --------------------------------------------------------


def test_an_alert_and_the_page_of_the_same_listing_are_one(world):
    alert = ListingDraft(
        source="leboncoin", external_id="2900000001", channel=Channel.MAIL, title="Maison"
    )
    known = world.store.listings.save(alert, world.clock.now()).listing
    sent = became(world, send(world, url=f"{PORTAL}?utm=x#photos"))
    assert (sent.id, sent.url) == (known.id, PORTAL)  # without what counts the clicks


@pytest.mark.parametrize("url", ["https://www.leboncoin.fr/offre?cible=a1b2c3", f"{AGENCY}/b?id=7"])
def test_an_address_that_may_lead_nowhere_without_its_end_keeps_it(world, url):
    assert became(world, send(world, url=url)).url == url


def test_a_page_that_its_site_lists_has_the_name_that_its_site_gives_it(world, site):
    site.sell("A1", "A2")
    url = f"{site.adverts['A1'].url}?search=12"
    assert world.store.listings.known("exemple") == {}
    listing = became(world, send(world, url=url))
    assert (listing.source, listing.external_id) == ("exemple", "A1")
    world.collect(after=2 * DAY)
    assert sorted(world.asked) == ["A1", "A2"]  # its site lists it: Scout may open it from now on
    assert world.store.listings.get(listing.id).channel is Channel.SITE


def test_of_a_listing_that_scout_has_read_there_only_the_price_is_taken(world, site):
    """Its own reader finds what no other could, and the page that is sent may be more recent."""
    site.sell("A1", rooms=5, heating=frozenset({"gas"})).description = WORDS
    world.collect()
    before = world.listing("A1")
    world.clock.computer_sleeps(HOUR)
    sent = send(world, a_page("<p>280 000 €</p>", AREA), site.adverts["A1"].url)
    after = became(world, sent)
    assert after.id == before.id
    assert [point.price for point in after.prices] == [300_000, 280_000]
    assert (after.known.heating, after.known.living_area) == (frozenset({"gas"}), None)
    assert (after.description, after.channel) == (WORDS, Channel.SITE)
    text = paste(world, "Une maison", site.adverts["A1"].url)
    assert became(world, text) == world.listing("A1")  # and Claude is asked nothing


def test_a_page_without_a_home_is_no_sign_of_the_one_that_scout_reads_there(world, site):
    """« Page introuvable », at the address of a listing: it is not on sale since a minute ago."""
    site.sell("A1")
    world.collect()
    before = world.listing("A1")
    world.clock.computer_sleeps(DAY)
    lost = a_page("<p>Retournez à l'accueil.</p>", title="Page introuvable")
    assert became(world, send(world, lost, site.adverts["A1"].url)).id == before.id
    assert world.store.listings.get(before.id) == before
    world.store.listings.close(before.id, world.clock.now())
    send(world, lost, site.adverts["A1"].url)
    assert world.store.listings.get(before.id).withdrawn_at is not None


def test_a_page_that_robots_may_not_open_is_known_once_the_user_sends_it(world, site):
    site.sell("A1").at_the_door = PageClosedError("Fermée aux robots.")
    world.collect()
    assert not world.listing("A1").page_read
    listing = became(world, send(world, url=site.adverts["A1"].url))
    assert (listing.id, listing.known.living_area) == (world.listing("A1").id, 112)
    world.collect(after=2 * DAY)  # its site lists it, and still closes its page
    assert world.listing("A1").known.living_area == 112


def test_the_site_of_an_agency_that_scout_reads_gives_its_own_names(world):
    host, now = "agence-inventee.example", world.clock.now()
    agency = Agency(site=host, name="Agence inventée", home=AGENCY, offices=((47.2, -1.5),))
    world.store.agencies.want(True)
    world.store.agencies.follow(
        [agency], Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44109"})),))
    )
    url = f"{AGENCY}/vente/maison-individuelle-5-pieces-vertou-44120,VM99011"
    assert became(world, send(world, url=f"{url}?a=1")).external_id.startswith("/vente/")
    look = Look(standing=Standing.READ, reader="netty", clues=Clues(lists=(f"{AGENCY}/vente",)))
    world.store.agencies.looked(host, look, now)
    listing = became(world, send(world, url=url))
    assert (listing.source, listing.external_id) == (host, "VM99011")


BIG = {
    "https://www.leboncoin.fr/ad/ventes_immobilieres/2900000001": None,
    "https://www.pap.fr/annonces/maison-nantes-44000-r123456789": Seller.PRIVATE,
    f"{AGENCY}/annonces/maison-12.html": None,
}


@pytest.mark.parametrize(("url", "seller"), BIG.items())
def test_who_sells_is_said_only_when_the_site_leaves_no_doubt(world, url, seller):
    """Agencies and owners both publish on Leboncoin, and Scout knows nothing of an unknown site.
    PAP takes no agency."""
    assert became(world, send(world, url=url)).known.seller is seller
    in_prose = send(world, a_page(PRICE, TEXT), f"{url}?a=autre")
    assert became(world, from_claude(world, in_prose)).known.seller is seller


def test_an_agency_that_scout_knows_sells_for_its_clients(world, site):
    host = "agence-inventee.example"
    agency = Agency(site=host, name="Agence inventée", home=AGENCY, offices=((47.2, -1.5),))
    scope = Scope((Zone(frozenset({Kind.HOUSE}), frozenset({"44109"})),))
    world.store.agencies.want(True)
    world.store.agencies.follow([agency], scope)
    listing = became(world, send(world, url=f"{AGENCY}/annonces/maison-12.html"))
    assert listing.known.seller is Seller.PROFESSIONAL
    site.sell("A1")
    of_a_network = became(world, send(world, url=site.adverts["A1"].url))
    assert of_a_network.source == site.info.key
    assert of_a_network.known.seller is Seller.PROFESSIONAL


@pytest.mark.parametrize(
    ("url", "name"),
    [
        (f"{AGENCY}/annonces/maison-12.html", "/annonces/maison-12.html"),
        (f"{AGENCY}/annonces/maison-12/", "/annonces/maison-12"),
        (f"{AGENCY}/fiche.php?ref=12", "/fiche.php?ref=12"),
        (f"{AGENCY}/#/annonce/12", "/#/annonce/12"),
    ],
)
def test_a_page_of_a_site_that_nobody_knows_is_named_after_its_address(world, url, name):
    listing = became(world, send(world, url=url))
    assert (listing.source, listing.external_id) == ("agence-inventee.example", name)
    without = url.replace("https://www.", "http://").rstrip("/")
    assert became(world, send(world, url=without)).id == listing.id


def test_a_very_long_address_has_a_short_name(world):
    one, other = (became(world, send(world, url=f"{AGENCY}/{'a' * 900}{n}")) for n in (1, 2))
    assert one.id != other.id
    assert len(one.external_id) < 40


def test_a_page_of_a_big_site_whose_address_is_new_to_scout_is_read_all_the_same(world):
    """Nobody has opened these sites to learn the shape of their addresses."""
    url = "https://www.leboncoin.fr/nouveau/maison"
    listing = became(world, send(world, url=url))
    assert (listing.source, listing.external_id) == ("leboncoin", "/nouveau/maison")


def test_the_same_home_on_two_sites_is_shown_once(world, site):
    site.sell("A1", year_built=1974)
    world.collect()
    listing = became(world, send(world, a_page(PRICE, AREA, "<p>Construction : 1974</p>", TEXT)))
    assert listing.property_id == world.listing("A1").property_id


# --- An alert whose links hide the number, and the page of the same home -----------------

SAME_PRICE = f"{PORTAL[:-1]}2"


HIDDEN = "https://click.email.leboncoin.fr/?qs=a1b2c3"


def told(world, *, photo=PHOTO, url=HIDDEN, words="Maison 5 pièces 112 m²", **other):
    """All that Scout has of Leboncoin, once this alert is read."""
    said = {"kind": Kind.HOUSE, "city": "Nantes", "postcode": "44000", "price": 300_000}
    said |= {"living_area": 112.0, "rooms": 5} | other
    card = Card(text=words, url=url, photos=(photo,))
    read = CardRead(title="Maison 5 pièces", facts=facts(Origin.ADDRESS, **said))
    keep_card(world.kit, BY_KEY["leboncoin"], card, read, world.clock.now())
    return on_leboncoin(world)


def on_leboncoin(world):
    known = world.store.listings.known("leboncoin").values()
    return [world.store.listings.get(one.id) for one in known]


def test_the_page_of_a_home_that_an_alert_told_of_makes_no_second_listing(world):
    (first,) = told(world)
    assert first.external_id.startswith(NAMELESS)
    sent = became(world, send(world))
    assert (sent.id, sent.url, sent.page_read) == (first.id, PORTAL, True)
    world.clock.computer_sleeps(DAY)
    (after,) = told(world, price=280_000)
    assert [point.price for point in after.prices] == [300_000, 280_000]
    assert after.description == sent.description
    assert became(world, send(world)).id == first.id
    assert len(on_leboncoin(world)) == 1


def test_an_alert_about_a_home_whose_page_was_sent_makes_no_second_listing(world):
    sent = became(world, send(world))
    (after,) = told(world)
    assert (after.id, after.url, after.description) == (sent.id, PORTAL, sent.description)
    world.clock.computer_sleeps(DAY)
    (after,) = told(world, price=280_000)  # it is known by the name that alerts give it
    assert (after.id, after.known.price) == (sent.id, 280_000)
    assert became(world, send(world)).id == sent.id


@pytest.mark.parametrize(
    "other",
    [
        {"price": 299_000},
        {"city": "Rezé", "postcode": "44400"},
        {"city": None, "postcode": None},
        {"living_area": 113.0},
        {"living_area": None},
        {"land_area": 700.0, "living_area": None},
        {"rooms": 6},
        {"kind": Kind.APARTMENT},
    ],
)
@pytest.mark.parametrize("alert_first", [True, False])
def test_a_home_that_differs_in_anything_is_another_one(world, other, alert_first):
    page = a_page(PRICE, AREA, "<p>Terrain : 500 m²</p>", TEXT)
    if alert_first:
        told(world, **other)
        send(world, page)
    else:
        send(world, page)
        told(world, **other)
    assert len(on_leboncoin(world)) == 2


def test_a_page_known_by_its_number_stays_itself_at_the_price_of_another_home(world):
    sent = became(world, send(world))
    assert len(told(world, price=310_000)) == 2
    world.clock.computer_sleeps(DAY)
    again = became(world, send(world, a_page("<p>310 000 €</p>", AREA, TEXT)))
    assert (again.id, len(on_leboncoin(world))) == (sent.id, 2)


def test_an_alert_gives_no_photo_to_a_home_whose_page_had_none(world):
    """Nothing proves who wrote it, and a photo tells its sender when it is looked at."""
    assert became(world, send(world)).photos == ()
    (after,) = told(world, url=PORTAL)
    assert after.photos == ()


def test_the_page_of_one_of_two_homes_that_nothing_tells_apart_is_a_third_listing(world):
    told(world)
    assert len(told(world, photo=OTHER_PHOTO)) == 2
    send(world)
    assert len(on_leboncoin(world)) == 3


def test_a_second_page_takes_the_place_of_no_other(world):
    """Two flats of a new building: the same words, the same price, and two addresses."""
    (first,) = told(world)
    one, two = (became(world, send(world, url=url)) for url in (PORTAL, SAME_PRICE))
    assert one.id == first.id != two.id
    assert world.store.listings.get(one.id) == one


def test_a_page_that_says_sold_closes_the_listing_that_an_alert_told_of(world):
    (known,) = told(world)
    told(world, photo=OTHER_PHOTO, city="Rezé", postcode="44400")
    assert "vendu" in refusal(send(world, a_page("<p>Vendu</p>", PRICE, AREA, TEXT)))
    assert [one.id for one in on_leboncoin(world) if one.withdrawn_at] == [known.id]


# --- Days between the sending and its reading --------------------------------------------


def test_a_page_read_days_later_is_dated_from_the_day_when_it_was_sent(world):
    sent, day = leave(world), world.clock.now()
    world.clock.computer_sleeps(3 * DAY)
    listing = became(world, at_last(world, sent))
    assert (listing.first_seen_at, listing.last_seen_at, listing.opened_at) == (day, day, day)


def test_a_page_sent_tomorrow_by_a_clock_that_was_wrong_is_dated_from_today(world):
    tomorrow = world.clock.now() + DAY
    sent = world.store.captures.add(Channel.EXTENSION, WHOLE, tomorrow, url=PORTAL)
    assert became(world, at_last(world, sent)).last_seen_at == world.clock.now()


@pytest.mark.parametrize("alert_first", [True, False])
def test_a_page_and_a_later_alert_are_worth_the_same_in_any_order(world, alert_first):
    """The page waited for Scout to be started, and an alert has told of a new price since."""
    sent = leave(world)
    world.clock.computer_sleeps(2 * DAY)
    if alert_first:
        told(world, url=PORTAL, price=285_000)
        at_last(world, sent)
    else:
        at_last(world, sent)
        told(world, url=PORTAL, price=285_000)
    (listing,) = on_leboncoin(world)
    assert (listing.known.price, listing.last_seen_at) == (285_000, world.clock.now())
    assert WORDS in listing.description
    assert listing.page_read


def test_a_later_alert_that_gives_no_price_leaves_that_of_the_page(world):
    sent = leave(world)
    world.clock.computer_sleeps(DAY)
    (known,) = told(world, url=PORTAL, words="Maison 5 pièces\nPrix sur demande", price=None)
    assert known.known.price is None
    assert became(world, at_last(world, sent)).known.price == 300_000


def test_a_page_that_has_waited_for_claude_is_worth_the_day_when_it_was_sent(world):
    capture = send(world, IN_PROSE)
    world.clock.computer_sleeps(2 * DAY)
    told(world, url=PORTAL, price=285_000)
    listing = became(world, from_claude(world, capture, description=WORDS))
    assert (listing.known.price, listing.last_seen_at) == (285_000, world.clock.now())
    assert listing.read_at == world.clock.now()


def test_a_page_of_a_home_sold_since_it_was_sent_does_not_put_it_back_on_sale(world):
    (known,) = told(world, url=PORTAL)
    sent = leave(world)
    world.clock.computer_sleeps(DAY)
    world.store.listings.close(known.id, world.clock.now())
    world.clock.computer_sleeps(HOUR)
    assert "n'est plus à vendre" in refusal(at_last(world, sent))
    assert not _is_online(world, known)


def test_a_page_that_says_sold_says_nothing_of_what_was_for_sale_since(world):
    """The buyer gave up, and the next alert tells of the home again."""
    sent = leave(world, a_page("<p>Vendu</p>", PRICE, AREA, TEXT))
    world.clock.computer_sleeps(DAY)
    (known,) = told(world, url=PORTAL)
    assert "vendu" in refusal(at_last(world, sent))
    assert _is_online(world, known)


def test_the_list_of_a_site_is_no_proof_against_a_page_that_says_sold(world, site):
    """Many leave there what they have sold."""
    site.sell("A1")
    world.collect()
    world.clock.computer_sleeps(HOUR)
    sent = leave(world, a_page("<p>Vendu</p>", PRICE, AREA, TEXT), site.adverts["A1"].url)
    world.collect(after=HOUR)
    assert world.asked == []  # it was only seen in the list
    assert "vendu" in refusal(at_last(world, sent))
    assert not _is_online(world, world.listing("A1"))


def test_a_page_of_a_home_for_sale_again_brings_it_back(world, site):
    site.sell("A1")
    world.collect()
    known = world.listing("A1")
    world.store.listings.close(known.id, world.clock.now())
    world.clock.computer_sleeps(HOUR)
    assert became(world, send(world, url=site.adverts["A1"].url)).id == known.id
    assert _is_online(world, known)
    world.collect(after=HOUR)
    assert _is_online(world, known)


def test_a_page_sent_before_its_site_was_read_again_teaches_nothing(world, site):
    site.sell("A1")
    world.collect()
    sent = leave(world, a_page("<p>280 000 €</p>", AREA), site.adverts["A1"].url)
    world.collect(after=DAY)
    before = world.listing("A1")
    assert became(world, at_last(world, sent)) == before
    assert before.known.price == 300_000


# --- What is refused -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("clause", "is_refused"), [("Toute copie est interdite.", True), (None, False)]
)
def test_nothing_is_kept_of_an_agency_whose_notice_forbids_a_copy(world, clause, is_refused):
    """Scout may have learnt it since the page was sent."""
    host = "agence-inventee.example"
    agency = Agency(site=host, name="Agence inventée", home=AGENCY, offices=((47.2, -1.5),))
    world.store.agencies.follow([agency], Scope())
    look = Look(standing=Standing.CONDITIONS, clause=clause)
    world.store.agencies.looked(host, look, world.clock.now())
    capture = send(world, url=f"{AGENCY}/annonces/12")
    assert ("interdisent de copier" in (capture.problem or "")) is is_refused


@pytest.mark.parametrize("host", sorted(WITHOUT_CONSENT))
def test_nothing_is_kept_of_a_site_whose_conditions_forbid_a_copy(world, host):
    url = f"https://nantes.{host}/annonces/12"
    assert "interdisent de copier" in refusal(send(world, url=url))
    assert "interdisent de copier" in refusal(paste(world, WORDS, url))
    assert world.store.listings.at(url) == []


@pytest.mark.parametrize("sign", ["<p>Vendu</p>", "<p>Sous compromis</p>"])
def test_a_home_that_its_page_says_sold_is_no_longer_for_sale(world, sign):
    known = became(world, send(world))
    assert "vendu" in refusal(send(world, a_page(sign, PRICE, AREA, TEXT)))
    assert world.store.listings.get(known.id).withdrawn_at is not None


def test_a_page_that_is_over_withdraws_its_listing(world):
    known = became(world, send(world))
    over = a_page("<p>D'autres maisons vous attendent.</p>", title="Cette annonce est désactivée.")
    assert "n'est plus à vendre" in refusal(send(world, over))
    assert world.store.listings.get(known.id).withdrawn_at is not None


def _is_online(world, listing) -> bool:
    return world.store.listings.get(listing.id).withdrawn_at is None


@pytest.mark.parametrize("sign", ["<p>Vendu</p>", "<p>Cette annonce n'est plus disponible.</p>"])
def test_a_home_that_is_over_closes_no_other_of_the_same_address(world, sign):
    house, flat = (became(world, send(world, page, ONE_FOR_ALL)) for page in (WHOLE, SMALL))
    refusal(send(world, SMALL.replace("<p>199 000 €</p>", sign), ONE_FOR_ALL))
    assert (_is_online(world, house), _is_online(world, flat)) == (True, False)
    third = a_page(sign, "<p>Surface habitable : 180 m²</p>", f"<p>{LETTER}</p>")
    refusal(send(world, third, ONE_FOR_ALL))
    assert _is_online(world, house)


def test_a_home_that_is_over_is_told_from_a_very_similar_one(world):
    twin = a_page("<p>310 000 €</p>", "<p>Surface habitable : 113 m²</p>", f"<p>{FLAT}</p>")
    house, other = (became(world, send(world, page, ONE_FOR_ALL)) for page in (WHOLE, twin))
    refusal(send(world, twin.replace("<p>310 000 €</p>", "<p>Vendu</p>"), ONE_FOR_ALL))
    assert (_is_online(world, house), _is_online(world, other)) == (True, False)


def test_a_home_that_scout_never_had_closes_no_other(world):
    house = became(world, send(world, url=ONE_FOR_ALL))
    refusal(send(world, SMALL.replace("<p>199 000 €</p>", "<p>Vendu</p>"), ONE_FOR_ALL))
    assert _is_online(world, house)


def test_a_page_that_says_nothing_but_that_it_is_over_closes_the_only_home_there(world):
    over = a_page("<p>Voir nos autres biens.</p>", title="Cette annonce est désactivée.")
    house = became(world, send(world, url=ONE_FOR_ALL))
    refusal(send(world, over, ONE_FOR_ALL))
    assert not _is_online(world, house)
    world.clock.computer_sleeps(40 * DAY)
    homes = [became(world, send(world, page, ONE_FOR_ALL)) for page in (WHOLE, SMALL)]
    refusal(send(world, over, ONE_FOR_ALL))
    assert all(_is_online(world, home) for home in homes), "nobody knows which one"


def test_a_home_that_is_over_is_closed_even_if_its_page_has_lost_its_figures(world):
    house = became(world, send(world, url=ONE_FOR_ALL))
    left = a_page("<p>Vendu</p>", "<p>4 chambres</p>", "<p>Sans vis-à-vis.</p>")
    refusal(send(world, left, ONE_FOR_ALL))
    assert not _is_online(world, house)


def test_a_home_that_only_its_words_say_sold_is_refused_too(world):
    assert "vendu" in refusal(send(world, a_page(PRICE, AREA, f"<p>*** VENDU *** {WORDS}</p>")))
    capture = paste(world, f"SOUS COMPROMIS - {OFFER}")
    assert "vendu" in refusal(from_claude(world, capture))


def test_the_texts_that_a_site_keeps_from_an_ai_are_read_by_rules_alone(world, site):
    kept = Site("reserve")
    world.store.sources.register([site.info, kept.info])
    world.store.sources.lets("reserve", Texts.NOT_BY_AI)
    here = "https://www.reserve.example/house/nantes-44000"
    receive = Reception(world.kit, [kept])

    def read(content, name):
        now = world.clock.now()
        sent = world.store.captures.add(Channel.EXTENSION, content, now, url=f"{here}/{name}")
        receive.read(world.store.captures.get(sent))
        return world.store.captures.get(sent)

    assert became(world, read(a_page(PRICE, AREA), "B1")).known.price == 300_000  # less than all
    assert "une IA" in refusal(read(a_page(TEXT, title="Bienvenue"), "B2"))
    assert "logement à vendre" in refusal(read(a_page(AREA, title="Garage à louer"), "B3"))
    assert not world.store.waits_for_claude()


@pytest.mark.parametrize("path", ["annonces/12", "house/nantes-44000/B1?a=1", ""])
def test_nor_does_an_ai_read_them_at_an_address_that_scout_does_not_know(world, site, path):
    """The site has changed its addresses, or the page is another one: it asks the same."""
    kept = Site("reserve")
    world.store.sources.register([site.info, kept.info])
    world.store.sources.lets("reserve", Texts.NOT_BY_AI)
    now, receive = world.clock.now(), Reception(world.kit, [kept])
    for content in (IN_PROSE, WHOLE):
        url = f"https://www.reserve.example/{path}"
        sent = world.store.captures.add(Channel.EXTENSION, content, now, url=url)
        receive.read(world.store.captures.get(sent))
    assert not world.store.waits_for_claude()
    assert len(world.store.listings.known("reserve")) == 1


def test_a_defect_of_scout_refuses_one_page_and_spares_the_others(world, monkeypatch, caplog):
    def breaks(*_, **__):
        raise ZeroDivisionError

    monkeypatch.setattr("scout.search.steps.captures.read_any", breaks)
    with caplog.at_level(logging.ERROR):
        assert "défaut de Scout" in refusal(send(world))
    assert "ZeroDivisionError" in caplog.text


def test_a_database_that_fails_loses_nothing(world, monkeypatch):
    def full(*_, **__):
        raise StoreError("Le disque est plein.")

    monkeypatch.setattr(type(world.store.listings), "save", full)
    with pytest.raises(StoreError):
        send(world)
    assert len(world.store.captures.waiting(9, for_claude=False)) == 1


# --- The pass ------------------------------------------------------------------------


def test_the_pass_reads_all_that_was_sent_then_has_nothing_to_do(world):
    became(world, send(world, url=f"{AGENCY}/ventes/maison-7"))
    work = CapturePass(world.kit, reception(world))
    assert not work.wanted()
    now = world.clock.now()
    add = world.store.captures.add
    add(Channel.EXTENSION, WHOLE, now, url=PORTAL)
    add(Channel.EXTENSION, WHOLE, now, url=f"{AGENCY}/ventes/maison-7")  # known already
    add(Channel.EXTENSION, IN_PROSE, now, url=f"{AGENCY}/12")
    add(Channel.PASTE, OFFER, now)
    add(Channel.EXTENSION, WHOLE, now, url="https://www.laforet.com/annonces/1")
    assert work.wanted()
    assert asyncio.run(work.run()) == RunReport(found=2, new=1)
    assert not work.wanted()
    assert len(world.store.captures.waiting(9, for_claude=True)) == 2


def test_a_listing_that_was_sent_is_read_long_after_the_page_has_gone(world):
    """Nothing withdraws it: no list shows it. A month without a sign, and it is out of sight."""
    listing = became(world, send(world))
    world.collect(after=3 * DAY)
    world.collect(after=3 * DAY)
    assert world.store.listings.get(listing.id).withdrawn_at is None
    assert world.clock.now() - listing.last_seen_at >= timedelta(days=6)
