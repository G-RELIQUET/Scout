"""A listing out of what was read in an alert, whoever has read it."""

from dataclasses import replace

import pytest

from scout.core.errors import NoHomeError, SiteChangedError
from scout.core.listing import Channel, Fact, Kind, Origin, SaleForm, Seller, Transaction
from scout.core.mailbox import Card
from scout.core.portals import BY_KEY
from scout.search.mail.base import CardRead, draft_of

PAP = BY_KEY["pap"]
FACADE = "https://photos.example/a/facade.jpg"
CARD = Card(
    text="Maison 5 pièces",
    url="https://www.pap.fr/annonces/maison-nantes-44000-r123456789?utm_source=alerte",
    photos=(FACADE,),
)
HIDDEN = replace(CARD, url="https://clic.pap.fr/aBcD1234")
HOUSE = {
    "kind": Kind.HOUSE,
    "city": "Nantes",
    "postcode": "44000",
    "price": 279_500,
    "living_area": 112,
    "rooms": 5,
}


def read(**changes) -> CardRead:
    """What was found in it. None: this one was not."""
    said = {name: value for name, value in (HOUSE | changes).items() if value is not None}
    facts = tuple(Fact(name, value, Origin.TEXT, str(value)) for name, value in said.items())
    return CardRead(title="Maison 5 pièces 112 m²", facts=facts)


def name(card: Card = HIDDEN, **changes) -> str:
    return draft_of(PAP, card, read(**changes)).external_id


def test_a_listing_keeps_the_number_that_its_site_gives_it():
    draft = draft_of(PAP, CARD, read())
    assert (draft.source, draft.external_id, draft.channel) == ("pap", "r123456789", Channel.MAIL)
    assert draft.url == "https://www.pap.fr/annonces/maison-nantes-44000-r123456789"
    assert draft.photos == (FACADE,)
    assert (draft.title, draft.description) == ("Maison 5 pièces 112 m²", "")
    assert (draft.known.price, draft.known.city) == (279_500, "Nantes")
    assert {fact.origin for fact in draft.facts} == {Origin.ADDRESS}


def test_who_sells_is_said_only_of_a_site_that_takes_no_agency():
    sellers = {key: draft_of(portal, CARD, read()).known.seller for key, portal in BY_KEY.items()}
    assert {key: one for key, one in sellers.items() if one} == {"pap": Seller.PRIVATE}


@pytest.mark.parametrize("url", [HIDDEN.url, f"{HIDDEN.url}?dest=a1b2c3", None])
def test_a_link_that_hides_its_number_is_kept_whole(url):
    assert draft_of(PAP, replace(HIDDEN, url=url), read()).url == url


@pytest.mark.parametrize(
    "url",
    [
        "https://voleur.example/annonces/maison-nantes-44000-r123456789",
        "https://voleur.example\\@www.pap.fr/annonces/maison-nantes-44000-r123456789",
        "https://voleur.example\\.pap.fr/aBcD1234",
        "javascript:alert(1)",
    ],
)
def test_a_link_that_leads_elsewhere_is_never_shown(url):
    """Anybody may write to this mailbox: « Voir l'annonce sur PAP » must lead to PAP."""
    draft = draft_of(PAP, replace(CARD, url=url), read())
    assert draft.url is None
    assert draft.external_id.startswith("alerte-")


def test_a_hidden_number_leaves_a_name_that_the_next_alert_gives_again():
    first = name()
    assert first.startswith("alerte-")
    assert name(price=259_500) == first  # the alert is about its drop
    assert name(replace(HIDDEN, url="https://clic.pap.fr/zZzZ9999")) == first
    assert name(replace(HIDDEN, url=None)) == first
    assert (
        name(replace(HIDDEN, photos=(f"{FACADE}?w=600", "https://photos.example/b.jpg"))) == first
    )


@pytest.mark.parametrize(
    "other",
    [
        {"rooms": 4},
        {"living_area": 113},
        {"land_area": 300},
        {"postcode": "44100"},
        {"kind": Kind.APARTMENT},
        {"card": replace(HIDDEN, photos=("https://photos.example/b/facade.jpg",))},
    ],
)
def test_two_homes_never_share_a_name(other):
    assert name(**other) != name()


def test_without_a_photo_the_price_tells_two_flats_of_one_size_apart():
    bare = replace(HIDDEN, photos=())
    assert name(bare) == name(bare)
    assert name(bare, price=259_500) != name(bare)


@pytest.mark.parametrize(
    "changes",
    [{"transaction": Transaction.RENT}, {"kind": Kind.OTHER}, {"kind": Kind.OTHER, "price": None}],
)
def test_a_rental_or_a_garage_is_no_home_for_sale(changes):
    with pytest.raises(NoHomeError):
        draft_of(PAP, CARD, read(**changes))


@pytest.mark.parametrize(
    "words",
    [
        "Maison neuve + terrain\nÀ partir de 279 500 €\nMaisons Exemple",
        "Programme neuf, T2 au T4 dès 279.500€",
        "À PARTIR DE : 279\N{NARROW NO-BREAK SPACE}500 €",
        "Appartements à partir de 279500 euros",
    ],
)
def test_the_lowest_price_of_several_homes_is_that_of_none(words):
    with pytest.raises(NoHomeError):
        draft_of(PAP, replace(CARD, text=words), read())


@pytest.mark.parametrize(
    "words",
    [
        "Maison 5 pièces\n279 500 €\nDisponible dès 2027",
        "Maison 5 pièces\n279 500 €\nCrédit à partir de 1 279 500 centimes",
        "Maison 5 pièces\n279 500 €\nÀ partir de\n279 maisons",
        "Accès 279 500 €",
    ],
)
def test_the_price_of_one_home_is_kept_whatever_else_begins_at_a_figure(words):
    assert draft_of(PAP, replace(CARD, text=words), read()).known.price == 279_500


