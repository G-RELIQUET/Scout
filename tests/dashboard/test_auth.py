"""Who gets in, and above all who does not: one test per attack."""

import asyncio
import errno
import json
import os
import re
import stat
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse
from starlette.testclient import TestClient
from starlette.types import Message
from starlette.websockets import WebSocketDisconnect

from scout.core.errors import StoreError
from scout.dashboard import auth
from scout.dashboard.auth import MAX_BODY, MAX_PAGE, TICKET_LASTS, Gate, Keys
from tests.fakes import FakeClock

SECOND = timedelta(seconds=1)
HERE = "http://127.0.0.1:5757"
WINDOWS = sys.platform == "win32"
EXTENSION = "chrome-extension://" + "abcdefghijklmnop" * 2
TOKEN = "t" * 43  # that of the browser number 3


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def file(tmp_path) -> Path:
    return tmp_path / "dashboard.json"


@pytest.fixture
def keys(file, clock) -> Keys:
    return Keys.load(file, clock)


@pytest.fixture
def key(keys) -> str:
    return keys.redeem(keys.ticket())


# --- The key ----------------------------------------------------------------------


def test_the_key_is_kept_across_restarts(file, clock, key):
    assert Keys.load(file, clock).fits(key)


def test_each_computer_has_its_own_key(file, clock, key):
    assert len(key) == 43, "256 bits, in base 64"
    file.unlink()
    assert not Keys.load(file, clock).fits(key)


@pytest.mark.skipif(WINDOWS, reason="there, the folder protects it")
def test_only_the_user_can_read_the_key(file, clock, monkeypatch):
    modes = []
    replace = Path.replace

    def watched(draft: Path, target: Path) -> Path:
        modes.append(stat.S_IMODE(draft.stat().st_mode))
        return replace(draft, target)

    monkeypatch.setattr(Path, "replace", watched)
    usual = os.umask(0)  # the most generous
    try:
        Keys.load(file, clock)
    finally:
        os.umask(usual)
    assert modes == [0o600], "from the start, not once it is written"
    assert stat.S_IMODE(file.stat().st_mode) == 0o600


@pytest.mark.skipif(WINDOWS, reason="there, the folder protects it")
@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604, 0o610, 0o602])
def test_a_key_that_others_could_read_is_replaced(file, clock, key, mode):
    file.chmod(mode)
    assert not Keys.load(file, clock).fits(key)
    assert stat.S_IMODE(file.stat().st_mode) == 0o600


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b'{"key": "',
        b"\xff\xfe\x00",
        b"null",
        b"[]",
        b"{}",
        b'{"key": null}',
        b'{"key": ""}',
        b'{"key": "abc"}',
        b'{"key": "%s"}' % ("é" * 43).encode(),
    ],
)
def test_a_damaged_file_is_replaced(file, clock, content):
    file.write_bytes(content)
    file.chmod(0o600)
    keys = Keys.load(file, clock)
    key = keys.redeem(keys.ticket())
    assert re.fullmatch(r"[\w-]{43}", key, re.ASCII)
    assert Keys.load(file, clock).fits(key)


def test_a_full_disk_leaves_the_file_as_it_was(file, keys, monkeypatch):
    def half(content: dict, opened) -> None:
        opened.write('{"key": "')
        raise OSError(errno.ENOSPC, "No space left on device")

    before = file.read_bytes()
    monkeypatch.setattr(json, "dump", half)
    with pytest.raises(StoreError, match="disque n'est pas plein"):
        keys.save(file, 5757)
    assert file.read_bytes() == before
    assert [*file.parent.iterdir()] == [file], "nothing is left beside it"


def test_a_folder_scout_cannot_use_is_explained(tmp_path, clock):
    with pytest.raises(StoreError, match=r"dashboard\.json"):
        Keys.load(tmp_path / "missing" / "dashboard.json", clock)
    (tmp_path / "folder").mkdir()
    with pytest.raises(StoreError, match="folder"):
        Keys.load(tmp_path / "folder", clock)


