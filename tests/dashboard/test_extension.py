"""The extension in a real browser: a click on its icon, what it says, and what Scout then holds.

The sites are invented. They are served from this computer under public names, and the browser can
reach nothing else.
"""

import hashlib
import hmac
import json
import shutil
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx2
import pytest

from scout.core.errors import SoldError
from scout.dashboard.app import EXTENSION
from scout.search.local.anypage import UNSEEN, read_any
from scout.search.sources.base import Page
from tests.browser import Browser, find
from tests.dashboard.pages import served, until

AGENCY, NETWORK = "http://www.agence.example", "http://www.laforet.com"
HTML, PDF = "text/html; charset=utf-8", "application/pdf"

PAIRED = (
    "C'est relié",
    "Quand une annonce vous intéresse sur un site, cliquez sur cette icône : Scout la reçoit"
    " aussitôt.",
)
TO_PAIR = (
    "Reliez d'abord Scout",
    "Ouvrez votre tableau de bord, la page où Scout montre vos annonces, puis cliquez de"
    " nouveau sur cette icône. Une seule fois suffit.",
)
SENT = (
    "C'est envoyé",
    "Annonce reçue. Scout la lit : une minute environ. Dans votre tableau de bord, « Ajouter une"
    " annonce » dira ce qu'elle devient.",
)
SENT_AS_TEXT = (
    SENT[0],
    SENT[1] + " Cette page est très longue : seul son texte est parti, sans ses photos.",
)
NOTHING_TO_SEND = (
    "Rien à envoyer ici",
    "Scout ne peut pas lire cette page. Ouvrez l'annonce d'un bien à vendre, attendez qu'elle"
    " s'affiche, puis recommencez.",
)
SILENT = (
    "Scout ne répond pas",
    "Rouvrez votre tableau de bord : tapez « scout start » dans un terminal. Quand il"
    " s'affiche, cliquez de nouveau sur cette icône.",
)
TO_PAIR_AGAIN = (
    "À relier de nouveau",
    "Ce navigateur n'est plus relié à Scout. Ouvrez votre tableau de bord, puis cliquez de nouveau"
    " sur cette icône.",
)
NOT_SCOUT = (
    "Scout ne répond pas",
    "Si cette page est votre tableau de bord, rechargez-la, puis cliquez de nouveau sur cette"
    " icône.",
)

HOME = "<!doctype html><title>Maison à Rezeville</title><h1>Maison</h1><p>250 000 €</p>"

OTHERS = {
    "/autre/api/pages": (200, {}),
    "/plein/api/pages": (413, {"message": "Trop long."}),
    "/imite/api/proofs": (200, {"proofs": ["0" * 64]}),
    "/imite/api/pages": (200, {"message": "Annonce reçue."}),
    "/vide/api/proofs": (200, None),
}
"""What programs that are not Scout answer. Any other sends elsewhere what it is given."""
KNOW_THE_TOKEN = ("/autre/api/proofs", "/plein/api/proofs")

ASKED_ELSEWHERE = """performance.getEntriesByType("resource").map(({ name }) => name)
    .filter((name) => !name.startsWith(origin))"""
"""What a page has asked of others than itself, whatever came of it."""