@pytest.mark.parametrize(
    ("words", "form"),
    [
        ("Studio 19 m²\n58 000 €\nViager occupé", SaleForm.LIFE_ANNUITY),
        ("VENDU LOUÉ : studio 19 m²", SaleForm.TENANTED),
        ("Maison 5 pièces\nMise à prix : 58 000 €", SaleForm.AUCTION),
    ],
)
def test_a_kind_of_sale_that_nobody_read_in_the_card_is_to_be_checked(words, form):
    card = replace(CARD, text=words)
    known = draft_of(PAP, card, read()).known
    assert (known.sale_forms, known.sale_unsure) == (None, {form})
    known = draft_of(PAP, card, read(price=None)).known  # the reason why it has none
    assert (known.price, known.sale_unsure) == (None, {form})


def test_a_kind_of_sale_that_was_read_is_not_doubted():
    card = replace(CARD, text="Viager occupé\n58 000 €")
    known = draft_of(PAP, card, read(sale_forms=frozenset({SaleForm.LIFE_ANNUITY}))).known
    assert (known.sale_forms, known.sale_unsure) == ({SaleForm.LIFE_ANNUITY}, None)
    known = draft_of(PAP, card, read(sale_forms=frozenset({SaleForm.TENANTED}))).known
    assert (known.sale_forms, known.sale_unsure) == ({SaleForm.TENANTED}, {SaleForm.LIFE_ANNUITY})
    assert draft_of(PAP, CARD, read()).known.sale_unsure is None


def test_a_doubt_of_claude_about_the_sale_stays_one():
    known = draft_of(PAP, CARD, read(sale_unsure=frozenset({SaleForm.AUCTION}))).known
    assert known.sale_unsure == {SaleForm.AUCTION}


@pytest.mark.parametrize(
    "missing",
    [
        ["price", "living_area"],
        ["price", "city", "postcode"],
        ["city", "postcode", "living_area"],
        ["price", "city", "postcode", "living_area"],
    ],
)
def test_too_little_is_said_to_know_which_home_it_is(missing):
    with pytest.raises(SiteChangedError):
        draft_of(PAP, CARD, read(**dict.fromkeys(missing)))


@pytest.mark.parametrize(
    "words",
    [
        "Maison 5 pièces\nPrix sur demande",
        "PRIX : NOUS CONSULTER | 112 m²",
        "Maison 5 pièces\nNous\N{NO-BREAK SPACE}consulter",
        "Prix non communiqué",
        "Prix NC",
    ],
)
def test_a_price_that_the_seller_keeps_is_not_one_that_scout_has_missed(words):
    """The home is shown, « prix non précisé », were its town all that is known of it."""
    card = replace(CARD, text=words)
    known = draft_of(PAP, card, read(price=None, living_area=None)).known
    assert (known.price, known.city) == (None, "Nantes")
    with pytest.raises(SiteChangedError):  # and of which home? Nothing tells
        draft_of(PAP, card, read(price=None, city=None, postcode=None, living_area=None))


@pytest.mark.parametrize(
    "words",
    [
        "Maison 5 pièces\nConsulter l'annonce",
        "Prix en baisse\nConsulter",
        "Prix : 279 500 €, à consulter",
        "Une demande ? Écrivez-nous",
        "Prix de la commune",
    ],
)
def test_a_price_that_scout_has_missed_is_not_one_that_the_seller_keeps(words):
    with pytest.raises(SiteChangedError):
        draft_of(PAP, replace(CARD, text=words), read(price=None, living_area=None))


NO_PRICE = "Maison 5 pièces\n112 m²\nNantes (44000)\nVoir l'annonce"


@pytest.mark.parametrize(
    ("words", "changes"),
    [
        (NO_PRICE, {}),
        (NO_PRICE, {"city": None}),
        (NO_PRICE, {"living_area": None, "land_area": 640}),
        (f"{NO_PRICE}\n2 500 €/m²", {}),  # nobody works the price out
        (f"{NO_PRICE}\nCharges : 120 € par mois", {}),
    ],
)
def test_an_alert_may_leave_out_a_price_without_a_word(words, changes):
    """A town and a size: the user knows which home it is, and sees « prix non précisé »."""
    known = draft_of(PAP, replace(CARD, text=words), read(price=None, **changes)).known
    assert (known.price, known.postcode) == (None, "44000")


@pytest.mark.parametrize(
    ("words", "changes"),
    [
        (NO_PRICE, {"living_area": None}),
        (NO_PRICE, {"city": None, "postcode": None}),
        (f"{NO_PRICE}\n279 500 €", {}),
        (f"{NO_PRICE}\n279\N{NARROW NO-BREAK SPACE}500\N{NO-BREAK SPACE}€", {}),
        (f"{NO_PRICE}\nPrix : 279 500", {}),
        (f"{NO_PRICE}\n279 K€", {}),
    ],
)
def test_a_price_that_nobody_has_read_is_not_one_left_out(words, changes):
    with pytest.raises(SiteChangedError):
        draft_of(PAP, replace(CARD, text=words), read(price=None, **changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"price": None, "sale_forms": (SaleForm.AUCTION,)},
        {"city": None, "postcode": None},
        {"living_area": None, "city": None},
        {"city": None, "postcode": None, "living_area": None, "land_area": 640},
    ],
)
def test_a_price_and_one_thing_of_the_home_are_enough(changes):
    assert draft_of(PAP, CARD, read(**changes)).external_id == "r123456789"
