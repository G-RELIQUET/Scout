"""What the tests of the pages in a real browser share: see ``conftest.py`` too."""

import os
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import httpx2
import uvicorn

from scout.core.geo import load_towns
from scout.core.settings import Settings
from scout.core.state import LoopSnapshot, LoopStatus, TaskName
from scout.core.verdict import Judgment, Outcome, Verdict
from scout.dashboard.api.tools import Tools
from scout.dashboard.app import create_app
from scout.dashboard.auth import Keys
from scout.store import Store
from tests.fakes import START, FakeBrain, FakeClock, FakeVault, a_listing

DEMO = (
    "from scout import demo;"
    "demo.run(lambda said: print(said, flush=True), blank={}, open_browser=lambda address: True)"
)


# A pass has ended with something to show.
HAS_FOUND = """
    fetch("/api/status", {
        headers: { Authorization: `Bearer ${localStorage.getItem("scout-key")}` },
    }).then((answer) => answer.json())
      .then(({ runs, searching }) => runs.some((run) => run.found) && !searching)
"""


@contextmanager
def demonstration(blank: bool = False) -> Iterator[tuple[str, subprocess.Popen]]:
    """Its address, with a ticket, and its program."""
    program = subprocess.Popen(
        [sys.executable, "-c", DEMO.format(blank)],
        cwd=Path(__file__).parents[2],
        env={**os.environ, "PYTHONUTF8": "1"},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
    )
    with program:
        try:
            seen = ""
            while not (found := re.search(r"http://127\.0\.0\.1:\d+/#\S+", seen)):
                line = program.stdout.readline()
                assert line, f"the demonstration has not started: {seen}"
                seen += line
            yield found[0], program
        finally:
            program.terminate()


@contextmanager
def served(
    store: Store, brain: FakeBrain | None = None, *, runs: bool = True, **more: object
) -> Iterator[str]:
    """The dashboard on this database, and its address with a ticket. ``brain`` answers it,
    ``runs`` says whether the loop does, and ``more`` goes to its tools."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
        keys = Keys("k" * 43, FakeClock())
        nowhere = httpx2.Client(transport=httpx2.MockTransport(lambda _: httpx2.Response(500)))
        tools = Tools(
            store=store,
            clock=FakeClock(),
            towns=load_towns(),
            settings=Settings(),
            loop_is_running=lambda: runs,
            web=nowhere,
            brain=brain or FakeBrain(),
            vault=FakeVault(),
            **more,
        )
        app = create_app(tools, keys, port)
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", ws="none", log_config=None))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
        thread.start()
        try:
            yield f"http://127.0.0.1:{port}/#ticket={keys.ticket()}"
        finally:
            server.should_exit = True
            thread.join(20)


def at_work(store: Store, *tasks: TaskName) -> None:
    """The loop runs, and does this right now."""
    now = {"status": LoopStatus.RUNNING, "started_at": START, "heartbeat_at": START}
    store.loop.save(LoopSnapshot(**now, working_on=tasks))


def add_home(
    store: Store, name: str, *reasons: Judgment, hours: int = 0, stock=False, outcome=Outcome.KEPT
) -> int:
    """A house that the search keeps, first seen so many hours after the start."""
    draft = a_listing(options={"external_id": name, "title": f"Maison {name}"})
    seen = START + timedelta(hours=hours)
    home = store.listings.save(draft, seen, starting_stock=stock, whole_page=True)
    [search] = store.searches.all()
    verdict = Verdict(outcome, reasons)
    store.matches.save(search.id, {home.listing.property_id: verdict}, seen)
    return home.listing.property_id


def until(true: Callable[[], bool], why: str) -> None:
    """What the page sends takes a moment to reach the server."""
    end = time.monotonic() + 30
    while not true():
        assert time.monotonic() < end, why
        time.sleep(0.02)
