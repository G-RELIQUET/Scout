"""What a public service is, and how it is asked.

An enricher says what there is to ask, and how to read what comes back. Everything else is done
for it: the pace and the refusals by ``scout.search.fetch``, when to ask, when to ask again and
the database by ``scout.search.steps.enriching``.
"""

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import timedelta
from typing import Any, Protocol

from scout.core.criteria import Trip
from scout.core.errors import TRIES_AGAIN, PageGoneError, SiteBrokenError
from scout.core.geo import Towns
from scout.core.listing import Facts
from scout.core.public import Said, Service
from scout.core.state import SourceInfo
from scout.search.sources.base import Fetch

CLOSED = f"Ce service est fermé pour le moment. {TRIES_AGAIN}"
CHANGED = (
    "Ce service a changé ses réponses, et Scout ne sait plus les lire."
    " Si cela dure, mettez Scout à jour."
)
"""What every enricher says the same way, for ``SiteBrokenError`` and ``SiteChangedError``."""


class ServiceClosedError(SiteBrokenError):
    """It sends whoever asks to a page for people. Maybe one of its machines only, and the same
    question has its answer a moment later: see ``scout.search.steps.enriching``."""


Open = Callable[[SourceInfo], Fetch]
"""The door of one of the sites of a service: ``Web.site``."""


class Enricher(Protocol):
    """One public service. Without memory: the same object serves for every pass."""

    service: Service
    # Its hosts, without any kind. The key of the first one is ``service`` itself: that is where
    # the user turns the service off, and where its state is kept.
    sites: tuple[SourceInfo, ...]
    lasts: timedelta  # how long an answer is good for

    def questions(
        self, homes: Iterable[Facts], trips: Iterable[Trip], towns: Towns
    ) -> Iterable[str]:
        """What there is to ask, in the words that ``scout.core`` looks for: ``towns_to_ask``,
        ``place_of``, ``travel.questions``. Nothing about the user, nor about their searches.

        ``homes``: the most useful first, and the questions in the same order. The same one may
        come several times. Called on thousands of homes: quick, and silent.
        """
        ...

    def together(self, about: Sequence[str], towns: Towns) -> Iterable[Sequence[str]]:
        """The same questions, by groups for ``answer``: what one of them gives is saved before
        the next one is asked."""
        ...

    async def answer(self, about: Sequence[str], site: Open, towns: Towns) -> Mapping[str, Said]:
        """Ask one of these groups. A line for each of its questions: an answer, or why there is
        none, when the service itself says so.

        Only through ``Fetch.page``: ``file`` would keep the address of a trip on the disk.
        Whatever goes wrong is a ``SourceError``, and no answer is made up from half of one.
        """
        ...


async def ask(fetch: Fetch, url: str) -> Any:
    """The JSON behind this address.

    A page for people in its place: that is how a public service says that it is closed for
    repairs. See ``read`` too.
    """
    try:
        return json.loads(await read(fetch, url))
    except ValueError as error:
        raise ServiceClosedError(CLOSED) from error


async def read(fetch: Fetch, url: str) -> str:
    """The text behind this address. One that leads elsewhere, or to nothing: it is closed."""
    try:
        return (await fetch.page(url)).text
    except PageGoneError as error:
        raise ServiceClosedError(CLOSED) from error


def one_by_one(about: Sequence[str], towns: Towns) -> Iterable[Sequence[str]]:
    """The ``together`` of a service that answers a single question at a time."""
    return ([one] for one in about)