@pytest.mark.parametrize("act", ["replace", "open"])
def test_two_commands_share_the_file_on_windows_too(file, clock, monkeypatch, act):
    """There, a file is neither replaced nor opened while another program holds it."""
    held = 3
    real = getattr(Path, act)

    def refused_at_first(path: Path, *given: object) -> object:
        nonlocal held
        held -= 1
        if held >= 0:
            raise PermissionError(errno.EACCES, "used by another process")
        return real(path, *given)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(auth.time, "sleep", lambda seconds: None)
    keys = Keys.load(file, clock)
    monkeypatch.setattr(Path, act, refused_at_first)
    keys.save(file, 5758)
    assert Keys.of_server(file, clock)[1] == 5758
    held = 1000
    with pytest.raises(StoreError, match="droit"):  # it is not for a moment: the user is told
        keys.save(file, 5758) if act == "replace" else Keys.of_server(file, clock)


def test_another_command_finds_the_server_that_runs(file, clock):
    assert Keys.of_server(file, clock) is None
    assert not file.exists(), "looking creates nothing"
    keys = Keys.load(file, clock)
    assert Keys.of_server(file, clock) is None, "it has a key, but does not listen yet"
    keys.save(file, 5758)
    visitor, port = Keys.of_server(file, clock)
    assert port == 5758
    assert keys.redeem(visitor.ticket()), "written without asking the server"
    Keys.load(file, clock)
    assert Keys.of_server(file, clock) is None, "another program may have the old port by now"


def test_the_key_is_compared_in_constant_time(keys, key, monkeypatch):
    assert keys.fits(key)
    for wrong in ("", key[:-1], key + "a", key.swapcase(), "é" * 43, "\ud800"):
        assert not keys.fits(wrong)
    monkeypatch.setattr(auth.hmac, "compare_digest", lambda shown, expected: True)
    assert keys.fits("nothing else decides")


# --- Tickets ----------------------------------------------------------------------


def test_a_ticket_is_good_once(keys):
    ticket = keys.ticket()
    key = keys.redeem(ticket)
    assert keys.fits(key)
    assert keys.redeem(ticket) is None
    assert keys.redeem(keys.ticket()) == key, "the next one is"


def test_a_ticket_is_safe_in_an_address(keys, key):
    tickets = {keys.ticket() for _ in range(100)}
    assert len(tickets) == 100
    assert all(re.fullmatch(r"[\w.-]+", ticket, re.ASCII) for ticket in tickets)
    assert not any(key in ticket for ticket in tickets)


def test_a_ticket_lasts_five_minutes(keys, clock):
    in_time, too_late = keys.ticket(), keys.ticket()
    clock.computer_sleeps(TICKET_LASTS)
    assert keys.redeem(in_time)
    clock.computer_sleeps(SECOND)
    assert keys.redeem(too_late) is None


def test_a_ticket_from_the_future_is_refused(file, clock, keys):
    ahead = FakeClock(clock.now() + 3 * SECOND)
    assert keys.redeem(Keys.load(file, ahead).ticket()), "a clock is never exactly right"
    ahead.computer_sleeps(30 * SECOND)
    assert keys.redeem(Keys.load(file, ahead).ticket()) is None


def test_a_ticket_that_scout_did_not_write_is_refused(keys, clock, tmp_path):
    date, chance, signature = keys.ticket().split(".")
    stranger = Keys.load(tmp_path / "stranger.json", clock)
    for forged in (
        stranger.ticket(),
        f"{int(date) + 1}.{chance}.{signature}",
        f"{date}.{chance[::-1]}.{signature}",
        f"{date}.{chance}.{signature[:-1]}",
        f"{date}.{chance}.",
        f"{date}.{chance}",
        f"{date}.{chance}.{signature.upper()}",
        f" {date}.{chance}.{signature}",
        "",
        "..",
        "é.é.é",
        "\ud800.\ud800.\ud800",
        "9" * 100_000,
    ):
        assert keys.redeem(forged) is None, forged[:120]
    assert keys.redeem(f"{date}.{chance}.{signature}"), "refusals use nothing up"


