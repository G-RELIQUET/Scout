"""The addresses of the big sites. All invented, in the shape that search engines show."""

import time

import pytest

from scout.core.portals import BY_KEY, PORTALS, is_under, portal_of, why_not
from tests.patience import in_time

LISTINGS = {
    "https://www.leboncoin.fr/ad/ventes_immobilieres/2900000001": ("leboncoin", "2900000001"),
    "https://www.leboncoin.fr/ventes_immobilieres/2900000001.htm?utm_source=mail": (
        "leboncoin",
        "2900000001",
    ),
    "https://www.leboncoin.fr/vi/2900000001.htm": ("leboncoin", "2900000001"),
    "https://www.seloger.com/annonce/achat/pays-de-la-loire/loire-atlantique-44/rezeville-44999/"
    "2600AB00CD00": ("seloger", "2600AB00CD00"),
    "https://www.seloger.com/annonces/achat/maison/rezeville-44/centre/200000001.htm#photos": (
        "seloger",
        "200000001",
    ),
    "https://www.pap.fr/annonces/maison-rezeville-44999-r400000001": ("pap", "r400000001"),
    "https://www.pap.fr/annonces/-r400000001?a=1&email=a%40b.example": ("pap", "r400000001"),
    "https://www.bienici.com/annonce/vente/rezeville/maison/5pieces/immo-facile-50000001": (
        "bienici",
        "immo-facile-50000001",
    ),
    "https://immobilier.lefigaro.fr/annonces/annonce-50000001.html": (
        "figaro",
        "annonce-50000001",
    ),
}
NO_LISTING = (
    "https://www.leboncoin.fr/recherche?category=9&locations=Rezeville_44999",
    "https://www.leboncoin.fr/",
    "https://www.seloger.com/recherche/achat/maison/rezeville-44999/ad08fr17000",
    "https://www.pap.fr/annonce/vente-maisons-rezeville-44999-g43000",
    "https://www.bienici.com/recherche/achat/rezeville-44999/maisonvilla",
    "https://immobilier.lefigaro.fr/annonces/achat.html",
    "https://immobilier.lefigaro.fr/annonces/immobilier-vente-maison-rezeville-44999.html",
    "https://leboncoin.fr.voleur.example/ad/ventes_immobilieres/2900000001",
    "https://pas-pap.fr/annonces/maison-rezeville-44999-r400000001",
    "ftp://www.leboncoin.fr/ad/ventes_immobilieres/2900000001",
    "javascript:alert(2900000001)",
    "https://[2900000001",
    "",
)


@pytest.mark.parametrize("url", LISTINGS)
def test_a_listing_keeps_its_name_whatever_leads_to_it(url):
    key, number = LISTINGS[url]
    assert BY_KEY[key].number(url) == number
    assert [portal.number(url) for portal in PORTALS if portal.key != key] == [None] * 7


@pytest.mark.parametrize("url", NO_LISTING)
def test_the_other_addresses_lead_to_none(url):
    assert not [portal.key for portal in PORTALS if portal.number(url)]


@pytest.mark.parametrize("url", LISTINGS)
def test_what_counts_the_clicks_is_left_out_of_an_address(url):
    portal = BY_KEY[LISTINGS[url][0]]
    bare = url.partition("#")[0].partition("?")[0]
    assert portal.address(url) == bare
    assert portal.address(f"{bare}?s=a1b2c3&utm_source=alerte#photo-2") == bare
    assert portal.number(bare) == portal.number(url)


@pytest.mark.parametrize("url", [*NO_LISTING, "https://clic.pap.fr/e/c?cible=a1b2c3#d4"])
def test_an_address_that_nobody_knows_is_left_as_it_is(url):
    assert [portal.address(url) for portal in PORTALS] == [url] * len(PORTALS)


@pytest.mark.parametrize(
    "start",
    [
        "https://voleur.example\\@www.leboncoin.fr",
        "https://voleur.example\\.leboncoin.fr",
        "https://voleur.example%2F.leboncoin.fr",
        "https://voleur.example＼.leboncoin.fr",
        "https://marie:secret@www.leboncoin.fr",
        "https://www.leboncoin.fr:8443",
        "https:///voleur.example/www.leboncoin.fr",
    ],
)
def test_an_address_leads_where_a_browser_goes(start):
    """A browser takes « \\ » for « / »: what looks like the name of the site comes after."""
    url, portal = f"{start}/ad/ventes_immobilieres/2900000001", BY_KEY["leboncoin"]
    assert portal.number(url) is None
    assert not portal.owns(url)


def test_a_page_of_a_site_is_its_own():
    portal = BY_KEY["leboncoin"]
    assert portal.owns("https://click.email.leboncoin.fr/e/c?cible=a1b2c3")
    assert portal.owns("http://WWW.leboncoin.fr/")
    assert not portal.owns("https://www.pap.fr/")
    assert not portal.owns("https://[")


def test_a_site_is_known_by_all_its_names():
    assert portal_of("click.email.leboncoin.fr").key == "leboncoin"
    assert portal_of("WWW.PAP.FR.").key == "pap"
    assert portal_of("immobilier.lefigaro.fr").label == "Figaro Immobilier"
    assert portal_of("safti.fr") is None
    assert is_under("nantes.laforet.com", "laforet.com")
    assert not is_under("notlaforet.com", "laforet.com")
    assert not is_under("laforet.com.example", "laforet.com")


def test_an_address_made_to_be_slow_costs_nothing():
    began = time.process_time()
    for portal in PORTALS:
        start = next(iter(portal.first), "x")
        for end in ("a/" * 50_000, "1" * 100_000 + "!", "1a" * 59, "-" * 119, "1234-" * 23 + "!"):
            portal.number(f"https://{portal.host}/{start}/{end}")
    in_time(time.process_time() - began, 1)


@pytest.mark.parametrize(
    "host",
    [
        "mail.google.com",
        "fr.mail.yahoo.com",
        "outlook.live.com",
        "outlook.cloud.microsoft",
        "www.outlook.com",
        "www.laposte.net",
        "icloud.com",
        "app.fastmail.com",
        "WebMail.entreprise.example.",
        "webmail-07.hebergeur.example",
        "webmail1p.hebergeur.example",
        "messagerie.mairie.example",
        "messagerie-3.hebergeur.example",
        "zimbra.ecole.example",
        "web.whatsapp.com",
    ],
)
def test_the_letters_of_the_user_are_never_taken(host):
    assert "Ouvrez l'annonce sur son site" in why_not(host)


@pytest.mark.parametrize(
    "host",
    [
        "www.google.com",
        "yahoo.com",
        "immo.orange.fr",
        "agence.example",
        "agence-du-mail.example",
        "mail-order.example",
        "mailing.agence.example",
        "www.immobiliere-outlook.example",
        "localhost",
    ],
)
def test_what_is_beside_a_mailbox_is_an_ordinary_site(host):
    assert why_not(host) is None


@pytest.mark.parametrize(
    ("host", "is_closed"),
    [
        ("agence.example", True),
        ("www.agence.example", True),
        ("autre-agence.example", False),
        ("example", False),
    ],
)
def test_an_agency_whose_conditions_forbid_a_copy_is_closed_too(host, is_closed):
    found = why_not(host, {"agence.example"})
    assert ("interdisent de copier" in (found or "")) is is_closed
