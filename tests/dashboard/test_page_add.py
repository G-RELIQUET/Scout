"""The page « Ajouter » in a real browser: a listing pasted by hand, the extension of the browser,
and what came of each send."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from itertools import product
from uuid import NAMESPACE_URL, uuid5

import pytest

from scout.core.listing import Channel
from scout.core.state import LoopStatus, PauseReason
from scout.store import Store
from tests.browser import Browser, plain
from tests.dashboard.pages import served, until
from tests.fakes import START, a_listing

TEXT = (
    "Maison de 5 pièces à Rezeville, 289 000 €. 118 m² sur un terrain de 420 m², quatre chambres,"
    " garage et cave."
)
ADDRESS = "https://agence.example/bien/12"
RECEIVED = "Annonce reçue. Scout la lit : une minute environ."
SOON = "Scout la lira dans la minute."
NOTHING = "Rien pour l'instant. Ce que vous enverrez s'affichera ici."
TOO_SHORT = "Collez toute l'annonce : son prix, sa surface, sa ville et sa description."
TOO_LONG = "Ce texte est trop long pour une seule annonce. Ne collez que celle qui vous intéresse."
NOT_AN_ADDRESS = (
    "Cette adresse n'est pas complète. Copiez-la dans la barre d'adresse de votre navigateur, ou"
    " laissez ce champ vide."
)
HOSTILE = "<img src=x onerror=\"document.title='pris'\"><script>document.title='pris'</script>"

SENDER = "form .main"
TITLES = ".sends h3"
OUTCOMES = ".sends .outcome"
BROWSERS = ".extension h3"
SAID, ALARM = ".say [role=status]", ".say [role=alert]"
ALOUD = "p[role=status].hidden-text"  # only for a screen reader
FOCUS = "document.activeElement"
VALUES = "[...document.querySelectorAll('textarea, input')].map((one) => one.value)"
NOW = "document.dispatchEvent(new Event('visibilitychange'))"  # everything is asked for at once
LEAVING_ASKS = "!dispatchEvent(new Event('beforeunload', { cancelable: true }))"

ASKED = """
    window.asked = [];
    window.broken = [];
    {
        const asks = window.fetch;
        window.fetch = async (address, ...rest) => {
            const question = `${rest[0].method} ${address}`;
            asked.push(question);
            if (broken.includes(question)) {
                const answer = { message: `En panne : ${address}`, problems: [] };
                return new Response(JSON.stringify(answer), { status: 500 });
            }
            const told = await asks(address, ...rest);
            if (window.stopped && address === "/api/status") {
                return new Response(JSON.stringify({ ...(await told.json()), alive: false }));
            }
            if (window.hold === question) await new Promise((go) => (window.release = go));
            return told;
        };
    }
"""
"""What the page asks the server for. A question of ``broken`` fails, the answer to ``hold`` waits
for ``release``, and Scout can be ``stopped``."""

OFTEN = """
    const waits = window.setTimeout;
    window.setTimeout = (action, delay, ...rest) =>
        waits(action, delay === 10_000 ? 100 : delay, ...rest);
