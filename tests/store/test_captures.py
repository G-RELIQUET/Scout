import hashlib
import hmac
import sqlite3
from datetime import timedelta

import pytest

from scout.core.capture import Browser, Capture, CaptureStatus
from scout.core.errors import StoreError
from scout.core.listing import Channel, Fact, ListingDraft, Origin
from scout.core.privacy import REMOVED
from scout.store import Store
from scout.store.captures import BROWSERS, MOST_WAITING
from tests.fakes import START

LATER = START + timedelta(minutes=1)
PAGE = "https://www.leboncoin.fr/ad/ventes_immobilieres/2900000001"
SENT, PASTED = Channel.EXTENSION, Channel.PASTE


@pytest.fixture
def store(tmp_path) -> Store:
    return Store.open(tmp_path / "scout.db")


def test_a_page_waits_until_it_is_read(store):
    page = store.captures.add(SENT, "<p>Maison</p>", START, url=PAGE, title="Maison")
    text = store.captures.add(PASTED, "Maison à vendre", LATER)
    assert store.captures.waiting(9, for_claude=False) == [
        Capture(
            id=page, channel=SENT, sent_at=START, url=PAGE, title="Maison", content="<p>Maison</p>"
        ),
        Capture(id=text, channel=PASTED, sent_at=LATER, content="Maison à vendre"),
    ]
    assert [one.id for one in store.captures.waiting(1, for_claude=False)] == [page]


def test_no_contact_detail_is_ever_kept(store, tmp_path):
    """Not even for the minute that it takes to read it."""
    content = '<a href="tel:0612345678">06 12 34 56 78</a> agence@exemple.fr'
    capture = store.captures.add(SENT, content, START, url=PAGE, title="Appelez le 0612345678")
    kept = store.captures.get(capture)
    assert kept.content.count(REMOVED) == 3
    assert kept.title == f"Appelez le {REMOVED}"
    files = b"".join(file.read_bytes() for file in tmp_path.iterdir())
    assert b"12345678" not in files
    assert b"12 34 56 78" not in files
    assert b"exemple.fr" not in files


def test_nothing_of_a_page_is_kept_but_its_listing(store, tmp_path):
    draft = ListingDraft(source="leboncoin", external_id="2900000001", channel=SENT)
    listing = store.listings.save(draft, START).listing
    read = store.captures.add(SENT, "<p>Un long texte</p>", START, url=PAGE)
    odd = store.captures.add(PASTED, "Une recette de cuisine", START)
    store.captures.became(read, listing.id, LATER)
    store.captures.refuse(odd, "Ce texte ne parle d'aucun bien à vendre.", LATER)

    assert store.captures.waiting(9, for_claude=False) == []
    done, refused = store.captures.get(read), store.captures.get(odd)
    assert (done.status, done.listing_id, done.read_at) == (CaptureStatus.READ, listing.id, LATER)
    assert (refused.status, refused.problem) == (
        CaptureStatus.FAILED,
        "Ce texte ne parle d'aucun bien à vendre.",
    )
    assert done.content == refused.content == ""
    assert store.captures.latest(9) == [refused, done]
    files = b"".join(file.read_bytes() for file in tmp_path.iterdir())
    assert b"Un long texte" not in files
    assert b"recette de cuisine" not in files


def test_nor_is_anything_of_a_very_long_one(store, tmp_path):
    """It fills pages of the file, that are given back whole."""
    words = "Une chambre qui donne sur un jardin. "
    page = store.captures.add(SENT, words * 20_000, START, url=PAGE)
    assert words.encode() in b"".join(file.read_bytes() for file in tmp_path.iterdir())
    store.captures.refuse(page, "Non.", LATER)
    assert words.encode() not in b"".join(file.read_bytes() for file in tmp_path.iterdir())


def test_a_refusal_is_shown_however_many_pages_came_after_it(store):
    """Nothing else tells of it, and Scout may have been stopped for days."""
    draft = ListingDraft(source="leboncoin", external_id="2900000001", channel=SENT)
    listing = store.listings.save(draft, START).listing

    sent = [store.captures.add(SENT, f"<p>Maison {n}</p>", START, url=PAGE) for n in range(5)]
    refused, read, waiting, *last = sent
    store.captures.refuse(refused, "Non.", LATER)
    store.captures.leave_to_claude(waiting, "Maison à vendre")
    for capture in (read, *last):
        store.captures.became(capture, listing.id, LATER)
    assert [one.id for one in store.captures.latest(2)] == [*reversed(last), waiting, refused]


def test_the_photos_of_a_page_wait_with_its_words(store):
    """Claude reads words alone: its photos would be lost."""
    photos = ("https://photos.example/1.jpg", "https://photos.example/2.jpg")
    capture = store.captures.add(SENT, "<p>Maison</p>", START, url=PAGE)
    store.captures.leave_to_claude(capture, "Maison. Appelez le 06 12 34 56 78", photos)
    (left,) = store.captures.waiting(9, for_claude=True)
    assert (left.content, left.photos) == (f"Maison. Appelez le {REMOVED}", photos)
    store.captures.refuse(capture, "Non.", LATER)
    assert store.captures.get(capture).photos == store.captures.latest(1)[0].photos == ()