class _Answers(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.server.asked.append(self.path)
        kind, page = self.server.pages.get(self.path.partition("?")[0], (HTML, ""))
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(page.encode())
        if self.path == "/sans-fin":
            self.wfile.flush()
            self.server.closed.wait(60)

    do_OPTIONS = do_GET  # a browser asks first whether it may send elsewhere

    def do_POST(self) -> None:
        """As another program would, that has taken the place of Scout."""
        given = self.rfile.read(int(self.headers["content-length"])).decode()
        self.server.given.append(f"{self.path} {self.headers['authorization']} {given}")
        if self.path.startswith("/muet"):
            self.server.closed.wait(60)
        status, answer = OTHERS.get(self.path, (307, {}))
        if self.path in KNOW_THE_TOKEN:
            status, answer = 200, {"proofs": [self.proof(json.loads(given)["asked"])]}
        if self.path == "/relais/api/proofs":
            status, answer = 200, self.server.relay(given)
        self.send_response(status)
        self.send_header("location", f"{AGENCY}/ailleurs")
        self.end_headers()
        self.wfile.write(json.dumps(answer).encode())

    def proof(self, asked: str) -> str:
        key, words = hashlib.sha256(b"x").digest(), f"{self.headers['host']} {asked}"
        return hmac.digest(key, words.encode(), "sha256").hex()

    def log_message(self, *_: object) -> None:
        pass


class Sites(ThreadingHTTPServer):
    """Whatever their name. ``asked`` holds what browsers have asked them, ``given`` what they
    have sent. ``relay`` asks the real Scout in the place of one of them."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Answers)
        self.pages: dict[str, tuple[str, str]] = {}
        self.asked: list[str] = []
        self.given: list[str] = []
        self.relay: Callable[[str], Any] = json.loads
        self.closed = threading.Event()
        self.here = f"http://127.0.0.1:{self.server_port}"

    def handle_error(self, *_: object) -> None:
        """A browser that hangs up is no news."""


class Extended(Browser):
    """A browser with an extension, whose icon can be clicked."""

    def install(self, folder: Path = EXTENSION) -> None:
        """As after its download: it remembers nothing."""
        with self._itself():
            for one in self.ask("Extensions.getExtensions")["extensions"]:
                self.ask("Extensions.uninstall", id=one["id"])
            self.extension = self.ask("Extensions.loadUnpacked", path=str(folder))["id"]

    @contextmanager
    def popup(self) -> Iterator[None]:
        """What follows happens in the popup that a click opens. It is closed at the end."""
        self._behind, address = self._session, self.run("document.URL")
        with self._itself():
            tab = self._target("tab", address)
            self.ask("Extensions.triggerAction", id=self.extension, targetId=tab)
            popup = self._target("page", f"chrome-extension://{self.extension}/")
            attached = self.ask("Target.attachToTarget", targetId=popup, flatten=True)
            self._session = attached["sessionId"]
            for domain in ("Page", "Runtime", "Log"):
                self.ask(f"{domain}.enable")
            try:
                yield
            finally:
                self._session = None
                self.ask("Target.closeTarget", targetId=popup)

    def click_the_icon(self) -> tuple[str, str]:
        """The title and the sentence of the popup, once it has an answer."""
        with self.popup():
            return self.answer()

    def answer(self) -> tuple[str, str]:
        self.wait("document.querySelector('[role=status]:not(.waiting)')")
        return self.text("h1"), self.text("[role=status] p")

    def run_behind(self, expression: str) -> Any:
        """In the page that the popup covers."""
        popup, self._session = self._session, self._behind
        try:
            return self.run(expression)
        finally:
            self._session = popup

    def show(self, address: str, ends: bool = True) -> None:
        """A page that is not one of Scout: see ``go``."""
        self._change(address)
        if ends:
            # Those of the browser itself are heavy: a busy computer takes its time.
            self.wait("document.readyState === 'complete'", 90)

    def _target(self, kind: str, address: str) -> str:
        """What the browser calls the first tab, or page, at an address that begins so."""

        def there() -> list[str]:
            seen = self.ask("Target.getTargets", filter=[{"type": kind}])["targetInfos"]
            return [one["targetId"] for one in seen if one["url"].startswith(address)]

        until(there, f"no {kind} at {address}")
        return there()[0]

    @contextmanager
    def _itself(self) -> Iterator[None]:
        """For the orders that are not about a page."""
        page, self._session = self._session, None
        try:
            yield
        finally:
            self._session = page


@pytest.fixture(scope="module")
def sites() -> Iterator[Sites]:
    with Sites() as sites:
        thread = threading.Thread(target=sites.serve_forever)
        thread.start()
        yield sites
        sites.closed.set()
        sites.shutdown()
        thread.join(20)


@pytest.fixture(scope="module")
def browser(sites, tmp_path_factory) -> Iterator[Extended]:
    program = find()
    if program is None:
        pytest.skip("needs Chrome, Chromium or Edge, on macOS or Linux")
    names = "".join(f"MAP {one[7:]} {sites.here[7:]}, " for one in (AGENCY, NETWORK))
    try:
        browser = Extended(
            program,
            tmp_path_factory.mktemp("browser"),
            "--enable-unsafe-extension-debugging",
            f"--host-resolver-rules={names}MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
            # Real sites are secure. These stand for them, without a certificate.
            f"--unsafely-treat-insecure-origin-as-secure={AGENCY},{NETWORK}",
        )
    except TimeoutError:
        pytest.skip("the browser does not start on this computer")
    try:
        browser.install()
        browser.click_the_icon()
    except AssertionError as error:
        browser.close()
        if "wasn't found" in str(error):  # one of the orders
            pytest.skip("this browser is too old to be told to click an icon")
        raise
    yield browser
    browser.close()


@pytest.fixture
def page(page, sites) -> Extended:
    sites.pages.clear()
    sites.asked.clear()
    sites.given.clear()
    sites.pages["/annonce/12"] = (HTML, HOME)
    page.install()
    return page


def pair(page, address) -> None:
    page.go(address)
    assert page.click_the_icon() == PAIRED


def remember(page, server, token: str = "x") -> None:
    """From its popup: as if it had been paired there."""
    page.run(f"chrome.storage.local.set({{ server: '{server}', token: '{token}' }})")


def install_with(page, folder, patiences: dict[str, str]) -> None:
    """The extension once more, with some of its patiences, in milliseconds, changed."""
    shutil.copytree(EXTENSION, folder)
    code = (folder / "popup.js").read_text(encoding="utf-8")
    for written, instead in patiences.items():
        assert code.count(written) == 1
        code = code.replace(written, instead)
    (folder / "popup.js").write_text(code, encoding="utf-8")
    page.install(folder)


def held(store) -> list[tuple[str, str]]:
    """What Scout has yet to read: the address and the content of each page."""
    return [(one.url, one.content) for one in store.captures.waiting(9, for_claude=False)]


def test_a_click_on_scout_pairs_a_browser_once(page, store):
    page.show(f"{AGENCY}/annonce/12")
    assert page.click_the_icon() == TO_PAIR
    with served(store) as address:
        pair(page, address)
        (known,) = store.browsers.all()
        assert known.name.startswith(("Chrome sur ", "Chromium sur ", "Edge sur "))
        with page.popup():
            assert page.answer() == PAIRED
            assert page.run("document.querySelector('h1').innerText") == "C’est relié"
        assert len(store.browsers.all()) == 1
        page.show(f"{AGENCY}/annonce/12")
        assert page.click_the_icon() == SENT
    assert page.said == []


#: Asked by the popup after what its click asks, so done after it.
AFTER_THE_CLICK = """
  chrome.tabs.query({ active: true, currentWindow: true }).then(([{ id }]) =>
    chrome.scripting.executeScript({ target: { tabId: id }, func: () => true })).then(() => true)
"""


def test_a_popup_closed_too_early_leaves_no_second_browser(page, store, tmp_path):
    # However slow this computer, the first click still waits when the second one comes.
    install_with(page, tmp_path / "extension", {"5_000": "60_000", "10_000": "60_000"})
    with served(store) as address:
        page.go(address)
        page.run(
            """{
              const { fetch } = window, held = new Promise((go) => { window.release = go; });
              window.asked = [];
              window.fetch = async (path, about) => {
                if (about?.method === "POST" && window.asked.push(path)) await held;
                return fetch(path, about);
              };
            }"""
        )
        with page.popup():
            until(lambda: page.run_behind("asked.length"), "nothing was asked")
        with page.popup():
            until(lambda: page.run("document.readyState") == "complete", "no popup")
            page.run(AFTER_THE_CLICK)
            page.run_behind("release()")
            assert page.answer() == PAIRED
        assert page.run("asked") == ["/api/browsers"], "the second click asked again"
        assert len(store.browsers.all()) == 1
        page.show(f"{AGENCY}/annonce/12")
        assert page.click_the_icon() == SENT


def test_scout_says_why_a_browser_is_not_paired(page, store):
    with served(store) as address:
        page.show(address.partition("#")[0])  # without its key
        assert page.click_the_icon() == (
            "Pas encore relié",
            "Cette page n'est plus reliée à Scout. Dans un terminal, tapez « scout start » :"
            " elle s'ouvrira à nouveau.",
        )
    assert store.browsers.all() == []


def test_another_program_does_not_learn_what_scout_gave(page, store, sites):
    """Not even at the address of Scout, once it has stopped."""
    listening = (
        "document.addEventListener('scout-pair', ({ detail }) => { window.heard = detail; })"
    )
    sites.pages["/autre"] = (HTML, f"<script>{listening}</script>")
    with served(store) as address:
        pair(page, address)
    page.show(f"{sites.here}/autre")
    with page.popup():
        remember(page, sites.here, "un-secret")
        until(lambda: page.run_behind("window.heard"), "the page heard nothing")
        named = page.run("chrome.storage.local.get('extension').then((held) => held.extension)")
    heard = json.loads(page.run("heard"))
    assert heard.keys() == {"name", "extension"}
    assert (heard["extension"], len(named)) == (named, 36)


FULL = """<!doctype html>
<html lang="fr"><head><title>Maison à Rezeville</title>
<style>.intrus { color: red }</style>
<script>window.account = "intrus"</script>
<script type="application/ld+json">{"@type": "House", "name": "Maison à Rezeville"}</script>
</head><body><!-- intrus --><!-- intrus -->
<h1>Maison</h1><img src="/photo.jpg" alt="La maison">
<p>250 000 €, 120 m². Téléphone : 06 12 34 56 78</p><p hidden>Un jardin 🌳</p>
<svg><text>intrus</text></svg><iframe src="/intrus"></iframe><noscript>intrus</noscript>
<template><p>intrus</p></template><canvas>intrus</canvas><video src="/intrus.mp4"></video>
<audio src="/intrus.mp3"></audio><object data="/intrus.pdf">intrus</object><embed src="/intrus.pdf">
<form action="/visite"><input value="intrus"><textarea>intrus</textarea>
<select><option>intrus</option></select><div contenteditable>intrus</div></form>
<p contenteditable="false">Un garage</p>
</body></html>"""


def test_scout_receives_the_page_without_what_is_not_the_listing(page, store, sites):
    sites.pages["/annonce/12"] = (HTML, FULL)
    with served(store) as address:
        pair(page, address)
        page.show(f"{AGENCY}/annonce/12?utm_source=lettre")
        page.run("document.querySelector('p').append('\\ud83c')")  # half of an emoji
        with page.popup():
            assert page.answer() == SENT
            scout = address.partition("/#")[0]
            assert page.run(ASKED_ELSEWHERE) == [f"{scout}/api/proofs", f"{scout}/api/pages"]
    (sent,) = store.captures.waiting(9, for_claude=False)
    assert (sent.url, sent.title) == (f"{AGENCY}/annonce/12", "Maison à Rezeville")
    assert "".join(sent.content.split("\n")) == (
        '<html lang="fr"><head><title>Maison à Rezeville</title>'
        '<script type="application/ld+json">{"@type": "House", "name": "Maison à Rezeville"}'
        '</script></head><body><h1>Maison</h1><img src="/photo.jpg" alt="La maison">'
        "<p>250 000 €, 120 m². Téléphone : [coordonnées retirées]\N{REPLACEMENT CHARACTER}</p>"
        f'<p hidden="" {UNSEEN}="">Un jardin 🌳</p><form action="/visite"></form>'
        '<p contenteditable="false">Un garage</p></body></html>'
    )
    assert page.said == []


NOTICES = """<!doctype html><title>Maison à Nantes</title><style>{styles}</style>
<h1>Maison 5 pièces à Nantes (44000)</h1><p>300 000 €</p><p>Surface habitable : 112 m²</p>
<p>Cette maison claire donne sur un jardin arboré, à deux pas du tramway.</p>
<div class="window"> <p>Cette annonce n'est plus disponible.</p> </div>
<p class="veiled">Vendu</p><p class="faded">Sous compromis</p>"""
HIDE = ".window { display: none } .veiled { visibility: hidden } .faded { opacity: 0 }"


@pytest.mark.parametrize("styles", ["", HIDE], ids=["seen", "hidden"])
def test_a_notice_that_nobody_sees_does_not_make_a_home_sold(page, store, sites, styles):
    """Only the browser knows what the styles of a page hide."""
    sites.pages["/annonce/12"] = (HTML, NOTICES.format(styles=styles))
    with served(store) as address:
        pair(page, address)
        page.show(f"{AGENCY}/annonce/12")
        assert page.click_the_icon() == SENT
    (sent,) = store.captures.waiting(9, for_claude=False)
    shown = Page(sent.url, sent.content)
    if styles:
        assert sent.content.count(UNSEEN) == 3
        assert read_any(shown, source="essai", external_id="12").known.price == 300_000
    else:
        assert UNSEEN not in sent.content
        with pytest.raises(SoldError):
            read_any(shown, source="essai", external_id="12")


def test_the_page_of_the_user_does_not_feel_it(page, store, sites):
    sites.pages["/annonce/12"] = (
        HTML,
        """<!doctype html><title>Maison</title><link rel="icon" href="data:,">
        <my-photo>Maison</my-photo><img src="/photo.jpg">
        <script>
          window.born = window.changes = 0;
          customElements.define("my-photo", class extends HTMLElement {
            constructor() { super(); born += 1; }
          });
          new MutationObserver((seen) => { changes += seen.length; }).observe(document, {
            subtree: true, childList: true, attributes: true, characterData: true,
          });
        </script>""",
    )
    with served(store) as address:
        pair(page, address)
        page.show(f"{AGENCY}/annonce/12")
        shown, asked = page.run("document.documentElement.outerHTML"), sites.asked.copy()
        assert page.click_the_icon() == SENT
        assert page.run("[born, changes]") == [1, 0]
        assert page.run("document.documentElement.outerHTML") == shown
    assert sites.asked == asked == ["/annonce/12", "/photo.jpg"]


def test_a_page_is_not_sent_twice_until_it_changes(page, store):
    with served(store) as address:
        pair(page, address)
        page.show(f"{AGENCY}/annonce/12")
        assert page.click_the_icon() == SENT
        (first,) = store.captures.latest(9)
        assert page.click_the_icon() == (
            "Déjà envoyée",
            "Scout a reçu cette page il y a un instant.",
        )
        assert store.captures.latest(9) == [first]
        with page.popup():  # a minute later
            page.run(
                "chrome.storage.session.get('sent').then(({ sent }) =>"
                " chrome.storage.session.set({ sent: { ...sent, at: sent.at - 60_000 } }))"
            )
        assert page.click_the_icon() == SENT
        page.run("document.querySelector('p').textContent = '240 000 €'")
        page.run("document.title = 'M'.repeat(299) + '🌳'")  # Scout takes 300 letters: half of it
        assert page.click_the_icon() == SENT
    before, last = store.captures.waiting(9, for_claude=False)
    assert ("250 000 €" in before.content, "240 000 €" in last.content) == (True, True)
    assert last.title == "M" * 299 + "\N{REPLACEMENT CHARACTER}"


def test_a_popup_closed_before_the_answer_loses_nothing_and_doubles_nothing(page, store):
    with served(store) as address:
        pair(page, address)
        page.show(f"{AGENCY}/annonce/12")
        with page.popup():
            until(lambda: store.captures.latest(1), "nothing was sent")
        page.click_the_icon()
    assert [url for url, _ in held(store)] == [f"{AGENCY}/annonce/12"]


def test_a_page_too_long_is_sent_as_text(page, store, sites):
    sites.pages["/annonce/12"] = (
        HTML,
        f"""<!doctype html><title>Maison</title><h1 data-long="{"a" * 2_000_000}">Maison</h1>
        <p>Prix &lt; 300 000 € &amp; jardin<br>120 m²</p><p hidden>caché</p>
        <div contenteditable><p>Ma question</p></div><textarea>Mon numéro</textarea>""",
    )
    # Few enough letters, but too heavy for Scout: three bytes each.
    sites.pages["/annonce/13"] = (HTML, f'<h1 data-long="{"€" * 1_700_000}">Appartement</h1>')
    sites.pages["/annonce/14"] = (HTML, f"<p>{'€' * 2_000_001}")
    with served(store) as address:
        pair(page, address)
        for number in (12, 13, 14):
            page.show(f"{AGENCY}/annonce/{number}")
            assert page.click_the_icon() == SENT_AS_TEXT
    house, flat, endless = (content for _, content in held(store))
    assert house == "<p>Maison</p><p>Prix &#60; 300 000 € &#38; jardin</p><p>120 m²</p>"
    assert flat == "<p>Appartement</p>"
    assert (endless[:5], len(endless)) == ("<p>€€", 1_000_000)


def test_a_page_with_an_endless_address_is_to_be_pasted(page, store):
    """Scout takes 4,000 letters at most."""
    listing = f"{AGENCY}/annonce/12?suivi="
    with served(store) as address:
        pair(page, address)
        page.show(listing.ljust(4_001, "a"))
        assert page.click_the_icon() == (
            "Adresse trop longue",
            "Scout ne peut pas recevoir cette page. Copiez le texte de l'annonce, puis collez-le"
            " dans « Ajouter une annonce », sur votre tableau de bord.",
        )
        assert held(store) == []
        page.show(listing.ljust(4_000, "a"))
        assert page.click_the_icon() == SENT


def test_a_site_whose_conditions_forbid_it_sends_nothing(page, store):
    with served(store) as address:
        pair(page, address)
        page.show(f"{NETWORK}/annonce/12")
        assert page.click_the_icon() == (
            "Pas sur ce site",
            "Les conditions de ce site interdisent de copier ses annonces. Scout n'en garde rien.",
        )
    assert held(store) == []


def test_a_browser_that_was_sent_away_is_paired_again(page, store):
    with served(store) as address:
        pair(page, address)
        page.show(f"{AGENCY}/annonce/11")
        assert page.click_the_icon() == SENT
        store.browsers.unpair(store.browsers.all()[0].id)
        page.show(f"{AGENCY}/annonce/12")
        assert page.click_the_icon() == TO_PAIR_AGAIN
        ((url, _),) = held(store)
        assert url == f"{AGENCY}/annonce/11"
        page.go(f"{address.partition('/#')[0]}/ajouter")
        assert page.click_the_icon() == PAIRED
        page.show(f"{AGENCY}/annonce/11")
        assert page.click_the_icon() == SENT


def test_scout_is_stopped(page, store):
    with served(store) as address:
        pair(page, address)
    page.show(f"{AGENCY}/annonce/12")
    assert page.click_the_icon() == SILENT


def test_what_the_browser_keeps_for_itself(page, store, sites):
    sites.pages["/plan.pdf"] = (PDF, "%PDF-1.4")
    with served(store) as address:
        pair(page, address)
        for shown in ("chrome://version", f"{AGENCY}/plan.pdf"):
            page.show(shown)
            assert page.click_the_icon() == NOTHING_TO_SEND
    assert held(store) == []


def test_a_program_that_is_not_scout_is_not_waited_for(page, sites, tmp_path):
    install_with(page, tmp_path / "extension", {"5_000": "50"})
    page.show(f"{sites.here}/annonce/12")
    assert page.click_the_icon() == NOT_SCOUT


def test_a_page_that_never_ends_is_not_waited_for(page, sites, tmp_path):
    install_with(page, tmp_path / "extension", {"10_000": "100"})
    page.show(f"{AGENCY}/annonce/12")
    with page.popup():  # a click here gives access to the next pages of this site
        remember(page, sites.here)
    sites.pages["/sans-fin"] = (HTML, HOME)
    page.show(f"{AGENCY}/sans-fin", ends=False)
    assert page.click_the_icon() == NOTHING_TO_SEND


def test_an_answer_that_never_comes_is_not_waited_for(page, sites, tmp_path):
    install_with(page, tmp_path / "extension", {"30_000": "300"})
    page.show(f"{AGENCY}/annonce/12")
    with page.popup():
        remember(page, f"{sites.here}/muet")
    assert page.click_the_icon() == SILENT


def test_a_long_wait_is_explained(page, sites, tmp_path):
    """Closed before Scout has answered, the window sends nothing."""
    install_with(page, tmp_path / "extension", {"}, 4_000)": "}, 200)"})
    page.show(f"{AGENCY}/annonce/12")
    with page.popup():
        assert page.answer() == TO_PAIR
        page.run("new Promise((done) => setTimeout(done, 400))")
        assert page.answer() == TO_PAIR, "an answer stays"
        remember(page, f"{sites.here}/muet")
    with page.popup():
        page.wait_for("C'est plus long que d'habitude. Gardez cette fenêtre ouverte.")
        assert page.text("h1") == "Un instant…"


@pytest.mark.parametrize(
    ("place", "said"),
    [("ailleurs", SILENT), ("vide", SILENT), ("imite", TO_PAIR_AGAIN), ("relais", TO_PAIR_AGAIN)],
)
def test_whoever_takes_the_place_of_scout_is_given_nothing(page, store, sites, place, said):
    """Not the page, nor the token. One of them even asks the real Scout, which has moved."""
    with served(store) as address:
        pair(page, address)
        scout = address.partition("/#")[0]

        def relay(given: str) -> Any:
            about = {"origin": f"chrome-extension://{page.extension}"}
            answer = httpx2.post(f"{scout}/api/proofs", json=json.loads(given), headers=about)
            assert len(answer.json()["proofs"]) == 1
            return answer.json()

        sites.relay = relay
        page.show(f"{AGENCY}/annonce/12")
        with page.popup():
            page.run(f"chrome.storage.local.set({{ server: '{sites.here}/{place}' }})")
        assert page.click_the_icon() == said
    (asked,) = sites.given
    path, token, words = asked.split(" ", 2)
    assert (path, token) == (f"/{place}/api/proofs", "None")
    assert json.loads(words).keys() == {"asked"}
    assert "/ailleurs" not in sites.asked


def test_another_answer_than_one_of_scout_ends_there(page, sites):
    page.show(f"{AGENCY}/annonce/12")
    for place, said in (("autre", SILENT), ("plein", ("Pas envoyée", "Trop long."))):
        with page.popup():
            remember(page, f"{sites.here}/{place}")
        assert page.click_the_icon() == said
        assert sites.given[-1].startswith(f"/{place}/api/pages Bearer x ")


def test_its_letters_are_as_large_as_those_of_the_dashboard(page):
    """Chrome gives smaller ones to the pages of an extension."""
    page.show(f"{AGENCY}/annonce/12")
    with page.popup():
        page.answer()
        size = "getComputedStyle(document.querySelector({!r})).fontSize"
        assert page.run(size.format("[role=status] p")) == page.run(size.format("html"))


def test_each_browser_has_a_name(page):
    def called(*brands, platform="", agent=""):
        data = {"brands": [{"brand": brand} for brand in brands], "platform": platform}
        told = json.dumps({"userAgentData": data if brands else None, "userAgent": agent})
        return page.run(f"import('/popup.js').then(({{ nameOf }}) => nameOf({told}))")

    firefox = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:150.0) Gecko/20100101 Firefox/150.0"
    page.show(f"{AGENCY}/annonce/12")
    with page.popup():
        chromium = ("Chromium", "Not/A)Brand")
        assert called(*chromium, "Google Chrome", platform="macOS") == "Chrome sur Mac"
        assert called(*chromium, "Microsoft Edge", platform="Windows") == "Edge sur Windows"
        assert called(*chromium, "Brave", platform="Linux") == "Brave sur Linux"
        assert called(*chromium, "Opera", platform="Windows") == "Opera sur Windows"
        assert called(*chromium, platform="Linux") == "Chromium sur Linux"
        assert called(*chromium, "Google Chrome", platform="Chrome OS") == "Chrome"
        assert called(agent=firefox) == "Firefox sur Mac"
        assert called(agent="") == "Navigateur"


def test_the_browser_finds_nothing_wrong_with_it(page, store):
    """In its own page of the extensions, where whoever installs one looks first."""
    page.show("chrome://extensions")
    page.run("chrome.developerPrivate.updateProfileConfiguration({ inDeveloperMode: true })")
    page.install()
    with served(store) as address:
        pair(page, address)
        page.show(f"{AGENCY}/annonce/12")
        assert page.click_the_icon() == SENT
    page.show("chrome://extensions")
    about = f"chrome.developerPrivate.getExtensionInfo('{page.extension}')"
    seen = page.run(f"{about}.then((told) => [told.name, told.manifestErrors, told.runtimeErrors])")
    assert seen == ["Scout", [], []]
    assert page.said == []
