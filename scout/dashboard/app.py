"""The server of the dashboard: its pages, its API, and what protects them."""

import asyncio
import errno
import io
import logging
import mimetypes
import signal
import socket
import sys
import threading
import time
import webbrowser
import zipfile
from collections.abc import Callable, Mapping
from contextlib import suppress
from functools import partial
from pathlib import Path

import httpx2
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from scout import notify
from scout.brain.calls import Asks, Brain, OnItsOwnLoop
from scout.brain.guard import Guard
from scout.brain.runtime import Claude
from scout.core.autostart import Autostart
from scout.core.clock import Clock, SystemClock
from scout.core.errors import AlreadyRunningError, DashboardError
from scout.core.geo import load_towns
from scout.core.lock import FolderLock, is_held
from scout.core.paths import Home
from scout.core.secrets import Keychain
from scout.core.settings import Settings
from scout.dashboard.api import install
from scout.dashboard.api.tools import Tools, Unable
from scout.dashboard.auth import Gate, Keys, is_api
from scout.dashboard.schemas import Received, Sent
from scout.store import Store

log = logging.getLogger(__name__)

STATIC = Path(__file__).parent / "static"
EXTENSION = Path(__file__).parents[1] / "extension"
"""What the browser of the user needs to send a page. Given by ``GET /extension.zip``."""

PAGES: Mapping[str, str] = {
    "/": "inbox.html",
    "/bien": "listing.html",  # /bien?id=12
    "/carte": "map.html",
    "/suivi": "tracked.html",
    "/baisses": "drops.html",
    "/recherche": "search.html",
    "/sources": "sources.html",
    "/etat": "status.html",
    "/ajouter": "add.html",
    "/bienvenue": "welcome.html",
}
"""One file per page, in ``STATIC``. They hold no data: ``base.js`` asks the API for it."""

PATIENCE = 10  # seconds, for the server of another command to answer

# On Windows, any program may have changed what the system says of these, and a browser
# refuses a script that calls itself plain text.
_KINDS = {
    ".html": "text/html",
    ".css": "text/css",
    ".js": "text/javascript",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}

_LOST = """\
<!doctype html>
<html lang="fr">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>Page introuvable - Scout</title>
<link rel="stylesheet" href="/static/base.css">
<main>
<h1>Cette page n'existe pas</h1>
<p><a href="/">Voir les nouveautés</a></p>
</main>
"""


class _Ticket(Received):
    ticket: str


class _Key(Sent):
    key: str


def create_app(tools: Tools, keys: Keys, port: int) -> FastAPI:
    """``PAGES``, ``/static``, the API (``api.install``) and ``Gate`` around it all.

    - ``POST /api/session`` with ``{"ticket": "…"}`` answers ``{"key": "…"}``, or 403.
    - ``GET /extension.zip``, to anybody: as public as the pages, it holds no data either.
    - An unknown address is a 404: a ``Problem`` under ``/api``, else a small French page
      with a link to the first one.
    - No page of documentation, and no list of the routes.
    """
    app = FastAPI(openapi_url=None)  # what the pages of documentation are made from
    install(app, tools)

    for ending, kind in _KINDS.items():
        mimetypes.add_type(kind, ending)
    static = StaticFiles(directory=STATIC, check_dir=False)
    app.mount("/static", static)
    for address, file in PAGES.items():
        app.add_route(address, partial(_page, static, file))

    @app.post("/api/session")
    def session(shown: _Ticket) -> _Key:
        key = keys.redeem(shown.ticket)
        if key is None:
            raise Unable(
                403,
                "Cette adresse a déjà servi, ou date de plus de cinq minutes. Dans un terminal,"
                " tapez « scout start » pour en obtenir une nouvelle.",
            )
        return _Key(key=key)

    @app.get("/extension.zip")
    def extension() -> Response:
        name = 'attachment; filename="extension-scout.zip"'
        return Response(_zipped(EXTENSION), 200, {"Content-Disposition": name}, "application/zip")

    explained = app.exception_handlers[HTTPException]

    @app.exception_handler(HTTPException)
    async def lost(request: Request, error: HTTPException) -> Response:
        if is_api(request.scope["path"]):
            return await explained(request, error)
        return HTMLResponse(_LOST, error.status_code)

    # Not ``add_middleware``: the answer to a crash comes from outside of those.
    stack = app.build_middleware_stack()
    app.middleware_stack = Gate(stack, keys, port, tools.store.browsers.holds)
    return app


