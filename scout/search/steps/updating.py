"""Look once a day whether a newer version of Scout was published. Nothing is installed."""

import json
import logging
from datetime import datetime, timedelta

from scout.core.clock import is_within
from scout.core.errors import PageGoneError, SourceError
from scout.core.state import RunReport, SourceInfo
from scout.core.version import read_version
from scout.search.steps.kit import DAY, Doors, Kit, aside
from scout.search.steps.turn import is_welcome
from scout.store.updates import KEY

log = logging.getLogger(__name__)

GITHUB = SourceInfo(
    key=KEY,
    label="Nouvelles versions de Scout",
    home="https://api.github.com",
    kinds=frozenset(),
)
"""Registered among the public services: that is where the user's choice and its pauses are kept."""

LATEST = f"{GITHUB.home}/repos/G-RELIQUET/Scout/releases/latest"
"""The last one that was published, never a draft nor a trial version."""

_REST = timedelta(hours=1)  # after a try that gave nothing


class UpdatePass:
    """A task of the loop. GitHub sees the address of this computer and the version of Scout, like
    every site that Scout visits, and nothing else.

    Nothing is asked before there is a search: a Scout that was just installed, or whose user has
    stopped it, talks to nobody. A try that fails is no trouble of the user: it is only written in
    the log.
    """

    def __init__(self, kit: Kit, web: Doors) -> None:
        self._kit = kit
        self._web = web
        self._tried_at: datetime | None = None

    def wanted(self) -> bool:
        store, now = self._kit.store, self._kit.clock.now()
        if is_within(self._tried_at, _REST, now) or is_within(store.updates.told_at(), DAY, now):
            return False
        state = store.sources.get(GITHUB.key)
        if state is None or not is_welcome(state, now):
            return False
        return store.searches.active_since() is not None

    async def run(self) -> RunReport:
        store, clock = self._kit.store, self._kit.clock
        self._tried_at = clock.now()
        try:
            version = await self._ask()
        except (SourceError, ValueError, RecursionError) as error:
            log.info("No news of the last version of Scout: %s", error)
        else:
            await aside(store.sources.worked, GITHUB.key, clock.now())
            await aside(store.updates.keep, version, clock.now())
        return RunReport()

    async def _ask(self) -> str | None:
        """``ValueError`` for an answer that makes no sense, ``RecursionError`` for one that is
        made of a thousand boxes."""
        try:
            page = await self._web.site(GITHUB).page(LATEST)
        except PageGoneError:
            return None  # nothing was published so far
        said = json.loads(page.text)
        name = said.get("tag_name") if isinstance(said, dict) else None
        version = read_version(name) if isinstance(name, str) else None
        if version is None:
            raise ValueError("this answer names no version")
        return version
