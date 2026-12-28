"""``scout demo``: the real Scout on invented listings, in a folder thrown away at the end.

The loop, its steps, the database and the dashboard are those of every day. Four things
are stand-ins: the sites, the public services, the way to them, and Claude with its gauge.
Whatever the search, its towns get listings: anyone can try the form with their own criteria.
"""

import asyncio
import socket
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from scout.core.clock import SystemClock
from scout.core.lock import FolderLock
from scout.core.logs import start_logging, stop_logging
from scout.core.paths import Home, prepare
from scout.core.settings import DashboardSettings, SearchSettings, Settings
from scout.demo.claude import StandIn
from scout.demo.photos import drawn
from scout.demo.stage import Stage
from scout.store import Store


def run(
    say: Callable[[str], object],
    *,
    blank: bool = False,
    open_browser: Callable[[str], object] = webbrowser.open,
) -> None:
    """Until Ctrl-C. ``blank``: without any search, as on the first day."""
    from scout.dashboard.app import serve  # heavy: only for the commands that need it

    with TemporaryDirectory(prefix="scout-demo-", ignore_cleanup_errors=True) as folder:
        home = Home(Path(folder))
        prepare(home)
        start_logging(home)
        settings = Settings(
            search=SearchSettings(interval_minutes=1), dashboard=DashboardSettings(_free_port())
        )
        store, clock = Store.open(home.database), SystemClock()
        stage = Stage(store, clock.now())
        if not blank:
            stage.play_the_past()
        with FolderLock(home.lock):
            loop = stage.loop(settings, clock)
            thread = threading.Thread(target=asyncio.run, args=[loop.run()], name="loop")
            thread.start()
            try:
                say(
                    "Démonstration : les annonces, les sites, les données publiques, la jauge "
                    "et les réponses de Claude sont inventés."
                )
                claude = StandIn(store, clock, pause=2)
                serve(home, settings, say, open_browser=open_browser, demo=drawn, brain=claude)
            finally:
                loop.request_stop()
                thread.join(timeout=30)
                stop_logging()


def _free_port() -> int:
    """Never the one of the real dashboard, which may be open too."""
    with socket.create_server(("127.0.0.1", 0)) as found:
        return found.getsockname()[1]