def _zipped(folder: Path) -> bytes:
    """With a folder around its files: once unzipped, that is what a browser asks for."""
    held = io.BytesIO()
    # An installer may give its files no date, that is 1970, which a ZIP can't write.
    with zipfile.ZipFile(held, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as archive:
        for file in sorted(folder.iterdir()):
            if not file.name.startswith("."):  # « .DS_Store »
                archive.write(file, f"extension-scout/{file.name}")
    return held.getvalue()


async def _page(static: StaticFiles, file: str, request: Request) -> Response:
    return await static.get_response(file, request.scope)


def serve(
    home: Home,
    settings: Settings,
    say: Callable[[str], object],
    *,
    open_browser: Callable[[str], object] = webbrowser.open,
    demo: Callable[[str], str] | None = None,
    brain: Asks | None = None,
) -> None:
    """``scout dashboard``: hold ``home.dashboard_lock`` and answer until asked to stop.

    ``home`` is prepared and the log started by the caller. ``say`` must not log what it
    is given: the address holds a ticket. ``demo``: the listings are invented, every page
    says so, and this draws their photos, each from its address. ``brain`` then answers in
    place of Claude.

    - Already running for this folder: its page is opened again, and that is all. The
      port that it uses is kept beside its key, in ``home.dashboard_key``.
    - The database is opened with ``loop_is_running``: an earlier loop that still runs
      must be stopped first, and the ``StoreError`` says so.
    - A port in use by another program: ``DashboardError``, which says how to choose
      another one in ``scout.yaml``.
    - Once it answers, ``say`` gives the address, and the browser opens it with a ticket.
      No browser: the user copies the address, which still works for ``TICKET_LASTS``.
    - Ctrl-C and the stop signals of ``scout.search.service`` are normal ends, within a
      few seconds even when a page is loading.
    - The log never holds the key, a ticket, or the parameters of an address. The API only
      names there the route that went wrong.
    """
    for library in ("uvicorn", "asyncio"):
        logging.getLogger(library).addHandler(_OUR_LOG)
    treat_stop_signals_as_ctrl_c()
    clock = SystemClock()
    give_up = time.monotonic() + PATIENCE
    while True:
        try:
            with FolderLock(home.dashboard_lock), suppress(KeyboardInterrupt):
                _run(home, settings, clock, say, open_browser, demo, brain)
            say("Le tableau de bord est arrêté.")
            return
        except AlreadyRunningError as error:
            # Perhaps it is only starting, or stopping: then the next try will tell.
            other = Keys.of_server(home.dashboard_key, clock)
            if other and _answers(other[1]):
                address = _address(*other)
                say(f"Votre tableau de bord est déjà ouvert dans une autre fenêtre : {address}")
                _open(address, say, open_browser)
                return
            if time.monotonic() > give_up:
                raise DashboardError(
                    "Le tableau de bord est déjà lancé, mais il ne répond pas. Arrêtez-le avec"
                    " « scout stop », puis réessayez."
                ) from error


def reopen(
    home: Home,
    say: Callable[[str], object],
    open_browser: Callable[[str], object] = webbrowser.open,
) -> bool:
    """Open the page of the dashboard that runs for this folder. False when none answers."""
    if not is_held(home.dashboard_lock):  # another program may have taken its port
        return False
    other = Keys.of_server(home.dashboard_key, SystemClock())
    if other is None or not _answers(other[1]):
        return False
    address = _address(*other)
    _open(address, lambda sentence: say(f"{sentence} {address}"), open_browser)
    return True


def _run(
    home: Home,
    settings: Settings,
    clock: Clock,
    say: Callable[[str], object],
    open_browser: Callable[[str], object],
    demo: Callable[[str], str] | None,
    brain: Asks | None,
) -> None:
    """Until ``KeyboardInterrupt``. The lock is ours."""
    port = settings.dashboard.port
    keys = Keys.load(home.dashboard_key, clock)
    with (
        _reserve(port, home) as listener,
        httpx2.Client(trust_env=False, timeout=10) as web,
    ):
        keys.save(home.dashboard_key, port)
        store = Store.open(home.database, loop_is_running=is_held(home.lock))
        claude = Claude(home.empty, seen=home.claude)
        model, limits = settings.claude.sentence_model, store.limits.applied
        guard = Guard(claude, settings.claude, clock, [model], limits=limits)
        asks = OnItsOwnLoop(brain or Brain(claude, guard, store.brain_calls, clock))
        tools = Tools(
            store=store,
            clock=clock,
            towns=load_towns(),
            settings=settings,
            loop_is_running=partial(is_held, home.lock),
            web=web,
            brain=asks,
            vault=Keychain(),
            demo=demo,
            autostart=None if demo else Autostart(home),
            show=None if demo else notify.show,
        )
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(tools, keys, port),
                host="127.0.0.1",
                port=port,
                lifespan="off",
                ws="none",
                log_config=None,
                access_log=False,
                server_header=False,
                proxy_headers=False,
                timeout_graceful_shutdown=2,
            )
        )
        # Its threads die with the program: a request that takes forever can't hold it.
        thread = threading.Thread(target=_work, args=(server, listener), daemon=True)
        thread.start()
        try:
            if any(_answers(port) for _ in range(5)):
                log.info("The dashboard answers on port %s", port)
                address = _address(keys, port)
                say(
                    f"Votre tableau de bord est ouvert : {address} Gardez cette fenêtre ouverte."
                    " Pour l'arrêter : Ctrl-C."
                )
                _open(address, say, open_browser)
                while thread.is_alive():
                    thread.join(0.2)  # on Windows, Ctrl-C is only heard in between
        finally:
            server.should_exit = True
            thread.join(5)
            asks.close()
    raise DashboardError(
        "Le tableau de bord s'est arrêté sur une erreur imprévue. Relancez-le. Si cela continue,"
        f" montrez « {home.logs / 'dashboard.log'} » à la personne qui vous aide."
    )