"""
"""The page asks how Scout is doing ten times a second, and not every ten seconds."""


@contextmanager
def opened(page: Browser, store: Store, before: str = "") -> Iterator[str]:
    """« Ajouter » on this database, once the page knows how Scout is doing, and its address.

    ``before``: what the page runs before anything else.
    """
    source = ASKED + before
    script = page.ask("Page.addScriptToEvaluateOnNewDocument", source=source)["identifier"]
    try:
        with served(store) as address:
            page.go(address.replace("#", "ajouter#"))
            page.wait("document.querySelector('.state').dataset.state")
            page.wait("!document.querySelector('main').textContent.includes('En attente.')")
            page.run("document.fonts.ready.then(() => null)")  # before any place is measured
            yield address.partition("#")[0] + "ajouter"
    finally:
        page.ask("Page.removeScriptToEvaluateOnNewDocument", identifier=script)


def send(store: Store, title: str = "", *, url: str | None = ADDRESS, minutes: int = 0) -> int:
    """What the extension sends, or a text pasted by hand when it has no address."""
    channel = Channel.EXTENSION if url else Channel.PASTE
    sent_at = START + timedelta(minutes=minutes)
    # The same page or the same text, sent again, would take the place of the first.
    url, text = (f"{url}?{minutes}", TEXT) if url else (None, f"{TEXT} Envoi {minutes}.")
    return store.captures.add(channel, text, sent_at, url=url, title=title)


def became(store: Store, capture: int, title: str) -> int:
    """The loop has read it. Returns its property."""
    draft = a_listing(options={"external_id": f"envoi-{capture}", "title": title})
    listing = store.listings.save(draft, START, whole_page=True).listing
    store.captures.became(capture, listing.id, START)
    return listing.property_id


def said(page: Browser, selector: str) -> list[str]:
    """The words of each of these elements, those for screen readers included. How a date is said
    depends on today: « [date] » stands for it."""
    texts = page.run(
        f"""[...document.querySelectorAll({json.dumps(selector)})].map((one) => {{
            const copy = one.cloneNode(true);
            for (const date of copy.querySelectorAll("time")) date.textContent = "[date]";
            for (const block of copy.querySelectorAll("h3, p, button")) block.append(" ");
            return copy.textContent;
        }})"""
    )
    return [plain(text) for text in texts]


def wait_until_said(page: Browser, selector: str, *texts: str) -> None:
    until(lambda: said(page, selector) == [*texts], f"{selector}: never {texts}")


def is_shown(page: Browser, selector: str) -> bool:
    """One of these elements at least."""
    return page.run(
        f"""[...document.querySelectorAll({json.dumps(selector)})]
            .some((one) => one.checkVisibility())"""
    )


def paste(page: Browser, text: str = TEXT, address: str = "") -> None:
    """In both fields, in place of what they held. Nothing is sent yet."""
    for field, words in (("#text", text), ("#address", address)):
        page.run(f"document.querySelector('{field}').select()")
        page.press("Backspace")
        page.write(words, at_once=True)


def turns(page: Browser, some: int = 3) -> list[str]:
    """What the page asks for while it learns so many times how Scout is doing. See ``OFTEN``."""
    page.run("asked.length = 0")
    page.wait(f"asked.filter((one) => one === 'GET /api/status').length > {some}")
    return page.run("asked")


# --- To paste a listing -----------------------------------------------------------


def test_a_listing_is_pasted_then_opened_without_a_mouse(page, store):
    with opened(page, store):
        page.tab_to("Texte de l'annonce")
        page.write(f"  {TEXT}\n", at_once=True)
        page.press("Tab")
        page.write(f"{ADDRESS}?utm_source=alerte", at_once=True)
        page.press("Tab")
        assert said(page, SENDER) == ["Envoyer à Scout"]
        assert page.run(f"{FOCUS}.matches('{SENDER}')")
        page.press("Enter")
        wait_until_said(page, SAID, RECEIVED)
        wait_until_said(page, ".sends li", f"Annonce collée agence.example · [date] {SOON}")
        assert page.run(VALUES) == ["", ""]
        [sent] = store.captures.latest(9)
        kept = store.captures.get(sent.id)
        assert (kept.channel, kept.url, kept.content) == (Channel.PASTE, ADDRESS, TEXT)

        home = became(store, sent.id, "Maison à Rezeville")
        page.run(NOW)
        wait_until_said(
            page, ".sends li", "Maison à Rezeville agence.example · [date] Voir l'annonce"
        )
        page.tab_to("Voir l'annonce : Maison à Rezeville")
        page.press("Enter")
        page.wait(f"location.pathname + location.search === '/bien?id={home}'")
        page.wait_for("Maison à Rezeville", "h1")
        page.tab_to("Retour à vos envois")
        page.press("Enter")
        page.wait("location.pathname === '/ajouter'")
        page.wait_for("Maison à Rezeville", ".sends")


@pytest.mark.parametrize(
    ("text", "address", "field", "words", "is_mended"),
    [
        (TEXT, "agence.example/bien/12", "#address", NOT_AN_ADDRESS, True),
        (
            TEXT,
            "https://www.laforet.com/bien/12",
            "#address",
            "Les conditions de ce site interdisent de copier ses annonces. Scout n'en garde rien.",
            False,
        ),
        ("Belle maison", ADDRESS, "#text", TOO_SHORT, True),
        ("a" * 100_001, ADDRESS, "#text", TOO_LONG, True),
    ],
    ids=["half an address", "a site that forbids it", "a few words", "a whole site"],
)
def test_a_refusal_is_said_at_its_field_and_nothing_is_lost(
    page, store, text, address, field, words, is_mended
):
    """In red what the user can mend, in grey what nobody can."""
    with opened(page, store):
        paste(page, text, address)
        page.click(SENDER)
        until(lambda: is_shown(page, ".error"), "it is not refused")
        assert said(page, ".error:not([hidden])") == [words]
        assert page.run(VALUES) == [text, address]
        assert page.run(f"{FOCUS}.matches('{field}[aria-invalid=true]')")
        about = f"{FOCUS}.getAttribute('aria-describedby').split(' ')"
        assert page.run(f"{about}.includes(document.querySelector('.error:not([hidden])').id)")
        colour = "getComputedStyle(document.querySelector('%s')).color"
        is_grey = f"{colour % '.error:not([hidden])'} === {colour % '.hint'}"
        assert page.run(is_grey) is not is_mended
        assert store.captures.latest(9) == []

        paste(page, TEXT, ADDRESS)
        assert not is_shown(page, ".error")
        page.click(SENDER)
        wait_until_said(page, SAID, RECEIVED)


def test_a_mistake_is_read_aloud_even_to_whoever_is_in_its_field(page, store):
    """A field that takes the focus is read with what is wrong. With Enter, it has it already."""
    with opened(page, store):
        paste(page, TEXT, "agence.example")
        page.click(SENDER)
        until(lambda: is_shown(page, ".error"), "it is not refused")
        assert NOT_AN_ADDRESS not in said(page, ALOUD), "it would be read twice"
        page.press("Enter")
        until(lambda: NOT_AN_ADDRESS in said(page, ALOUD), "it is only seen")
        page.write("/")
        assert NOT_AN_ADDRESS not in said(page, ALOUD), "it is no longer true"


def test_the_words_of_a_listing_in_the_field_of_the_address(page, store):
    """What is longer than any address would be refused without a word about the field."""
    with opened(page, store):
        paste(page, TEXT, TEXT * 50)
        page.click(SENDER)
        until(lambda: is_shown(page, ".error"), "it is not refused")
        assert said(page, ".error:not([hidden])") == [NOT_AN_ADDRESS]


def test_a_long_text_does_not_push_the_button_away(page, store):
    height = "document.querySelector('#text').offsetHeight"
    with opened(page, store):
        before = page.run(height)
        paste(page, "Une ligne de plus.\n" * 200)
        assert page.run(height) == before


def test_a_failure_is_said_and_nothing_is_lost(page, store):
    with opened(page, store):
        page.run("broken.push('POST /api/captures')")
        paste(page, TEXT, ADDRESS)
        page.click(SENDER)
        wait_until_said(page, ALARM, "En panne : /api/captures Fermer")
        assert page.run(VALUES) == [TEXT, ADDRESS]
        assert not is_shown(page, ".error")
        page.run("broken.length = 0")
        page.click(SENDER)
        wait_until_said(page, SAID, RECEIVED)
        assert said(page, ALARM) == [""]


def test_half_an_emoji_does_not_have_a_listing_refused(page, store):
    """A site may cut its own words in the middle of one."""
    with opened(page, store):
        paste(page, TEXT, ADDRESS)
        page.run(r"document.querySelector('#text').value += '\ud83c'")
        page.click(SENDER)
        wait_until_said(page, SAID, RECEIVED)
        assert page.run(VALUES) == ["", ""]


def test_a_click_while_nothing_has_come_back_sends_nothing_more(page, store):
    with opened(page, store):
        paste(page)
        page.run("window.hold = 'POST /api/captures'")
        page.click(SENDER)
        page.click(SENDER)
        page.wait("window.release")
        page.run("release()")
        wait_until_said(page, SAID, RECEIVED)
        assert page.run("asked.filter((one) => one === 'POST /api/captures').length") == 1


def test_the_second_click_of_a_double_click_is_for_nothing(page, store):
    """The fields are empty by then: it would say that a text is missing."""
    with opened(page, store):
        paste(page)
        page.click(SENDER)
        wait_until_said(page, SAID, RECEIVED)
        assert page.run(VALUES) == ["", ""]
        x, y = page.run(
            f"""(({{ left, top }}) => [left + 9, top + 9])(
                document.querySelector('{SENDER}').getBoundingClientRect())"""
        )
        second = {"x": x, "y": y, "button": "left", "clickCount": 2}
        for kind in ("mousePressed", "mouseReleased"):
            page.ask("Input.dispatchMouseEvent", type=kind, **second)
        assert not is_shown(page, ".error")
        page.click_at(x, y)
        assert said(page, ".error:not([hidden])") == [TOO_SHORT]


def test_enter_held_down_sends_once(page, store):
    with opened(page, store):
        paste(page, TEXT, ADDRESS)
        page.press("Enter")
        wait_until_said(page, SAID, RECEIVED)
        assert page.run(VALUES) == ["", ""]
        held = {"key": "Enter", "text": "\r", "windowsVirtualKeyCode": 13, "autoRepeat": True}
        page.ask("Input.dispatchKeyEvent", type="keyDown", **held)
        assert not is_shown(page, ".error")
        page.press("Enter")
        assert said(page, ".error:not([hidden])") == [TOO_SHORT]


def test_what_is_written_meanwhile_is_for_the_next_one(page, store):
    with opened(page, store):
        paste(page, TEXT, ADDRESS)
        page.run("window.hold = 'POST /api/captures'")
        page.click(SENDER)
        page.wait("window.release")
        paste(page, f"{TEXT} Une autre.", f"{ADDRESS}3")
        page.run("release()")
        wait_until_said(page, SAID, RECEIVED)
        assert page.run(VALUES) == [f"{TEXT} Une autre.", f"{ADDRESS}3"]


def test_what_is_written_is_not_lost_without_a_question(page, store):
    with opened(page, store):
        assert page.run(LEAVING_ASKS) is False
        paste(page, "", ADDRESS)
        assert page.run(LEAVING_ASKS) is True
        paste(page)
        page.run("window.hold = 'POST /api/captures'")
        page.click(SENDER)
        page.wait("window.release")
        assert page.run(LEAVING_ASKS) is True, "nobody knows yet whether it was received"
        page.run("release()")
        wait_until_said(page, SAID, RECEIVED)
        assert page.run(LEAVING_ASKS) is False
        page.click("#text")
        page.write(TEXT)
        page.leave()
        assert page.asked == ["beforeunload"]


# --- What came of each send -------------------------------------------------------


def test_each_send_says_what_came_of_it(page, store):
    several = "Cette page montre plusieurs annonces. Ouvrez celle qui vous intéresse."
    no_home = "Scout n'a pas trouvé d'annonce dans ce texte."
    store.captures.refuse(send(store, url=None), no_home, START)
    store.captures.refuse(send(store, "Maisons à vendre", minutes=1), several, START)
    home = became(store, send(store, "Une page", minutes=2), "Maison de ville")
    on_leboncoin = "https://www.leboncoin.fr/ad/12"
    store.captures.leave_to_claude(send(store, "Duplex", url=on_leboncoin, minutes=3), TEXT)
    send(store, minutes=4)
    with opened(page, store):
        assert said(page, ".sends li") == [
            f"Page envoyée agence.example · [date] {SOON}",
            "Duplex Leboncoin · [date] Claude doit encore la lire.",
            "Maison de ville agence.example · [date] Voir l'annonce",
            f"Maisons à vendre agence.example · [date] {several} Revoir la page",
            f"Annonce collée Collée [date] {no_home}",
        ]
        links = """[...document.querySelectorAll(".sends a")]
            .map((one) => [one.ariaLabel, one.getAttribute("href"), one.rel])"""
        assert page.run(links) == [
            ["Voir l'annonce : Maison de ville", f"/bien?id={home}", ""],
            [
                "Revoir la page dans un nouvel onglet : Maisons à vendre",
                f"{ADDRESS}?1",
                "noreferrer noopener",
            ],
        ]
        assert page.run("document.querySelector('.sends a.out svg').getBoundingClientRect().width")
        signs = (
            f"[...document.querySelectorAll('{OUTCOMES} .sign')].map((one) => one.dataset.finding)"
        )
        assert page.run(signs) == ["unknown", "unknown", "met", "not_met", "not_met"]
        assert not is_shown(page, ".sends .stack > .soft"), "« Rien pour l'instant »"
        assert page.said == []


def test_what_waits_for_claude_says_why_it_does(page, store):
    store.captures.leave_to_claude(send(store), TEXT)
    why = "Claude est déconnecté. Tapez « scout login » dans un terminal."
    store.loop.save(replace(store.loop.read(), brain_problem=why))
    with opened(page, store):
        assert said(page, OUTCOMES) == [f"Claude doit encore la lire. {why}"]


def test_a_silent_scout_promises_nothing(page, store):
    """It holds its place, but has said nothing for ten minutes."""
    store.captures.leave_to_claude(send(store), TEXT)
    send(store, minutes=1)
    before = START - timedelta(minutes=10)
    store.loop.save(replace(store.loop.read(), started_at=before, heartbeat_at=before))
    with opened(page, store):
        silence = "Scout ne donne plus de nouvelles : la page « État » vous dira quoi faire."
        assert said(page, OUTCOMES) == [silence] * 2


@pytest.mark.parametrize(
    ("status", "for_scout", "for_claude"),
    [
        (LoopStatus.RUNNING, SOON, "Claude doit encore la lire."),
        (LoopStatus.PAUSED, *["Scout la lira quand il reprendra."] * 2),
        (LoopStatus.STOPPED, *["Scout la lira quand vous le relancerez."] * 2),
    ],
)
def test_what_waits_says_until_when(page, store, status, for_scout, for_claude):
    store.captures.leave_to_claude(send(store), TEXT)
    send(store, minutes=1)
    with opened(page, store):
        assert said(page, OUTCOMES) == [SOON, "Claude doit encore la lire."]
        if status is LoopStatus.PAUSED:
            pause = {"status": status, "pause_reason": PauseReason.FIVE_HOUR_LIMIT}
            store.loop.save(replace(store.loop.read(), **pause))
        page.run(f"window.stopped = {json.dumps(status is LoopStatus.STOPPED)}")
        page.run(NOW)
        wait_until_said(page, OUTCOMES, for_scout, for_claude)


def test_what_waits_is_shown_before_one_knows_how_scout_is_doing(page, store):
    send(store)
    with opened(page, store, before="window.hold = sessionStorage.hold;"):
        page.run("sessionStorage.hold = 'GET /api/status'; location.reload()")
        page.wait("window.release")
        wait_until_said(page, OUTCOMES, "En attente.")
        page.run("sessionStorage.clear(); window.hold = null; release()")
        wait_until_said(page, OUTCOMES, SOON)


def test_a_dashboard_that_is_silent_is_not_asked_for_its_lists(page, store):
    """The top bar says it already."""
    send(store, "Maison n° 1")
    with opened(page, store, before=OFTEN):
        page.run("broken.push('GET /api/status')")
        page.wait_for("Ne répond plus", ".state")
        assert set(turns(page)) == {"GET /api/status"}
        assert said(page, ".sends li") == [f"Maison n° 1 agence.example · [date] {SOON}"]


WRITTEN = """{
    window.written = [];
    const place = (one) => (one.closest ? one : one.parentElement).closest("li, .notice");
    new MutationObserver((all) => {
        for (const { target } of all) written.push(place(target)?.innerText ?? target.className);
    }).observe(document.querySelector("main"), {
        subtree: true, childList: true, characterData: true,
    });
}"""
"""Remembers where the page writes, from now on."""


def test_a_send_becomes_a_property_while_one_looks(page, store):
    """Its line alone is written again, and a screen reader is told."""
    first, second = send(store, "Maison n° 1"), send(store, "Maison n° 2", minutes=1)
    with opened(page, store, before=OFTEN):
        page.run(WRITTEN)
        assert "GET /api/captures" in turns(page)
        assert page.run("written") == [], "nothing has changed"
        assert "Maison" not in " ".join(said(page, ALOUD)), "what was there is no news"
        home = became(store, first, "Maison à Rezeville")
        wait_until_said(page, OUTCOMES, SOON, "Voir l'annonce")
        assert said(page, TITLES) == ["Maison n° 2", "Maison à Rezeville"]
        assert page.run(f"document.querySelector('{OUTCOMES} a').search") == f"?id={home}"
        assert {plain(one).split(" agence")[0] for one in page.run("written")} == {
            "Maison à Rezeville"
        }
        assert "Maison à Rezeville : Scout a lu cette annonce." in said(page, ALOUD)
        store.captures.refuse(second, "Ce bien est vendu.", START)
        wait_until_said(page, OUTCOMES, "Ce bien est vendu. Revoir la page", "Voir l'annonce")
        assert "Maison n° 2 : Ce bien est vendu." in said(page, ALOUD)


@pytest.mark.parametrize(
    ("held", "height", "anchoring", "is_pointed"),
    [
        ("li:nth-child(3) h3", 900, "auto", True),
        ("li:nth-child(3) h3", 900, "none", True),
        ("li:nth-child(3) h3", 2_000, "none", True),
        ("li:nth-child(2) .outcome p", 900, "none", True),
        ("li:nth-child(3) a", 900, "none", False),
    ],
    ids=["the browser helps", "it does not", "all in sight", "words that change", "the keyboard"],
)
def test_nothing_moves_when_a_send_comes_above(page, store, held, height, anchoring, is_pointed):
    """Under the pointer, or else where the keyboard is. Some browsers do it too: never twice."""
    oldest, middle, _ = (send(store, f"Maison n° {one}", minutes=one) for one in range(3))
    store.captures.refuse(oldest, "Ce bien est vendu.", START)
    with opened(page, store):
        page.size(1280, height)
        page.run(
            f"""document.documentElement.style.overflowAnchor = {anchoring!r};
            window.held = document.querySelector(".sends {held}");
            window.line = held.closest("li");
            line.scrollIntoView({{ block: "end" }});"""
        )
        x, y = page.run("(({ left, top }) => [left + 5, top + 5])(held.getBoundingClientRect())")
        if not is_pointed:
            page.run("held.focus({ preventScroll: true })")
            x, y = 5, 5  # the top bar
        page.ask("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        page.wait(f"line.matches(':hover') === {json.dumps(is_pointed)}")
        top = page.run("line.getBoundingClientRect().top")
        became(store, middle, "Maison n° 1")
        send(store, "Maison n° 3", minutes=9)
        page.run(NOW)
        wait_until_said(page, TITLES, *(f"Maison n° {number}" for number in (3, 2, 1, 0)))
        page.run("new Promise((go) => requestAnimationFrame(() => requestAnimationFrame(go)))")
        assert abs(page.run("line.getBoundingClientRect().top") - top) <= 1
        assert page.run(f"line.matches(':hover') === {json.dumps(is_pointed)}")
        assert is_pointed or page.run(f"held === {FOCUS}")


def test_the_room_made_to_scroll_goes_when_the_window_changes(page, store):
    """It was right for the width that the window had. Else nothing would follow the last line."""
    room = "document.querySelector('main').style.minHeight"
    with opened(page, store):
        page.size(320)
        page.run("document.documentElement.style.overflowAnchor = 'none'")
        page.tab_to("Copier l'adresse")
        send(store, "Maison n° 1")
        page.run(NOW)
        wait_until_said(page, TITLES, "Maison n° 1")
        assert page.run(room)
        page.size(1280)
        page.wait(f"!{room}")


def test_the_fifty_last_sends_are_there(page, store):
    """Before them, only those that wait or were refused: nothing else tells of them."""
    became(store, send(store, "Déjà lue"), "Déjà lue")
    for number in range(1, 50):
        store.captures.refuse(send(store, f"Maison n° {number}", minutes=number), "Non.", START)
    with opened(page, store):
        assert said(page, TITLES) == [
            *(f"Maison n° {number}" for number in reversed(range(1, 50))),
            "Déjà lue",
        ]
        send(store, "Maison n° 50", minutes=50)
        page.run(NOW)
        wait_until_said(page, TITLES, *(f"Maison n° {one}" for one in reversed(range(1, 51))))
        send(store, "Maison n° 51", minutes=51)
        page.run(NOW)
        wait_until_said(page, TITLES, *(f"Maison n° {one}" for one in reversed(range(1, 52))))


def test_an_old_answer_does_not_replace_a_newer_one(page, store):
    send(store, "Maison n° 1")
    with opened(page, store):
        page.run("window.hold = 'GET /api/captures'")
        page.run(NOW)
        page.wait("window.release")
        page.run("window.hold = null")
        send(store, "Maison n° 2", minutes=1)
        page.run(NOW)
        wait_until_said(page, TITLES, "Maison n° 2", "Maison n° 1")
        page.run("release()")
        page.run("fetch('/api/nowhere', { method: 'GET' }).then(() => null)")  # it has come by then
        assert said(page, TITLES) == ["Maison n° 2", "Maison n° 1"]


# --- The two lists ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "place", "other"),
    [("/api/captures", ".sends", ".extension"), ("/api/browsers", ".extension", ".sends")],
)
def test_a_list_that_is_awaited_has_a_shape(page, store, address, place, other):
    """One sees it on any grey. The rest of the page does not wait."""
    with opened(page, store, before="window.hold = sessionStorage.hold;"):
        page.run(f"sessionStorage.hold = 'GET {address}'; location.reload()")
        page.wait("window.release")
        page.wait(f"document.querySelector('{other} .soft')?.checkVisibility()")
        assert is_shown(page, f"{place} .skeleton")
        colour = "getComputedStyle(document.querySelector('%s')).backgroundColor"
        assert page.run(f"{colour % f'{place} .skeleton'} !== {colour % place}")
        assert not is_shown(page, f"{place} .soft")
        assert not is_shown(page, f"{other} .skeleton")
        paste(page)
        page.run("sessionStorage.clear(); window.hold = null; release()")
        page.wait(f"document.querySelector('{place} .soft').checkVisibility()")
        assert not is_shown(page, ".skeleton")
        assert page.run(VALUES) == [TEXT, ""]


def test_nothing_sent_yet_takes_a_line(page, store):
    """Nothing else has a place there, not even what is empty."""
    with opened(page, store):
        assert said(page, ".sends") == [f"Derniers envois{NOTHING}"]
        assert page.run(
            """(([title, line, all]) => all.height === line.bottom - title.top)(
                [".sends h2", ".sends .soft", ".sends"].map((one) =>
                    document.querySelector(one).getBoundingClientRect()))"""
        )


PROBLEM = "main .notice.alert"


@pytest.mark.parametrize(
    ("address", "place", "title", "alive"),
    [
        ("/api/captures", ".sends", "Derniers envois", BROWSERS),
        ("/api/browsers", ".extension", "L'extension du navigateur", TITLES),
    ],
)
def test_a_list_that_fails_leaves_the_rest_alone(page, store, address, place, title, alive):
    send(store, "Maison n° 1")
    store.browsers.pair("Chrome sur Mac", "t", "t", START)
    with opened(page, store, before=f"broken.push('GET {address}');"):
        assert said(page, f"{place} {PROBLEM[5:]}") == [f"En panne : {address} Réessayer"]
        assert len(said(page, PROBLEM)) == 1
        assert not is_shown(page, f"{place} .stack")
        assert is_shown(page, alive)
        page.click(f"{PROBLEM} button")
        page.wait(f"!{FOCUS}.ariaBusy && {FOCUS}.closest('.notice')")
        page.run("broken.length = 0")
        page.press("Enter")
        page.wait(f"!document.querySelector('{PROBLEM}')")
        assert plain(page.run(f"{FOCUS}.textContent")) == title
        assert is_shown(page, f"{place} h3")
        assert not is_shown(page, ".skeleton")


@pytest.mark.parametrize("address", ["/api/captures", "/api/browsers"])
def test_a_failure_that_lasts_is_said_once_and_mends_by_itself(page, store, address):
    """What was shown stays below the reason. A screen reader is not told again and again."""
    store.captures.refuse(send(store, "Maison n° 1"), "Ce bien est vendu.", START)
    store.browsers.pair("Chrome sur Mac", "t", "t", START)
    with opened(page, store, before=OFTEN):
        page.run(f"broken.push('GET {address}')")
        page.run(NOW)
        wait_until_said(page, PROBLEM, f"En panne : {address} Réessayer")
        assert is_shown(page, TITLES)
        assert is_shown(page, BROWSERS)
        page.run(f"document.querySelector('{PROBLEM} button').focus()")
        page.run(WRITTEN)
        assert f"GET {address}" in turns(page)
        assert page.run("written") == []
        page.click(f"{PROBLEM} button")
        page.wait("written.length")  # asked for by hand, the same reason is said again
        assert said(page, PROBLEM) == [f"En panne : {address} Réessayer"]
        page.wait(f"!{FOCUS}.ariaBusy && {FOCUS}.closest('.notice')")
        page.run("broken.length = 0")
        page.wait(f"!document.querySelector('{PROBLEM}')")
        assert page.run(f"{FOCUS}.tagName") == "H2"


# --- The extension ----------------------------------------------------------------

STEPS = ".extension .steps"
ANOTHER = ".extension summary"

PAIR = """new Promise((resolve) => {
    document.addEventListener("scout-paired", ({ detail }) => resolve(detail), { once: true });
    document.dispatchEvent(new CustomEvent("scout-pair", { detail: %s }));
})"""


def pair(page: Browser, name: str) -> dict:
    """What the extension does in this page when the user clicks its icon."""
    wanted = {"name": name, "extension": str(uuid5(NAMESPACE_URL, name))}
    return json.loads(page.run(PAIR % json.dumps(json.dumps(wanted))))


def test_the_first_browser_has_all_the_steps(page, store):
    with opened(page, store):
        assert is_shown(page, STEPS)
        assert not is_shown(page, ANOTHER)
        assert len(said(page, f"{STEPS} li")) == 6
        file = f"document.querySelector('{STEPS} a[download]').href"
        kind = (
            f"fetch({file}, {{ method: 'GET' }}).then((told) => told.headers.get('content-type'))"
        )
        assert page.run(kind) == "application/zip"
        words = page.text(".extension")
        assert "Pour Firefox et Safari, elle n'existe pas encore" in words
        assert "n'envoie rien ailleurs que sur cet ordinateur" in words


def test_the_address_of_the_extensions_is_copied(page, store):
    """The clipboard of a browser without a window is its own: that of the computer is left."""
    with opened(page, store):
        page.click(f"{STEPS} button")
        wait_until_said(page, SAID, "Adresse copiée.")
        page.run("document.querySelector('#text').focus()")
        page.ask("Input.dispatchKeyEvent", type="rawKeyDown", key="v", commands=["paste"])
        page.wait("document.querySelector('#text').value === 'chrome://extensions'")
        page.run("document.execCommand = () => false")
        page.click(f"{STEPS} button")
        by_hand = "L'adresse est sélectionnée : copiez-la avec votre clavier."
        wait_until_said(page, SAID, by_hand)
        assert page.run("String(getSelection())") == "chrome://extensions"


def test_a_click_on_the_icon_links_the_browser_at_once(page, store):
    with opened(page, store):
        page.tab_to("Copier l'adresse")
        token = pair(page, name="Chrome sur Mac")["token"]
        linked = (
            "« Chrome sur Mac » est relié. Ouvrez une annonce, puis cliquez sur l'icône de Scout."
        )
        wait_until_said(page, SAID, linked)
        never = "Chrome sur Mac Relié [date]. Aucun envoi pour l'instant. Délier Chrome sur Mac"
        wait_until_said(page, ".extension .lines li", never)
        assert not is_shown(page, STEPS)
        assert is_shown(page, ANOTHER)
        title = plain(page.run(f"{FOCUS}.textContent"))
        assert title == "L'extension du navigateur", "what the keyboard was on is folded"
        for holder in ("document.documentElement.outerHTML", "JSON.stringify(localStorage)"):
            assert not page.run(f"{holder}.includes({token!r})"), "nobody has to see it"
        assert page.said == []


def test_the_browser_just_linked_is_in_sight(page, store):
    """The steps are long in a narrow window. One was at their end, and they are folded."""
    with opened(page, store):
        page.size(320)
        page.tab_to("Copier")
        page.run(f"{FOCUS}.closest('ol').lastElementChild.scrollIntoView()")
        pair(page, name="Chrome sur Mac")
        wait_until_said(page, BROWSERS, "Chrome sur Mac")
        top, bottom = page.run(
            """["h2", "h3"].map((one) =>
                document.querySelector(`.extension ${one}`).getBoundingClientRect().top)"""
        )
        assert 0 <= top < bottom < page.run("innerHeight")


def test_a_link_that_is_refused_says_why(page, store):
    with opened(page, store):
        why = pair(page, name="")["problem"]
        wait_until_said(page, ALARM, f"{plain(why)} Fermer")
        assert is_shown(page, STEPS)


def test_the_steps_stay_unfolded_for_another_browser(page, store):
    home = store.browsers.pair("Chrome sur Mac", "t", "t", START)
    store.browsers.has_sent(home.id, START)
    with opened(page, store):
        sent = "Chrome sur Mac Dernier envoi [date]. Délier Chrome sur Mac"
        assert said(page, ".extension .lines li") == [sent]
        assert not is_shown(page, STEPS)
        page.click(ANOTHER)
        assert is_shown(page, STEPS)
        page.run("document.querySelector('.extension .lines button').focus()")
        store.browsers.pair("Edge sur Windows", "u", "u", START)
        page.run(NOW)
        wait_until_said(page, BROWSERS, "Chrome sur Mac", "Edge sur Windows")
        assert is_shown(page, STEPS)
        assert plain(page.run(f"{FOCUS}.textContent")) == "Délier Chrome sur Mac", "still there"


def test_a_sixth_browser_is_known_to_take_the_place_of_another(page, store):
    warning = (
        "Cinq navigateurs au plus : un nouveau prendra la place de celui qui n'a rien envoyé"
        " depuis le plus longtemps."
    )
    names = [f"Navigateur n° {number}" for number in range(5)]
    for name in names[:4]:
        store.browsers.pair(name, name, name, START)
    with opened(page, store):
        page.click(ANOTHER)
        assert warning not in page.text(".extension")
        pair(page, name=names[4])
        page.wait_for(warning, ".extension")
        wait_until_said(page, BROWSERS, *names)


def test_a_browser_is_unlinked_without_a_mouse(page, store):
    """After a question. The steps come back when it was the last one."""
    store.browsers.pair("Chrome sur Mac", "t", "t", START)
    with opened(page, store):
        page.tab_to("Délier Chrome sur Mac")
        page.press("Enter")
        page.wait_for("Délier « Chrome sur Mac » ?", "dialog h2")
        page.press("Enter")  # « Annuler » has the focus
        page.wait("!document.querySelector('dialog')")
        assert len(store.browsers.all()) == 1
        page.press("Enter")
        page.wait_for("Délier « Chrome sur Mac » ?", "dialog h2")
        page.tab_to("Délier")
        page.press("Enter")
        wait_until_said(page, SAID, "« Chrome sur Mac » n'envoie plus rien à Scout.")
        page.wait(f"document.querySelector('{STEPS}').checkVisibility()")
        assert store.browsers.all() == []
        assert said(page, BROWSERS) == []
        assert not is_shown(page, ANOTHER)
        page.wait(f"{FOCUS}.tagName === 'H2'")
        page.press("Tab")
        assert page.run(f"{FOCUS}.pathname") == "/extension.zip"


# --- Elsewhere meanwhile ----------------------------------------------------------

ASLEEP = """
    for (const name of ["focus", "visibilitychange"]) {
        addEventListener(name, (event) => event.stopImmediatePropagation(), true);
    }