def test_a_restart_does_not_make_a_ticket_good_again(file, clock, keys):
    ticket = keys.ticket()
    keys.redeem(ticket)
    clock.computer_sleeps(SECOND)
    assert Keys.load(file, clock).redeem(ticket) is None


def test_a_clock_set_back_does_not_shut_the_user_out(keys, clock):
    clock.computer_sleeps(-3600 * SECOND)
    assert keys.redeem(keys.ticket())


def test_a_ticket_shown_twice_at_the_same_time_is_good_once(keys, monkeypatch):
    class Slow(set):
        def __contains__(self, ticket: object) -> bool:
            known = super().__contains__(ticket)
            time.sleep(0.01)  # time enough for another thread to ask the same
            return known

    monkeypatch.setattr(keys, "_used", Slow())
    with ThreadPoolExecutor(4) as pool:
        answers = [*pool.map(keys.redeem, [keys.ticket()] * 4)]
    assert answers.count(None) == 3


# --- The gate ---------------------------------------------------------------------


@pytest.fixture
def visits() -> list[str]:
    """What got in."""
    return []


@pytest.fixture
def gate(keys, visits) -> Gate:
    async def inside(scope, receive, send) -> None:
        """Stands for the whole of Scout. Its own headers do not count."""
        request = Request(scope, receive)
        body = await request.body()
        by = getattr(request.state, "browser", None)
        visits.append(f"{scope['method']} {scope['path']}" + (f" by {by}" if by else ""))
        answer = JSONResponse({"size": len(body)}, headers={"Cache-Control": "public"})
        await answer(scope, receive, send)

    return Gate(inside, keys, 5757, {TOKEN: 3}.get)


@pytest.fixture
def browser(gate) -> TestClient:
    """At the right address, without the key."""
    return TestClient(gate, base_url=HERE, follow_redirects=False)


@pytest.fixture
def ours(key) -> dict[str, str]:
    """What a page of Scout sends. Attacks have it too: something else must stop them."""
    return {"authorization": f"Bearer {key}"}


def fetched(site: str, mode: str, dest: str = "empty") -> dict[str, str]:
    """What a browser says of a request, and that no page can change."""
    return {"sec-fetch-site": site, "sec-fetch-mode": mode, "sec-fetch-dest": dest}


EVIL = {"origin": "https://evil.example"}


@pytest.mark.parametrize(
    ("method", "path", "headers"),
    [
        pytest.param(
            "POST",
            "/api/searches",
            EVIL | fetched("cross-site", "navigate", "document"),
            id="a form",
        ),
        pytest.param(
            "POST",
            "/api/searches",
            {"origin": "null"} | fetched("cross-site", "navigate", "document"),
            id="a form that hides where it comes from",
        ),
        pytest.param("GET", "/api/listings", EVIL | fetched("cross-site", "cors"), id="a script"),
        pytest.param(
            "POST",
            "/api/controls",
            EVIL | fetched("cross-site", "no-cors"),
            id="a script that does not want the answer",
        ),
        pytest.param(
            "GET",
            "/api/listings",
            fetched("cross-site", "no-cors"),
            id="the same, reading: no origin is given",
        ),
        pytest.param(
            "GET", "/api/listings", fetched("cross-site", "no-cors", "image"), id="an image"
        ),
        pytest.param(
            "GET",
            "/static/base.js",
            fetched("cross-site", "no-cors", "script"),
            id="a file, to find out who uses Scout",
        ),
        pytest.param("GET", "/", fetched("cross-site", "navigate", "iframe"), id="a frame"),
        pytest.param(
            "GET",
            "/api/searches/1",
            fetched("cross-site", "navigate", "document"),
            id="a link to the API",
        ),
        pytest.param(
            "OPTIONS",
            "/api/searches",
            EVIL | fetched("cross-site", "cors") | {"access-control-request-method": "DELETE"},
            id="a question before a request",
        ),
        pytest.param(
            "POST",
            "/api/searches",
            {"origin": "http://127.0.0.1:8000"} | fetched("same-site", "cors"),
            id="another program of this computer",
        ),
        pytest.param(
            "GET",
            "/api/listings",
            fetched("same-site", "no-cors"),
            id="the same, reading",
        ),
        pytest.param("POST", "/api/searches", EVIL, id="from an old browser"),
        pytest.param("POST", "/api/searches", {"origin": "null"}, id="the same, hiding it"),
        pytest.param("POST", "/api/session", EVIL, id="a ticket"),
        pytest.param(
            "POST", "/api/searches", {"origin": "https://127.0.0.1:5757"}, id="nearly our address"
        ),
    ],
)
def test_what_another_site_sends_is_refused(browser, visits, ours, method, path, headers):
    response = browser.request(method, path, headers=ours | headers)
    assert response.status_code == 403
    assert visits == []
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize(
    ("path", "headers"),
    [
        ("/bien?id=12", fetched("cross-site", "navigate", "document")),  # a link
        ("/", fetched("none", "navigate", "document")),  # an address typed by hand
        ("/api/listings", fetched("none", "navigate", "document")),
        ("/static/base.js", fetched("same-origin", "no-cors", "script")),
        ("/api/listings", fetched("same-origin", "cors")),
        ("/api/listings", {"origin": HERE} | fetched("same-origin", "cors")),
        ("/api/listings", {}),  # no browser at all
    ],
)
def test_the_user_gets_in(browser, visits, ours, path, headers):
    assert browser.get(path, headers=ours | headers).status_code == 200
    assert len(visits) == 1


