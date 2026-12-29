import pytest

from scout.core.addresses import is_on_a_site, page_address
from tests.patience import in_time

PAGE = "https://www.agence.example/annonces/12"


@pytest.mark.parametrize(
    ("sent", "kept"),
    [
        (PAGE, PAGE),
        (f"  {PAGE}\n", PAGE),
        (f"{PAGE}#photos", PAGE),
        (f"{PAGE}?utm_source=alerte&utm_medium=email&gclid=Cj0K", PAGE),
        (f"{PAGE}?at_medium=email&xtor=EPR-1&fbclid=x&msclkid=y", PAGE),
        (f"{PAGE}?ref=A12&utm_campaign=x&page=2", f"{PAGE}?ref=A12&page=2"),  # as it was written
        (f"{PAGE}?pk_annonce=12&pk_campaign=mail", f"{PAGE}?pk_annonce=12"),  # « primary key »
        (f"{PAGE}?q=a%20b&flat=1", f"{PAGE}?q=a%20b&flat=1"),
        (f"{PAGE}?a=1&moi=marie@exemple.fr&b=2", f"{PAGE}?a=1&b=2"),
        (f"{PAGE}?moi=marie%40exemple.fr&retour=%2Fmoi%3De%2540exemple.fr", PAGE),
        ("http://www.Agence.example", "http://www.agence.example/"),
        ("https://agence.example/#/annonce/12", "https://agence.example/#/annonce/12"),
        ("https://agence.example/#!/annonce/12", "https://agence.example/#!/annonce/12"),
        (f"{PAGE}?ref=0612345678&tel=0612345678", f"{PAGE}?ref=0612345678"),  # a number is a name
        (
            "https://agence.example/#/annonce/12?email=marie@exemple.fr",
            "https://agence.example/#/annonce/12",
        ),
        (
            "https://agence.example/#/annonces?page=2&gclid=C",
            "https://agence.example/#/annonces?page=2",
        ),
    ],
)
def test_the_address_of_a_page_says_nothing_of_who_follows_it(sent, kept):
    assert page_address(sent) == kept
    assert page_address(kept) == kept


@pytest.mark.parametrize(
    "sent",
    [
        "",
        "leboncoin",
        "www.agence.example/annonces/12",
        "file:///Users/marie/annonce.html",
        "chrome-extension://abcdef/popup.html",
        "javascript:alert(1)",
        "http://localhost:5757/bien?id=3",
        "http://192.168.1.1/",
        "https://nas.local/annonce",
        "https://marie:secret@agence.example/",
        "https://agence.example:8443/annonce",
        "http://[",
    ],
)
def test_what_is_on_no_public_site_has_no_address(sent):
    assert page_address(sent) is None


def test_an_address_made_to_be_slow_is_read_at_once():
    from time import process_time

    began = process_time()
    for piece in ("a", "utm_", "&", "=", ".", "at_a&", "%"):
        page_address(f"https://agence.example/?{piece * 300_000}")
        page_address(f"https://{piece * 100_000}.example/")
    in_time(process_time() - began, 3)


def test_a_photo_is_on_a_public_site():
    assert is_on_a_site("https://photos.agence.example/1.jpg")
    assert is_on_a_site("https://PHOTOS.Agence-é.example./1.jpg")
    assert not is_on_a_site("http://photos.agence.example/1.jpg")


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.⓪①",
        "192.168.1.②⑤④",
        "nas.ｌｏｃａｌ",
        "nas.𝐥𝐚𝐧",
        "nas.loc\u3164al",  # a letter that no browser draws, nor keeps
        "nas.lo\u200bcal",
        "nas。local",
    ],
)
def test_a_home_network_is_known_however_it_is_written(host):
    """What a browser makes of these letters: « https://127.0.0.⓪① » asks 127.0.0.1."""
    assert not is_on_a_site(f"https://{host}/reboot.jpg")