def test_the_same_page_sent_twice_is_read_once(store):
    store.captures.add(SENT, "<p>Maison</p>", START, url=PAGE)
    last = store.captures.add(SENT, "<p>Maison</p>", LATER, url=PAGE)
    assert [one.id for one in store.captures.waiting(9, for_claude=False)] == [last]
    store.captures.refuse(last, "Non.", LATER)
    store.captures.add(SENT, "<p>Maison</p>", LATER, url=PAGE)  # once more, on purpose
    assert len(store.captures.latest(9)) == 2


def test_claude_is_not_asked_twice_about_the_same_words(store):
    """Between two visits of a page, only its code has changed."""
    first, other, last = (
        store.captures.add(SENT, page, START, url=PAGE)
        for page in ("<p id=1>Maison</p>", "<p>Appartement</p>", "<p id=2>Maison</p>")
    )
    for capture, text in ((first, "Maison"), (other, "Appartement"), (last, "Maison")):
        store.captures.leave_to_claude(capture, text)
    assert [one.id for one in store.captures.waiting(9, for_claude=True)] == [other, last]
    store.captures.refuse(other, "Non.", LATER)
    store.captures.leave_to_claude(other, "Maison")  # too late
    assert [one.id for one in store.captures.waiting(9, for_claude=True)] == [last]


def test_what_else_is_sent_from_an_address_is_another_home(store):
    """A site may have a single address for all its pages. And the user may paste the texts of
    several homes with the address of the search that shows them."""
    pages = [store.captures.add(SENT, f"<p>Maison {n}</p>", START, url=PAGE) for n in (1, 2)]
    assert [one.id for one in store.captures.waiting(9, for_claude=False)] == pages
    for page in pages:
        store.captures.refuse(page, "Non.", START)
    where = "https://www.seloger.com/recherche"
    for text, url in [
        ("Maison", where),
        ("Appartement", where),
        ("Maison", where),
        ("Maison", None),
    ]:
        store.captures.add(PASTED, text, START, url=url)
    store.captures.add(SENT, "<p>Maison</p>", START, url=where)
    left = store.captures.waiting(9, for_claude=False)
    assert [(one.content, one.url) for one in left] == [
        ("Appartement", where),
        ("Maison", where),
        ("Maison", None),
        ("<p>Maison</p>", where),
    ]


def test_a_number_is_never_given_twice(store):
    """The page that the user looks at may ask about one that was forgotten meanwhile."""
    first = store.captures.add(SENT, "<p>Maison</p>", START, url=PAGE)
    assert store.captures.add(SENT, "<p>Maison</p>", START, url=PAGE) > first
    assert store.captures.get(first) is None
    chrome = store.browsers.pair("Chrome", "a", "un-secret", START)
    store.browsers.unpair(chrome.id)
    assert store.browsers.pair("Firefox", "b", "un-autre", START).id > chrome.id


def test_what_no_rule_can_read_is_left_to_claude(store):
    ids = [store.captures.add(PASTED, text, START) for text in ("Une", "Deux", "Trois")]
    for one in ids[:2]:
        store.captures.leave_to_claude(one, f"Le texte n° {one}. Appelez le 0612345678")
    assert [one.id for one in store.captures.waiting(9, for_claude=False)] == ids[2:]
    first, second = store.captures.waiting(9, for_claude=True)
    assert (first.id, first.content) == (ids[0], f"Le texte n° {ids[0]}. Appelez le {REMOVED}")
    assert store.waits_for_claude()

    # One that Claude gives no answer about doesn't hold the others up.
    assert [store.captures.in_vain(first.id) for _ in range(2)] == [1, 2]
    assert [one.id for one in store.captures.waiting(9, for_claude=True)] == [second.id, first.id]
    assert store.captures.in_vain(99) == 0
    for one in (first, second):
        store.captures.refuse(one.id, "Non.", LATER)
    assert not store.waits_for_claude()
    store.captures.leave_to_claude(first.id, "Trop tard")
    assert store.captures.get(first.id).content == ""


def test_a_browser_gone_mad_fills_nothing(store):
    for n in range(MOST_WAITING):
        store.captures.add(SENT, "<p>Maison</p>", START, url=f"{PAGE}{n}")
    with pytest.raises(StoreError, match="200 envois attendent"):
        store.captures.add(SENT, "<p>Maison</p>", START, url=PAGE)
    store.captures.add(SENT, "<p>Maison</p>", START, url=f"{PAGE}0")  # it takes the place of one


