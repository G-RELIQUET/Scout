"""The dashboard as a whole: its pages, then the real server, up to a real program.

The pages are stand-ins, and no browser ever opens.
"""

import asyncio
import gc
import hashlib
import hmac
import io
import json
import logging
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, wait
from functools import partial
from http.client import HTTPConnection
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scout import notify
from scout.brain.runtime import Reply
from scout.core.autostart import Autostart
from scout.core.clock import SystemClock
from scout.core.errors import DashboardError, StoreError
from scout.core.geo import Towns
from scout.core.lock import FolderLock, is_held
from scout.core.logs import start_logging
from scout.core.paths import Home, prepare
from scout.core.settings import DashboardSettings, Settings
from scout.dashboard import app as dashboard
from scout.dashboard.api.tools import Tools
from scout.dashboard.app import PAGES, create_app, serve
from scout.dashboard.auth import Keys
from scout.search import service
from scout.store import Store
from scout.store.database import MIGRATIONS, upgrade
from tests.brain.fake_claude import usage_report
from tests.fakes import FakeBrain, FakeClock, FakeVault

HERE = "http://127.0.0.1:5757"
WINDOWS = sys.platform == "win32"


@pytest.fixture(autouse=True)
def static(tmp_path, monkeypatch) -> Path:
    """One file per page, which holds nothing but its own name."""
    folder = tmp_path / "static"
    folder.mkdir()
    for name in (*PAGES.values(), "base.css", "base.js", "icon.svg", "font.woff2"):
        (folder / name).write_text(name, encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    monkeypatch.setattr(dashboard, "STATIC", folder)
    return folder


# --- The application --------------------------------------------------------------


@pytest.fixture
def keys() -> Keys:
    return Keys("k" * 43, FakeClock())


@pytest.fixture
def app(keys, tmp_path) -> FastAPI:
    tools = Tools(
        store=Store.open(tmp_path / "scout.db"),
        clock=FakeClock(),
        towns=Towns([]),
        settings=Settings(),
        loop_is_running=lambda: False,
        web=httpx2.Client(transport=httpx2.MockTransport(lambda request: httpx2.Response(500))),
        brain=FakeBrain(),
        vault=FakeVault(),
    )
    return create_app(tools, keys, 5757)


@pytest.fixture
def browser(app) -> TestClient:
    return TestClient(app, base_url=HERE, raise_server_exceptions=False, follow_redirects=False)


@pytest.fixture
def signed_in(browser, keys) -> TestClient:
    browser.headers["authorization"] = f"Bearer {keys.redeem(keys.ticket())}"
    return browser


@pytest.mark.parametrize(("address", "file"), PAGES.items())
def test_each_page_has_its_address(browser, address, file):
    page = browser.get(address, params={"id": 12})
    assert (page.status_code, page.text) == (200, file)
    assert page.headers["content-type"] == "text/html; charset=utf-8"


def test_a_page_that_has_not_changed_is_not_sent_again(browser, static):
    seen = {"if-none-match": browser.get("/").headers["etag"]}
    assert browser.get("/", headers=seen).status_code == 304
    (static / "inbox.html").write_text("after an update of Scout", encoding="utf-8")
    assert browser.get("/", headers=seen).text == "after an update of Scout"


def test_files_say_what_they_are_whatever_this_computer_believes(app, keys):
    """On Windows, any program can change what its registry says of « .js »."""
    kinds = {
        "inbox.html": "text/html; charset=utf-8",
        "base.css": "text/css; charset=utf-8",
        "base.js": "text/javascript; charset=utf-8",
        "icon.svg": "image/svg+xml",
        "font.woff2": "font/woff2",
    }
    for name in kinds:
        dashboard.mimetypes.add_type("text/plain", Path(name).suffix)
    browser = TestClient(create_app(app.state.tools, keys, 5757), base_url=HERE)
    for name, kind in kinds.items():
        file = browser.get(f"/static/{name}")
        assert (file.text, file.headers["content-type"]) == (name, kind)


def test_scout_starts_without_its_pages(app, keys, static):
    shutil.rmtree(static)
    browser = TestClient(create_app(app.state.tools, keys, 5757), base_url=HERE)
    assert browser.get("/").status_code == 404


@pytest.mark.parametrize(
    ("method", "address", "code"),
    [
        ("GET", "/nothing", 404),
        ("GET", "/apiculture", 404),
        ("GET", "/static/nothing.js", 404),
        ("GET", "/static/", 404),
        ("POST", "/", 405),
    ],
)
def test_an_unknown_address_leads_back_to_the_first_page(browser, method, address, code):
    page = browser.request(method, address)
    assert page.status_code == code
    assert page.headers["content-type"] == "text/html; charset=utf-8"
    assert '<html lang="fr">' in page.text
    assert '<a href="/">' in page.text
    assert not re.search(r"<script|<style|style=|onclick", page.text), "our own rules forbid it"


def test_an_unknown_address_of_the_api_is_a_problem(signed_in):
    for method in ("GET", "POST", "DELETE"):
        answer = signed_in.request(method, "/api/nothing")
        assert answer.status_code == 404
        assert answer.json().keys() == {"message", "problems"}


@pytest.mark.parametrize(
    "address",
    [
        "/static/%2e%2e/secret.txt",
        "/static/..%2fsecret.txt",
        "/static/%2e%2e%5csecret.txt",
        "/static//secret.txt",
        "/%2e%2e/secret.txt",
        "/static/base.js%00.txt",
    ],
)
def test_nothing_can_be_read_outside_the_folder_of_the_pages(browser, address):
    page = browser.get(address)
    assert page.status_code == 404
    assert page.text != "secret"


def test_nobody_is_told_which_routes_there_are(signed_in):
    for address in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        assert signed_in.get(address).status_code == 404


def test_all_that_holds_data_asks_for_the_key(app, browser):
    routes = [(path, how) for path, known in app.openapi()["paths"].items() for how in known]
    assert len(routes) > 10
    # These come before any key. What a proof tells is of no use without the token it proves.
    held_by_nothing = {
        ("/api/session", "post"),
        ("/api/proofs", "post"),
        ("/extension.zip", "get"),
    }
    from_an_extension = {("/api/pages", "post"): {"origin": f"chrome-extension://{'a' * 32}"}}
    for path, method in set(routes) - held_by_nothing:
        address, headers = re.sub(r"{\w+}", "1", path), from_an_extension.get((path, method))
        answer = browser.request(method, address, headers=headers)
        assert answer.status_code == 401, (method, path)


def test_a_ticket_is_exchanged_for_the_key_once(browser, keys):
    shown = {"ticket": keys.ticket()}
    evil = {"origin": "https://evil.example"}
    assert browser.post("/api/session", json=shown, headers=evil).status_code == 403
    first, second = (browser.post("/api/session", json=shown) for _ in range(2))
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    ((name, key),) = first.json().items()
    assert name == "key"
    assert keys.fits(key)
    assert second.status_code == 403
    assert "« scout start »" in second.json()["message"]


@pytest.mark.parametrize(
    "body", [b"", b"[]", b"{}", b'{"ticket": 1}', b'{"ticket": "a", "b": "secret"}', b"\xff"]
)
def test_what_is_not_a_ticket_is_refused_without_being_logged(browser, caplog, body):
    answer = browser.post(
        "/api/session", content=body, headers={"content-type": "application/json"}
    )
    assert answer.status_code in (400, 422)
    assert answer.json().keys() == {"message", "problems"}
    assert "secret" not in caplog.text


def test_a_browser_is_paired_then_sends_a_page_until_it_is_sent_away(app, browser, keys):
    """All the way through: the page of Scout asks for the token, the extension uses it."""
    ours = {"authorization": f"Bearer {keys.redeem(keys.ticket())}"}
    wanted = {"name": "Chrome sur Mac", "extension": "0b8f3c1e-5a47-4d0e-9c1d-2f6a7b8c9d0e"}
    paired = browser.post("/api/browsers", json=wanted, headers=ours).json()
    origin = {"origin": f"chrome-extension://{'a' * 32}"}
    held = hashlib.sha256(paired["token"].encode()).digest()
    proof = hmac.digest(held, f"127.0.0.1:5757 {'0' * 36}".encode(), "sha256").hex()
    said = browser.post("/api/proofs", json={"asked": "0" * 36}, headers=origin)
    assert (said.status_code, said.json()) == (200, {"proofs": [proof]})
    theirs = origin | {"authorization": f"Bearer {paired['token']}"}
    seen = {"url": "https://agence.example/maison-12", "html": "<h1>Maison</h1>"}
    assert browser.post("/api/pages", json=seen, headers=theirs).status_code == 202
    (known,) = browser.get("/api/browsers", headers=ours).json()
    assert known["last_sent_at"] is not None
    browser.delete(f"/api/browsers/{paired['id']}", headers=ours)
    refused = browser.post("/api/pages", json=seen, headers=theirs)
    assert refused.status_code == 401
    assert "cliquez de nouveau sur cette icône" in refused.json()["message"]
    assert len(app.state.tools.store.captures.latest(9)) == 1


def test_the_extension_is_given_in_a_folder_ready_to_be_loaded(browser, monkeypatch, tmp_path):
    folder = tmp_path / "extension"
    folder.mkdir()
    for name in ("manifest.json", "popup.js", ".DS_Store"):
        (folder / name).write_text(name, encoding="utf-8")
        os.utime(folder / name, (0, 0))  # as some installers leave them: a ZIP starts in 1980
    monkeypatch.setattr(dashboard, "EXTENSION", folder)
    answer = browser.get("/extension.zip")
    assert (answer.status_code, answer.headers["content-type"]) == (200, "application/zip")
    assert answer.headers["content-disposition"] == 'attachment; filename="extension-scout.zip"'
    with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
        held = {name: archive.read(name).decode() for name in archive.namelist()}
    assert held == {
        "extension-scout/manifest.json": "manifest.json",
        "extension-scout/popup.js": "popup.js",
    }


def test_the_extension_that_is_given_can_be_loaded(browser):
    with zipfile.ZipFile(io.BytesIO(browser.get("/extension.zip").content)) as archive:
        manifest = json.loads(archive.read("extension-scout/manifest.json"))
    assert manifest["manifest_version"] == 3


def test_the_answer_to_a_crash_is_protected_too(app, signed_in):
    @app.get("/api/broken")
    def broken() -> None:
        raise RuntimeError("secret")

    answer = signed_in.get("/api/broken")
    assert answer.status_code == 500
    assert "secret" not in answer.text
    assert answer.headers["cache-control"] == "no-store"
    assert "default-src 'none'" in answer.headers["content-security-policy"]


# --- The server -------------------------------------------------------------------


@pytest.fixture
def home(private_home) -> Iterator[Home]:
    home = Home(private_home)
    prepare(home)
    yield home
    scout = logging.getLogger("scout")
    for handler in [h for h in scout.handlers if isinstance(h, logging.FileHandler)]:
        scout.removeHandler(handler)
        handler.close()
    scout.setLevel(logging.NOTSET)
    gc.collect()  # what a server left open is found here, not in the middle of a later test


@pytest.fixture
def port() -> int:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return free.getsockname()[1]


STOP_SIGNALS = [name for name in service.STOP_SIGNALS if hasattr(signal, name)]


def settings(port: int) -> Settings:
    return Settings(dashboard=DashboardSettings(port))


def live(
    home: Home,
    port: int,
    visit: Callable[[str], object] = str,
    how: str = "SIGTERM",
    **options: object,
) -> list[str]:
    """Run the server, visit the address that the browser is given, and stop. What was said."""
    said, visits = [], []

    def open_browser(address: str) -> None:
        visits.append(pool.submit(visit, address))
        wait(visits)
        signal.raise_signal(signal.Signals[how])

    with ThreadPoolExecutor(1) as pool:
        serve(home, settings(port), said.append, open_browser=open_browser, **options)
    for done in visits:
        done.result()
    return said


def visitor(address: str) -> httpx2.Client:
    return httpx2.Client(base_url=address.partition("#")[0], trust_env=False, timeout=5)


def exchange(address: str) -> str:
    """The ticket of this address against the key."""
    _, ticket = address.split("#ticket=")
    with visitor(address) as browser:
        return browser.post("api/session", json={"ticket": ticket}).json()["key"]


def test_from_the_first_word_to_the_last(home, port):
    addresses, pages = [], []

    def visit(address: str) -> None:
        addresses.append(address)
        with visitor(address) as browser:
            page = browser.get("/")
            assert "server" not in page.headers, "it does not say what it runs on"
            pages.append(page.text)
            browser.headers["authorization"] = f"Bearer {exchange(address)}"
            assert browser.get("/api/nothing").status_code == 404

    said = live(home, port, visit)
    assert pages == ["inbox.html"]
    (address,) = addresses
    assert re.fullmatch(rf"http://127\.0\.0\.1:{port}/#ticket=[\w.-]+", address)
    assert said == [
        f"Votre tableau de bord est ouvert : {address} Gardez cette fenêtre ouverte."
        " Pour l'arrêter : Ctrl-C.",
        "Le tableau de bord est arrêté.",
    ]
    assert not is_held(home.dashboard_lock)


def test_nobody_comes_from_another_computer(home, port, monkeypatch):
    listening, work = [], dashboard._work

    def watched(server: object, listener: socket.socket) -> None:
        listening.append(listener.getsockname())
        work(server, listener)

    monkeypatch.setattr(dashboard, "_work", watched)
    live(home, port)
    assert listening == [("127.0.0.1", port)]


@pytest.mark.parametrize("how", STOP_SIGNALS)
def test_every_stop_signal_is_a_normal_end(home, port, how):
    begin = time.monotonic()
    assert live(home, port, how=how)[-1] == "Le tableau de bord est arrêté."
    assert time.monotonic() - begin < 4, "nothing was loading"


@pytest.mark.skipif(WINDOWS, reason="there is no such signal there")
def test_an_ignored_signal_stays_ignored(home, port):
    """That is how ``nohup`` lets it outlive its terminal."""
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    live(home, port, lambda address: signal.raise_signal(signal.SIGHUP))
    assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN


def test_it_runs_on_the_same_kind_of_loop_everywhere(home, port, monkeypatch):
    """That of Windows may stop listening for good when a visitor hangs up too soon. But there,
    it is the only one that can start a program: Claude keeps it.
    """
    loops = []

    class Watched:
        async def ask(self) -> None:
            loops.append(asyncio.get_running_loop())

    def with_its_loop(tools: Tools, *others: object) -> FastAPI:
        app = create_app(tools, *others)

        @app.get("/loop")
        async def loop() -> None:
            loops.append(asyncio.get_running_loop())
            await tools.brain.ask()

        return app

    def visit(address: str) -> None:
        httpx2.get(f"{address.partition('#')[0]}loop", trust_env=False).raise_for_status()

    monkeypatch.setattr(dashboard, "create_app", with_its_loop)
    live(home, port, visit, brain=Watched())
    pages, claude = loops
    assert isinstance(pages, asyncio.SelectorEventLoop)
    assert claude is not pages
    assert claude.is_closed(), "nothing goes on once it has stopped"
    if WINDOWS:
        assert isinstance(claude, asyncio.ProactorEventLoop)


@pytest.mark.parametrize(("spent", "answered"), [("haiku", True), ("sonnet", False)])
def test_a_sentence_waits_for_the_limits_of_its_own_model(home, port, monkeypatch, spent, answered):
    """The loop asks other models: when their week is over, the user may still write a search."""

    class SpentClaude:
        def __init__(self, folder: Path, *, seen: Path) -> None:
            assert (folder, seen) == (home.empty, home.claude)

        async def usage(self) -> dict[str, object]:
            return usage_report(**{spent: 100})

        async def ask(self, prompt: str, *, model: str, **_: object) -> Reply:
            return Reply({"criteria": {}, "trips": [], "wishes": [], "unclear": []}, model, 1, 1, 1)

    answers = []

    def visit(address: str) -> None:
        with visitor(address) as browser:
            browser.headers["authorization"] = f"Bearer {exchange(address)}"
            answers.append(browser.post("api/searches/understand", json={"text": "Une maison"}))

    monkeypatch.setattr(dashboard, "Claude", SpentClaude)
    live(home, port, visit)
    (answer,) = answers
    assert answer.is_success is answered, answer.text
    assert answered or "limite" in answer.json()["message"]


def test_a_sentence_follows_the_limits_set_on_the_page(home, port, monkeypatch):
    class HalfSpentClaude:
        def __init__(self, folder: Path, *, seen: Path) -> None:
            pass

        async def usage(self) -> dict[str, object]:
            return usage_report(session=50)

        async def ask(self, prompt: str, *, model: str, **_: object) -> Reply:
            return Reply({"criteria": {}, "trips": [], "wishes": [], "unclear": []}, model, 1, 1, 1)

    answers = []

    def visit(address: str) -> None:
        with visitor(address) as browser:
            browser.headers["authorization"] = f"Bearer {exchange(address)}"
            for percent in (40, 60):
                chosen = browser.put("api/limits", json={"five_hour_max_percent": percent})
                chosen.raise_for_status()
                asked = browser.post("api/searches/understand", json={"text": "Une maison"})
                answers.append(asked.is_success)

    monkeypatch.setattr(dashboard, "Claude", HalfSpentClaude)
    live(home, port, visit)
    assert answers == [False, True]


def test_it_starts_again_at_once_with_the_same_key(home, port):
    keys = []

    def visit(address: str) -> None:
        keys.append(exchange(address))
        still_open.request("GET", "/")
        still_open.getresponse().read()

    for _ in range(2):  # the server hangs up first: for the system, its port is not free yet
        still_open = HTTPConnection("127.0.0.1", port, timeout=5)
        live(home, port, visit)
        still_open.close()
    assert keys[0] == keys[1]


def test_the_browser_waits_until_the_server_answers(home, port, monkeypatch):
    work = dashboard._work

    def slow(*given: object) -> None:
        time.sleep(0.5)
        work(*given)

    monkeypatch.setattr(dashboard, "_work", slow)
    live(home, port, lambda address: httpx2.get(address, timeout=0.3, trust_env=False))


@pytest.mark.parametrize("breaks", [False, True])
def test_without_a_browser_the_user_copies_the_address(home, port, breaks):
    said, keys = [], []

    def by_hand(address: str) -> None:
        keys.append(exchange(address))
        signal.raise_signal(signal.SIGTERM)

    def open_browser(address: str) -> bool:
        threading.Timer(0.1, by_hand, [address]).start()
        if breaks:
            raise OSError(f"cannot open {address}")
        return False

    start_logging(home, name="dashboard.log")
    serve(home, settings(port), said.append, open_browser=open_browser)
    assert ["copiez cette adresse" in sentence for sentence in said] == [False, True, False]
    assert len(keys) == 1
    assert "ticket" not in (home.logs / "dashboard.log").read_text(encoding="utf-8")


def test_a_page_that_is_almost_there_still_arrives(home, port, monkeypatch):
    begun, answers = threading.Event(), []

    def with_a_slow_page(*tools: object) -> FastAPI:
        app = create_app(*tools)

        @app.get("/slow")
        def slow() -> str:
            begun.set()
            time.sleep(0.3)
            return "at last"

        return app

    def visit(address: str) -> None:
        slow = f"{address.partition('#')[0]}slow"
        answers.append(pool.submit(httpx2.get, slow, trust_env=False))
        assert begun.wait(5)

    monkeypatch.setattr(dashboard, "create_app", with_a_slow_page)
    with ThreadPoolExecutor(1) as pool:
        live(home, port, visit)
    assert answers[0].result().json() == "at last"


def test_a_port_already_taken_is_explained(home, port):
    Keys.load(home.dashboard_key, FakeClock()).save(home.dashboard_key, port)  # the last time
    with (
        socket.create_server(("127.0.0.1", port)),
        pytest.raises(DashboardError) as problem,
    ):
        live(home, port)
    assert str(home.settings_file) in str(problem.value)
    assert f"« port: {port + 1} »" in str(problem.value)
    assert Keys.of_server(home.dashboard_key, FakeClock()) is None, "nobody is led there"


@pytest.mark.skipif(WINDOWS, reason="it refuses by itself")
def test_a_program_that_listens_everywhere_keeps_its_port(home, port, monkeypatch):
    """macOS would let us in, and take our visitors away from it."""
    monkeypatch.setattr(socket.socket, "bind", lambda self, address: None)
    with (
        socket.create_server(("127.0.0.1", 0)) as program,
        pytest.raises(DashboardError, match="déjà prise"),
    ):
        live(home, program.getsockname()[1])


def test_any_other_trouble_with_the_port_is_not_blamed_on_a_program(home, port, monkeypatch):
    def refuses(self: socket.socket, address: object) -> None:
        raise OSError("no such address")

    monkeypatch.setattr(socket.socket, "bind", refuses)
    with pytest.raises(DashboardError, match="Redémarrez"):
        live(home, port)


def test_an_earlier_loop_that_still_runs_must_be_stopped_first(home, port, tmp_path):
    first = tmp_path / "first"
    first.mkdir()
    shutil.copy(MIGRATIONS / "0001_initial.sql", first)
    upgrade(home.database, first)
    with FolderLock(home.lock), pytest.raises(StoreError, match="Arrêtez-la avec Ctrl-C"):
        live(home, port)
    live(home, port)


def test_the_tools_of_the_api(home, port, monkeypatch):
    given = []

    def watched(tools: Tools, *rest: object) -> FastAPI:
        given.append(tools)
        return create_app(tools, *rest)

    monkeypatch.setattr(dashboard, "create_app", watched)
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example:3128")
    live(home, port)
    live(home, port, demo=str.upper)
    tools, invented = given
    address = "https://photos.example/1"
    assert (tools.photo(address), invented.photo(address)) == (address, address.upper())
    assert tools.settings.dashboard.port == port
    assert tools.towns.named("Nantes")
    assert isinstance(tools.autostart, Autostart)
    assert tools.show is notify.show
    assert invented.autostart is invented.show is None  # it leaves the computer alone
    assert not tools.loop_is_running()
    with FolderLock(home.lock):
        assert tools.loop_is_running()
    assert (tools.web.trust_env, tools.web.timeout) == (False, httpx2.Timeout(10))
    assert tools.web.is_closed


def test_nothing_private_is_written_down(home, port, caplog, capfd):
    private = ["/bien?id=private", "/api/private", "/api/session?private=1", "/private"]

    def visit(address: str) -> None:
        private.extend((exchange(address), address.partition("=")[2]))
        with visitor(address) as browser:
            for path in private[:4]:
                browser.get(path)
                browser.post(path, json={"ticket": "private"})
        for request in (b"GET /private HTTP/9\r\n\r\n", b"private\r\n\r\n"):
            speak(port, request)
        upgrade = b"Host: 127.0.0.1\r\nConnection: Upgrade\r\nUpgrade: websocket"
        speak(port, b"GET /private HTTP/1.1\r\n" + upgrade + b"\r\n\r\n")

    start_logging(home, verbose=True, name="dashboard.log")
    caplog.set_level(logging.DEBUG, logger="uvicorn")
    live(home, port, visit)
    written = (home.logs / "dashboard.log").read_text(encoding="utf-8")
    assert "Invalid HTTP request received" in written, "what the server says is kept"
    assert "private" not in written
    assert not any(secret in written for secret in private)
    assert capfd.readouterr() == ("", "")


def speak(port: int, words: bytes) -> bytes:
    """What no browser would say, and what the server answers."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as line:
        line.sendall(words)
        line.shutdown(socket.SHUT_WR)
        return b"".join(iter(partial(line.recv, 65536), b""))


def test_strange_requests_get_nowhere(home, port):
    answers = {}
    here = f"Host: 127.0.0.1:{port}\r\n".encode()

    def visit(address: str) -> None:
        for name, words in {
            "without an address": b"GET / HTTP/1.0\r\n",
            "with two": b"GET / HTTP/1.1\r\n" + here + here,
            "for another site": b"GET http://evil.example/ HTTP/1.1\r\n" + here,
            "to be led away": b"GET @evil.example/ HTTP/1.1\r\nHost: localhost:%d\r\n" % port,
        }.items():
            answers[name] = speak(port, words + b"Connection: close\r\n\r\n").split(b"\r\n")[0]

    live(home, port, visit)
    assert answers == {
        "without an address": b"HTTP/1.1 421 Misdirected Request",
        "with two": b"HTTP/1.1 400 Bad Request",
        "for another site": b"HTTP/1.1 404 Not Found",
        "to be led away": b"HTTP/1.1 421 Misdirected Request",
    }


def test_who_sends_too_much_is_told_so(home, port):
    codes = []

    def visit(address: str) -> None:
        with visitor(address) as browser:
            for body in (b"x" * 5_000_000, iter([b"x" * 100_000] * 50)):
                codes.append(browser.post("/api/session", content=body).status_code)

    live(home, port, visit)
    assert codes == [413, 413]


def test_a_server_that_breaks_down_says_so(home, port, monkeypatch, capfd):
    async def breaks(self: object, sockets: object) -> None:
        raise RuntimeError("no more memory")

    monkeypatch.setattr(dashboard.uvicorn.Server, "serve", breaks)
    monkeypatch.setattr(dashboard, "_answers", lambda port: True)
    start_logging(home, name="dashboard.log")
    with pytest.raises(DashboardError, match=r"dashboard\.log"):
        serve(home, settings(port), str, open_browser=str)
    assert "no more memory" in (home.logs / "dashboard.log").read_text(encoding="utf-8")
    assert capfd.readouterr().err == ""


# Two of them


def test_one_that_stops_leaves_its_place(home, port):
    before = FolderLock(home.dashboard_lock)
    before.__enter__()
    leaving = threading.Timer(0.5, before.__exit__, (None, None, None))
    leaving.start()
    assert live(home, port)[0].startswith("Votre tableau de bord est ouvert")
    leaving.join()


def test_one_that_no_longer_answers_is_explained(home, port, monkeypatch):
    monkeypatch.setattr(dashboard, "PATIENCE", 0)
    with (
        FolderLock(home.dashboard_lock),
        pytest.raises(DashboardError, match="il ne répond pas"),
    ):
        live(home, port)


# The program itself

PROGRAM = """
from functools import partial

import tests.conftest  # no network in this process either
from scout.core.logs import start_logging
from scout.core.paths import find_home, prepare
from scout.core.settings import load_settings
from scout.dashboard import app

home = find_home()
prepare(home)
start_logging(home, name="dashboard.log")
say = partial(print, flush=True)
app.serve(home, load_settings(home.settings_file), say, open_browser=lambda address: True)
"""

STUCK = """
import time
from scout.dashboard import app

create_app = app.create_app

def with_a_page_that_never_loads(*tools):
    made = create_app(*tools)

    @made.get("/stuck")
    def stuck():
        print("stuck", flush=True)
        time.sleep(60)

    return made

app.create_app = with_a_page_that_never_loads
"""


@pytest.fixture
def program(private_home, port) -> Iterator[Callable[..., subprocess.Popen]]:
    """Starts it in a process of its own. ``first`` is what to change in it."""
    private_home.mkdir(exist_ok=True)
    (private_home / "scout.yaml").write_text(f"dashboard:\n  port: {port}\n", encoding="utf-8")
    started = []

    def start(first: str = "") -> subprocess.Popen:
        process = subprocess.Popen(
            [sys.executable, "-c", first + PROGRAM],
            cwd=Path(__file__).parents[2],
            env={**os.environ, "PYTHONUTF8": "1"},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            # There, only a group of its own can be told to stop.
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0,
        )
        started.append(process)
        return process

    yield start
    for process in started:
        process.kill()
        process.communicate()


def address_given_by(process: subprocess.Popen) -> tuple[str, bool]:
    """And whether it is the page of another one."""
    line = process.stdout.readline()
    assert line, process.stderr.read()
    return re.search(r"http://\S+", line).group(), "déjà" in line


def stop(process: subprocess.Popen, how: str = "SIGINT") -> None:
    process.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signal.Signals[how])
    output, errors = process.communicate(timeout=20)
    assert (process.returncode, errors) == (0, "")
    assert output.splitlines()[-1] == "Le tableau de bord est arrêté."


def test_a_second_command_opens_the_page_of_the_first(home, program):
    first = program()
    address, _ = address_given_by(first)
    key = exchange(address)

    said, opened = [], []
    serve(home, settings(1024), said.append, open_browser=opened.append)
    (other,) = opened
    assert said == [f"Votre tableau de bord est déjà ouvert dans une autre fenêtre : {other}"]
    assert other.partition("#")[0] == address.partition("#")[0], "where the first one really is"
    assert exchange(other) == key
    stop(first)


def test_two_commands_at_once_agree_on_one_key(program):
    both = [program(), program()]
    addresses, guests = zip(*map(address_given_by, both), strict=True)
    assert sorted(guests) == [False, True]
    assert len({exchange(address) for address in addresses}) == 1
    assert both[guests.index(True)].wait(timeout=20) == 0
    stop(both[guests.index(False)])


def test_a_page_that_never_loads_does_not_hold_the_program(program):
    process = program(first=STUCK)
    address, _ = address_given_by(process)
    with ThreadPoolExecutor(1) as pool, visitor(address) as browser:
        pool.submit(browser.get, "/stuck")
        assert process.stdout.readline() == "stuck\n"
        begin = time.monotonic()
        stop(process, "SIGTERM")
        assert time.monotonic() - begin < 30  # the page would take 60


def test_with_no_browser_the_address_is_given(home, monkeypatch):
    """``scout start`` types it nowhere else."""
    prepare(home)
    Keys.load(home.dashboard_key, SystemClock()).save(home.dashboard_key, 5757)
    monkeypatch.setattr(dashboard, "_answers", lambda port: True)
    said: list[str] = []
    assert not dashboard.reopen(home, said.append)  # nobody holds the folder
    with FolderLock(home.dashboard_lock):
        assert dashboard.reopen(home, said.append, open_browser=lambda address: False)
        assert dashboard.reopen(home, said.append, open_browser=lambda address: True)
    [sentence] = said
    assert "copiez cette adresse" in sentence
    assert "http://127.0.0.1:5757/#ticket=" in sentence