def _work(server: uvicorn.Server, listener: socket.socket) -> None:
    """On the same kind of loop everywhere. With the usual one of Windows, a visitor who hangs up
    too soon may leave the dashboard deaf for good: Python 3.13 still has this defect (gh-93821).
    This one can't start a program there: hence ``OnItsOwnLoop``.
    """
    try:
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(server.serve([listener]))
    except Exception:
        log.exception("The server has failed")


def _reserve(port: int, home: Home) -> socket.socket:
    """The port, ours before the user is told anything."""
    listener = socket.socket()
    try:
        if sys.platform == "win32":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            # Without this, the port stays shut for a minute after a stop. With it, macOS
            # also lets us take the place of a program that listens on every address.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with socket.socket() as visitor:
                visitor.settimeout(1)
                if visitor.connect_ex(("127.0.0.1", port)) == 0:
                    raise OSError(errno.EADDRINUSE, "somebody answers there")
        listener.bind(("127.0.0.1", port))
        listener.listen()
    except OSError as error:
        listener.close()
        # The second one is how Windows says that another program has reserved it.
        if error.errno in (errno.EADDRINUSE, errno.EACCES):
            raise DashboardError(
                f"L'adresse du tableau de bord est déjà prise par un autre programme (port {port})."
                f" Pour en choisir une autre, écrivez dans « {home.settings_file} » une ligne"
                " « dashboard: », puis sur la ligne suivante deux espaces et"
                f" « port: {port + 1} ». Relancez ensuite le tableau de bord."
            ) from error
        raise DashboardError(
            "Cet ordinateur n'a pas laissé Scout ouvrir le tableau de bord. Redémarrez-le, puis"
            " réessayez."
        ) from error
    return listener


def _answers(port: int) -> bool:
    """Whether a server does, within two seconds."""
    with suppress(httpx2.HTTPError):
        httpx2.get(f"http://127.0.0.1:{port}/", trust_env=False, timeout=2)
        return True
    return False


def _address(keys: Keys, port: int) -> str:
    """The ticket stays in the browser: what follows a « # » is never sent."""
    return f"http://127.0.0.1:{port}/#ticket={keys.ticket()}"


def _open(
    address: str, say: Callable[[str], object], open_browser: Callable[[str], object]
) -> None:
    opened: object = False
    with suppress(Exception):  # not even logged: its message may hold the address
        opened = open_browser(address)
    if opened is False:
        say(
            "Aucun navigateur ne s'est ouvert : copiez cette adresse dans le vôtre. Elle sert une"
            " fois, dans les cinq minutes."
        )


def treat_stop_signals_as_ctrl_c() -> None:
    """A service manager, a closed terminal, a closed Windows console.

    Python raises ``KeyboardInterrupt`` for each. A second one ends the wait of the first.
    """
    for name in ("SIGTERM", "SIGHUP", "SIGBREAK"):
        number = getattr(signal, name, None)
        # An ignored signal stays ignored: that is how ``nohup`` keeps a program alive.
        if number is not None and signal.getsignal(number) is not signal.SIG_IGN:
            signal.signal(number, signal.default_int_handler)


class _OurLog(logging.Handler):
    """What the server complains about, which would otherwise land on the user's screen."""

    def emit(self, record: logging.LogRecord) -> None:
        log.handle(record)


_OUR_LOG = _OurLog()