def test_what_was_read_long_ago_is_forgotten_and_not_its_listing(store):
    draft = ListingDraft(
        source="pap",
        external_id="r400000001",
        channel=SENT,
        facts=(Fact("price", 200_000, Origin.FIELD),),
    )
    listing = store.listings.save(draft, START).listing
    capture = store.captures.add(SENT, "<p>Maison</p>", START, url=PAGE)
    store.captures.became(capture, listing.id, START)
    waiting = store.captures.add(PASTED, "Maison", START)
    assert store.captures.forget_before(LATER) == 1
    assert [one.id for one in store.captures.latest(9)] == [waiting]
    assert store.listings.get(listing.id) is not None


def test_a_browser_is_known_by_its_token_alone(store, tmp_path):
    chrome = store.browsers.pair("Chrome sur Mac", "a", "un-secret", START)
    assert chrome == Browser(id=chrome.id, name="Chrome sur Mac", paired_at=START)
    assert store.browsers.holds("un-secret") == chrome.id
    assert store.browsers.holds("un-autre") is None
    assert store.browsers.holds("") is None
    assert store.browsers.holds("\udcff") is None
    store.browsers.has_sent(chrome.id, LATER)
    assert store.browsers.all() == [
        Browser(id=chrome.id, name="Chrome sur Mac", paired_at=START, last_sent_at=LATER)
    ]
    assert b"un-secret" not in b"".join(file.read_bytes() for file in tmp_path.iterdir())

    store.browsers.unpair(chrome.id)
    assert store.browsers.holds("un-secret") is None
    assert store.browsers.all() == []


def test_only_who_holds_a_token_makes_the_same_proof_as_scout(store):
    assert store.browsers.proofs("une question") == []
    store.browsers.pair("Chrome", "a", "un-secret", START)
    edge = store.browsers.pair("Edge", "b", "un-autre", START)

    def proof(token: str, asked: str) -> str:
        """As the extension writes it."""
        return hmac.digest(hashlib.sha256(token.encode()).digest(), asked.encode(), "sha256").hex()

    for asked in ("une question", "une autre", "é\n🌳"):
        assert store.browsers.proofs(asked) == [proof("un-secret", asked), proof("un-autre", asked)]
    assert len(store.browsers.proofs("\udcff")) == 2
    store.browsers.unpair(edge.id)
    assert store.browsers.proofs("une question") == [proof("un-secret", "une question")]


def test_the_browser_silent_for_longest_leaves_its_place(store):
    pairs = [
        store.browsers.pair("Chrome", f"extension-{n}", f"secret-{n}", START + timedelta(hours=n))
        for n in range(BROWSERS)
    ]
    store.browsers.has_sent(pairs[0].id, START + timedelta(days=1))
    new = store.browsers.pair("Un de plus", "extension-9", "secret-9", START + timedelta(days=2))
    assert [one.id for one in store.browsers.all()] == [
        *(one.id for one in pairs if one is not pairs[1]),
        new.id,
    ]
    assert store.browsers.holds("secret-1") is None


def test_the_browser_just_paired_never_leaves_its_place(store):
    """The clock of a computer may go back: the page has just said « C'est relié »."""
    for n in range(BROWSERS):
        store.browsers.pair("Chrome", f"extension-{n}", f"secret-{n}", LATER)
    new = store.browsers.pair("Un de plus", "extension-9", "secret-9", START)
    assert store.browsers.holds("secret-9") == new.id
    assert len(store.browsers.all()) == BROWSERS


def test_a_browser_paired_again_is_there_once(store):
    before = store.browsers.pair("Chrome sur Mac", "a", "un-secret", START)
    other = store.browsers.pair("Chrome sur Mac", "b", "un-autre", START)
    again = store.browsers.pair("Chrome sur Mac", "a", "un-neuf", LATER)
    assert before.id not in [one.id for one in store.browsers.all()]
    assert [one.id for one in store.browsers.all()] == [other.id, again.id]
    assert store.browsers.holds("un-secret") is None
    assert store.browsers.holds("un-neuf") == again.id


def test_two_browsers_of_the_same_name_are_told_apart(store):
    def pair(extension: str, name: str = "Chrome sur Mac") -> str:
        return store.browsers.pair(name, extension, f"secret-{extension}", START).name

    assert [pair(one) for one in "abc"] == [
        "Chrome sur Mac",
        "Chrome sur Mac (2)",
        "Chrome sur Mac (3)",
    ]
    assert pair("d", "Edge sur Mac") == "Edge sur Mac"
    assert (pair("b"), pair("a")) == ("Chrome sur Mac (2)", "Chrome sur Mac"), "as before"


def test_two_browsers_never_share_a_token(store):
    store.browsers.pair("Chrome", "a", "un-secret", START)
    with pytest.raises(StoreError) as caught:
        store.browsers.pair("Firefox", "b", "un-secret", START)
    assert isinstance(caught.value.__cause__, sqlite3.IntegrityError)