@pytest.mark.parametrize(
    "host",
    [
        "evil.example:5757",
        "evil.example",
        "127.0.0.1.evil.example:5757",
        "127.0.0.1:57570",
        "127.0.0.1:80",
        "127.0.0.1",
        "0.0.0.0:5757",
        "[::1]:5757",
        "localhost",
        "localhost:80",
        "",
    ],
)
@pytest.mark.parametrize("path", ["/", "/api/listings"])
def test_a_name_that_leads_here_opens_nothing(browser, visits, ours, host, path):
    """A site gives its own name the address of this computer: for the browser, it is at home."""
    headers = ours | fetched("same-origin", "cors") | {"host": host}
    assert browser.get(path, headers=headers).status_code == 421
    assert visits == []


def test_localhost_leads_to_where_the_key_is(browser, visits):
    response = browser.get("/bien?id=12&de=%2Fsuivi", headers={"host": "localhost:5757"})
    assert response.status_code == 307
    assert response.headers["location"] == f"{HERE}/bien?id=12&de=%2Fsuivi"
    assert browser.get("/", headers={"host": "localhost:5757"}).headers["location"] == f"{HERE}/"
    assert visits == []


def test_localhost_does_not_lead_to_the_api(browser, visits, ours):
    response = browser.get("/api/listings", headers=ours | {"host": "localhost:5757"})
    assert response.status_code == 421
    assert visits == []


@pytest.mark.parametrize(
    "authorization",
    [
        {},
        {"authorization": "KEY"},
        {"authorization": "Basic KEY"},
        {"authorization": "Bearer"},
        {"authorization": "Bearer "},
        {"authorization": "Bearer null"},
        {"authorization": "Bearer KEY, Bearer KEY"},
        {"cookie": "key=KEY"},
    ],
)
def test_without_the_key_the_api_stays_shut(browser, visits, key, authorization):
    headers = {name: value.replace("KEY", key) for name, value in authorization.items()}
    for path in ("/api/listings", "/api", "/api/", "/%61pi/listings", f"/api/listings?key={key}"):
        response = browser.get(path, headers=headers)
        assert response.status_code == 401, path
        assert "« scout dashboard »" in response.json()["message"]
    assert visits == []


def test_a_page_opens_without_the_key(browser):
    for path in ("/", "/bien?id=12", "/static/base.js", "/apiculture"):
        assert browser.get(path).status_code == 200


def test_only_the_exchange_of_a_ticket_does_without_the_key(browser, visits):
    assert browser.post("/api/session").status_code == 200
    for method, path in (("GET", "/api/session"), ("POST", "/api/session/")):
        assert browser.request(method, path).status_code == 401
    assert visits == ["POST /api/session"]


