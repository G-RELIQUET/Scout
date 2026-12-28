import pytest

from scout.core.portals import PORTALS as CLOSED_PORTALS
from scout.core.portals import WITHOUT_CONSENT, why_not
from scout.search.closed import is_closed

# Named here in full, and not taken from Scout's own lists: whatever leaves them must be missed.
# The big portals, that Scout never opens, then the sites whose conditions keep robots out.
PORTALS = (
    "www.leboncoin.fr",
    "www.seloger.com",
    "www.logic-immo.com",
    "www.bienici.com",
    "www.pap.fr",
    "www.paruvendu.fr",
    "immobilier.lefigaro.fr",
    "www.ouestfrance-immo.com",
    "www.superimmo.com",
    "www.lesiteimmo.com",
    "www.fnaim.fr",
)
NETWORKS = {
    "Laforêt": "www.laforet.com",
    "Human Immobilier": "www.human-immobilier.fr",
    "Guy Hoquet": "www.guy-hoquet.com",
    "Procivis": "www.procivis.fr",
    "Sextant": "www.sextantfrance.fr",
    "Square Habitat": "www.squarehabitat.fr",
}


@pytest.mark.parametrize("host", [*PORTALS, *NETWORKS.values()])
def test_a_site_that_keeps_robots_out_is_closed_with_all_that_is_under_it(host):
    bare = host.removeprefix("www.")
    assert all(map(is_closed, (host, bare, f"nantes.{bare}", host.upper(), f"{host}.")))


@pytest.mark.parametrize(
    "host", ["pap.example", "monpap.fr", "leboncoin.fr.example", "agence-laforet.fr", "fr", ""]
)
def test_a_name_that_only_looks_like_one_of_them_is_open(host):
    assert not is_closed(host)


def test_these_are_the_only_ones():
    assert len(CLOSED_PORTALS) + len(WITHOUT_CONSENT) == len(PORTALS) + len(NETWORKS)


def test_the_user_may_send_what_a_big_portal_shows_them():
    """Not what a site shows whose conditions forbid that any of it be taken out."""
    assert why_not("www.leboncoin.fr") is None
    assert why_not("agence.example") is None
    assert "interdisent de copier" in why_not("nantes.laforet.com")