"""
"""The page does not hear that the user is back."""


def test_two_tabs_say_the_same(page, store):
    """As in two windows side by side: nobody has to come back to one of them."""
    store.browsers.pair("Chrome sur Mac", "t", "t", START)
    with opened(page, store, before=ASLEEP) as address:
        with page.another_tab():
            page.go(address)
            paste(page, TEXT, ADDRESS)
            page.click(SENDER)
            wait_until_said(page, SAID, RECEIVED)
        wait_until_said(page, TITLES, "Annonce collée")
        with page.another_tab():
            page.go(address)
            pair(page, name="Edge sur Windows")
            wait_until_said(page, BROWSERS, "Chrome sur Mac", "Edge sur Windows")
        wait_until_said(page, BROWSERS, "Chrome sur Mac", "Edge sur Windows")


def test_what_comes_from_the_window_beside_shows_by_itself(page, store):
    """This one stays in sight, next to that of the site: nobody comes back to it."""
    with opened(page, store, before=ASLEEP + OFTEN):
        send(store, "Maison n° 1")
        wait_until_said(page, TITLES, "Maison n° 1")
        store.browsers.pair("Chrome sur Mac", "t", "t", START)
        wait_until_said(page, BROWSERS, "Chrome sur Mac")


@pytest.mark.parametrize("coming_back", ["dispatchEvent(new Event('focus'))", NOW])
def test_what_the_extension_sent_is_there_when_one_comes_back(page, store, coming_back):
    home = store.browsers.pair("Chrome sur Mac", "t", "t", START)
    with opened(page, store):
        send(store, "Maison n° 1")
        store.browsers.has_sent(home.id, START)
        page.run(coming_back)
        wait_until_said(page, TITLES, "Maison n° 1")
        sent = "Chrome sur Mac Dernier envoi [date]. Délier Chrome sur Mac"
        wait_until_said(page, ".extension .lines li", sent)


# --- Whatever is written there ----------------------------------------------------


def test_a_page_can_not_slip_code_into_this_one(page, store):
    store.captures.refuse(send(store, HOSTILE), HOSTILE, START)
    became(store, send(store, minutes=1), HOSTILE)
    store.browsers.pair(HOSTILE[:60], "t", "t", START)
    with opened(page, store):
        assert said(page, TITLES) == [HOSTILE, HOSTILE]
        assert said(page, BROWSERS) == [plain(HOSTILE[:60])]
        page.click(".extension .lines button")
        page.wait_for(HOSTILE[:30], "dialog h2")
        assert page.run("document.querySelectorAll('main :is(script, img)').length") == 0
        assert page.run("document.title") == "Ajouter une annonce · Scout"
        assert page.said == []


def test_nothing_is_too_wide(page, store):
    """Neither with our letters, nor with wider ones: a browser may refuse ours. 160 pixels are the
    narrowest window with letters twice as large."""
    word = "Maisonancienneentièrementrénovéeavecbeaucoupdegoût" * 4
    sentence = "Maison ancienne entièrement rénovée avec beaucoup de goût, au calme. " * 3
    far = f"https://{'un-site-que-personne-ne-connait-' * 2}.example/bien"
    for number, (title, url) in enumerate(product((word, sentence), (far, None))):
        send(store, title, url=url, minutes=number)
        claude = send(store, title, url=url, minutes=number + 10)
        store.captures.leave_to_claude(claude, f"{TEXT} Pour Claude, {number}.")
        store.captures.refuse(send(store, title, url=url, minutes=number + 20), title, START)
        became(store, send(store, minutes=number + 30), title)
    for number in range(5):
        name = "NavigateurAuNomQuiNeFinitJamais" * 2 if number % 2 else "Chrome du salon " * 4
        store.browsers.pair(name[:60], f"t{number}", f"t{number}", START)
    with opened(page, store):
        assert len(said(page, TITLES)) == 16, "all of them"
        page.click(ANOTHER)
        page.click(SENDER)  # with what is wrong under a field
        found = {}
        for width, letters in product((160, 320, 768, 1280), ("", 'Verdana, "DejaVu Sans"')):
            page.size(width)
            page.run(f"document.documentElement.style.fontFamily = {letters!r}")
            found[width, letters] = page.run(
                """[...document.querySelectorAll("main *")]
                    .filter((one) => one.getBoundingClientRect().right > innerWidth)
                    .map((one) => `${one.tagName} ${one.className} ${one.textContent.slice(0, 40)}`)
                """
            )
        assert not any(found.values()), found


def test_the_steps_can_be_read_with_letters_twice_as_large(page, store):
    """320 pixels are then worth 160: from edge to edge, and nothing side by side."""
    store.browsers.pair("Chrome sur Mac", "t", "t", START)
    with opened(page, store):
        page.click(ANOTHER)
        page.size(160)
        rooms = page.run(
            """[...document.querySelectorAll(".extension :is(h3, .steps li > div)")]
                .map((one) => one.offsetWidth)"""
        )
        assert len(rooms) == 7
        assert min(rooms) > 100


def test_titles_go_down_one_level_at_a_time(page, store):
    send(store, "Maison n° 1")
    store.browsers.pair("Chrome sur Mac", "t", "t", START)
    levels = """[...document.querySelectorAll("main :is(h1, h2, h3, h4)")]
        .map((one) => [one.tagName, one.textContent])"""
    with opened(page, store):
        assert [[level, plain(words)] for level, words in page.run(levels)] == [
            ["H1", "Ajouter une annonce"],
            ["H2", "Coller une annonce"],
            ["H2", "Derniers envois"],
            ["H3", "Maison n° 1"],
            ["H2", "L'extension du navigateur"],
            ["H3", "Chrome sur Mac"],
        ]