def test_a_websocket_is_refused(browser, visits, ours):
    with (
        pytest.raises(WebSocketDisconnect) as refusal,
        browser.websocket_connect("/api/listings", headers=ours),
    ):
        pass
    assert refusal.value.code == 1008
    assert visits == []


def test_a_refusal_is_written_for_the_user(browser):
    refused = browser.get("/api/listings")
    assert refused.json().keys() == {"message", "problems"}
    lost = browser.get("/", headers={"host": "0.0.0.0:5757"})
    assert lost.headers["content-type"] == "text/plain; charset=utf-8"
    assert HERE in lost.text, "where to go"


# Requests that no client of ours agrees to write


OURSELVES = (b"host", b"127.0.0.1:5757")
LOCALHOST = (b"host", b"localhost:5757")


def ask(
    gate: Gate, *body: Message, path: str = "/", headers: Sequence[tuple[bytes, bytes]]
) -> tuple[int, dict[bytes, bytes]]:
    """The code and the headers of the answer. To read more than ``body`` is an error."""
    coming, answers = iter(body), []

    async def receive() -> Message:
        return next(coming)

    async def send(message: Message) -> None:
        answers.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers,
    }
    asyncio.run(gate(scope, receive, send))
    return answers[0]["status"], dict(answers[0]["headers"])


def part(size: int, more: bool = True) -> Message:
    return {"type": "http.request", "body": b"x" * size, "more_body": more}


@pytest.mark.parametrize(
    "hosts",
    [
        [],
        [OURSELVES, OURSELVES],
        [OURSELVES, (b"host", b"evil.example")],
        [(b"host", b"evil.example"), OURSELVES],
        [LOCALHOST, (b"host", b"evil.example")],
    ],
)
def test_a_request_without_one_clear_address_is_refused(gate, visits, hosts):
    code, _ = ask(gate, part(0, more=False), headers=hosts)
    assert code == 421
    assert visits == []


def test_localhost_never_leads_to_another_site(gate):
    code, _ = ask(gate, path="@evil.example/", headers=[LOCALHOST])
    assert code == 421
    code, headers = ask(gate, path="//evil.example/", headers=[LOCALHOST])
    assert (code, headers[b"location"]) == (307, b"http://127.0.0.1:5757//evil.example/")


def test_a_key_given_twice_is_refused(gate, visits, key):
    twice = [(b"authorization", f"Bearer {key}".encode())] * 2
    code, _ = ask(gate, part(0, more=False), path="/api/listings", headers=[OURSELVES, *twice])
    assert code == 401
    assert visits == []


@pytest.mark.parametrize("length", [None, b"10", b"not a number"])
def test_a_body_is_counted_as_it_comes(gate, visits, length):
    """« Content-Length » may be missing, or a lie."""
    headers = [OURSELVES, *([(b"content-length", length)] if length else [])]
    half = part(MAX_BODY // 2)
    code, _ = ask(gate, half, half, part(0, more=False), headers=headers)
    assert (code, visits) == (200, ["POST /"])
    # One byte too many, and what comes next is not even asked for.
    code, _ = ask(gate, half, half, part(1), headers=headers)
    assert (code, visits) == (413, ["POST /"])


def test_a_body_arrives_whole(browser, ours):
    response = browser.post("/api/searches", content=b"x" * 1000, headers=ours)
    assert response.json() == {"size": 1000}


def test_a_body_sent_one_letter_at_a_time_takes_no_more_room(browser, ours, keys):
    received = []

    async def inside(scope, receive, send) -> None:
        received.append(await receive())
        await JSONResponse({})(scope, receive, send)

    pieces = [part(1)] * 5_000 + [part(0, more=False)]
    ask(Gate(inside, keys, 5757, {}.get), *pieces, headers=[OURSELVES])
    assert received == [part(5_000, more=False)]


def test_a_body_that_never_ends_is_not_waited_for(keys, visits, gate, monkeypatch):
    """Without any key, a program could hold as many as it likes."""
    monkeypatch.setattr(auth, "PATIENCE", 0.05)
    answers, sent = [], iter([part(10)])

    async def receive() -> Message:
        return next(sent, None) or await asyncio.Event().wait()

    async def send(message: Message) -> None:
        answers.append(message)

    scope = {"type": "http", "method": "POST", "path": "/api/session", "headers": [OURSELVES]}
    asyncio.run(gate(scope, receive, send))
    assert (answers[0]["status"], visits) == (408, [])
    assert "trop de temps" in json.loads(answers[1]["body"])["message"]


def test_half_a_body_is_not_taken_for_a_whole_one(gate, visits):
    with pytest.raises(ClientDisconnect):
        ask(gate, part(10), {"type": "http.disconnect"}, headers=[OURSELVES])
    assert visits == []


# --- What an extension may do -----------------------------------------------------


def extension(origin: str = EXTENSION, token: str = TOKEN, **more: str) -> dict[str, str]:
    return {"origin": origin, "authorization": f"Bearer {token}"} | more


@pytest.mark.parametrize(
    "headers",
    [
        extension(),
        extension(**fetched("none", "cors")),
        extension(**fetched("cross-site", "cors")),
        extension("moz-extension://0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"),
    ],
)
def test_an_extension_with_the_token_of_its_browser_may_send_a_page(browser, visits, headers):
    assert browser.post("/api/pages", headers=headers).status_code == 200
    assert visits == ["POST /api/pages by 3"]


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "null",
        "",
        HERE,
        "chrome-extension://abc",
        f"{EXTENSION}q",
        f"{EXTENSION}.evil.example",
        f"https://evil.example/{EXTENSION}",
        EXTENSION.upper(),
        "chrome-extension://" + "1" * 32,
        "moz-extension://evil",
        f"{EXTENSION}, https://evil.example",
    ],
)
def test_a_token_is_of_no_use_to_a_site(browser, visits, origin):
    for path in ("/api/pages", "/api/proofs"):
        assert browser.post(path, headers=extension(origin)).status_code == 403
    assert visits == []


def test_an_extension_asks_who_listens_before_it_shows_its_token(browser, visits):
    """Of a program that is not Scout, it could not take the token back."""
    assert browser.post("/api/proofs", headers={"origin": EXTENSION}).status_code == 200
    assert browser.get("/api/proofs", headers={"origin": EXTENSION}).status_code == 403
    assert visits == ["POST /api/proofs"]


def test_the_pages_of_scout_have_no_proof_to_ask_for(browser, visits, ours):
    assert browser.post("/api/proofs", headers=ours).status_code == 403
    assert browser.post("/api/proofs", headers=ours | {"origin": HERE}).status_code == 403
    assert visits == []


def test_a_page_comes_from_one_extension_and_no_less(gate, visits):
    token = (b"authorization", f"Bearer {TOKEN}".encode())
    origin = (b"origin", EXTENSION.encode())
    for origins in ([], [origin, origin], [origin, (b"origin", b"https://evil.example")]):
        code, _ = ask(gate, path="/api/pages", headers=[OURSELVES, token, *origins])
        assert (code, visits) == (403, [])


@pytest.mark.parametrize(
    "authorization", ["", "Bearer", "Bearer ", "Basic TOKEN", "Bearer TOKENx", "Bearer KEY"]
)
def test_an_extension_without_its_token_sends_nothing(gate, visits, key, authorization):
    """Not even with the key. And nothing is read of what it sends: ``ask`` would fail."""
    held = authorization.replace("TOKEN", TOKEN).replace("KEY", key).encode()
    headers = [OURSELVES, (b"origin", EXTENSION.encode()), (b"authorization", held)]
    code, _ = ask(gate, path="/api/pages", headers=headers)
    assert (code, visits) == (401, [])


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/pages"),
        ("POST", "/api/pages/"),
        ("POST", "/api/captures"),
        ("GET", "/api/captures"),
        ("POST", "/api/browsers"),
        ("GET", "/api/listings"),
        ("POST", "/api/session"),
        ("PUT", "/api/mailbox"),
        ("GET", "/"),
    ],
)
def test_an_extension_may_do_nothing_else(browser, visits, key, method, path):
    for held in (TOKEN, key):
        assert browser.request(method, path, headers=extension(token=held)).status_code == 403
    assert visits == []


def test_the_token_of_a_browser_is_not_the_key(browser, visits):
    headers = {"authorization": f"Bearer {TOKEN}"}
    assert browser.get("/api/listings", headers=headers).status_code == 401
    assert visits == []


def test_a_page_may_be_bigger_than_the_rest(browser, visits):
    sent = b"x" * MAX_PAGE
    assert browser.post("/api/pages", content=sent, headers=extension()).json() == {
        "size": MAX_PAGE
    }
    refused = browser.post("/api/pages", content=sent + b"x", headers=extension())
    assert refused.status_code == 413
    assert "5 Mo au plus" in refused.json()["message"]
    assert len(visits) == 1


def test_a_page_too_is_only_taken_at_our_address(browser, visits):
    headers = extension(host="evil.example")
    assert browser.post("/api/pages", headers=headers).status_code == 421
    assert visits == []


# --- What every answer carries ----------------------------------------------------

EVERYWHERE = {
    "content-security-policy": "default-src 'none'; script-src 'self'; style-src 'self';"
    " connect-src 'self'; font-src 'self'; img-src 'self' https: data:; form-action 'none';"
    " base-uri 'none'; frame-ancestors 'none'; require-trusted-types-for 'script';"
    " trusted-types 'none'",
    "referrer-policy": "no-referrer",
    "x-content-type-options": "nosniff",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
}


@pytest.mark.parametrize(
    ("code", "path", "headers"),
    [
        (200, "/", {}),
        (200, "/api/listings", {"authorization": "Bearer KEY"}),
        (307, "/", {"host": "localhost:5757"}),
        (401, "/api/listings", {}),
        (403, "/", EVIL),
        (403, "/api/listings", EVIL),
        (421, "/", {"host": "evil.example"}),
        (421, "/api/listings", {"host": "evil.example"}),
    ],
)
def test_every_answer_is_protected(browser, key, code, path, headers):
    headers = {name: value.replace("KEY", key) for name, value in headers.items()}
    response = browser.get(path, headers=headers)
    assert response.status_code == code
    check_protection(response)


def test_the_answer_to_a_body_too_big_is_protected_too(browser):
    response = browser.post("/", content=b"x" * (MAX_BODY + 1))
    assert response.status_code == 413
    check_protection(response)


def check_protection(response) -> None:
    assert {name: response.headers.get(name) for name in EVERYWHERE} == EVERYWHERE
    features = response.headers["permissions-policy"].split(", ")
    assert {"camera=()", "geolocation=()", "microphone=()", "payment=()"} <= set(features)
    assert all(feature.endswith("=()") for feature in features)
    kept = "no-store" if response.request.url.path.startswith("/api") else "no-cache"
    assert response.headers.get_list("cache-control") == [kept]


def test_only_a_page_with_a_map_may_create_a_policy_and_a_single_one(browser):
    """Leaflet asks for it. Nothing else changes, and no other address has it."""
    no_policy, one_policy = "; trusted-types 'none'", "; trusted-types default"
    strict = EVERYWHERE["content-security-policy"]
    assert strict.endswith(no_policy)
    for path in ("/bien", "/bien?id=12", "/carte", "/carte?search=3"):
        headers = browser.get(path).headers
        assert headers["content-security-policy"] == strict.removesuffix(no_policy) + one_policy
        assert all(headers[name] == EVERYWHERE[name] for name in EVERYWHERE if name[0] != "c")
    for path in ("/", "/bien/", "/bienvenue", "/carte/x", "/static/map.js", "/%62ien/"):
        assert browser.get(path).headers["content-security-policy"] == strict


def test_the_start_and_the_end_of_the_server_go_through(keys):
    heard = []

    async def inside(scope, receive, send) -> None:
        for step in ("startup", "shutdown"):
            heard.append((await receive())["type"])
            await send({"type": f"lifespan.{step}.complete"})

    with TestClient(Gate(inside, keys, 5757, {}.get)):
        pass
    assert heard == ["lifespan.startup", "lifespan.shutdown"]
