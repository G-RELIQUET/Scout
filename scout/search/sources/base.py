"""What a source is, and what it may ask of its site.

A source says where to look and how to read. Everything else is done for it: the
pace and the refusals by ``scout.search.fetch``, the database by ``scout.search.steps``.
"""

import logging
from dataclasses import dataclass
from typing import Protocol

from scout.core.geo import Towns
from scout.core.listing import ListingDraft
from scout.core.scope import Scope
from scout.core.state import SourceInfo

GONE = "Cette annonce n'est plus en ligne sur ce site."
CHANGED = "Ce site a changé ses pages, et Scout ne sait plus les lire."
"""What every source says the same way, for ``PageGoneError`` and ``SiteChangedError``."""

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Page:
    """A page as the site sent it."""

    url: str  # where it was found in the end: a site may send Scout to another address
    text: str


class Fetch(Protocol):
    """One site, through Scout's only door to the web.

    The door alone applies the rules of docs/sources.md: declared name, ``robots.txt``,
    one request at a time, the pace, the daily limit, the stop at the first refusal.
    A source can neither go round them nor forget them. Whatever goes wrong with the
    site is a ``SourceError``.
    """

    async def file(self, url: str) -> bytes:
        """A list that the site publishes, as it is: maybe zipped.

        From the copy on disk when the site says that nothing has changed. A file that
        is no longer there is a ``SiteChangedError``.
        """
        ...

    async def page(self, url: str) -> Page:
        """The page of a listing, always fresh. It counts in the daily limit.

        ``PageGoneError`` when there is none any more, ``PageClosedError`` when
        ``robots.txt`` asks not to open it, ``DailyLimitError`` when it has to wait.
        """
        ...

    async def results(self, url: str) -> Page:
        """A page that shows several listings: those of a town, or a part of the whole list.

        For a site that publishes no file, or whose files don't say enough. It counts in the
        daily limit, and fails like ``page``.
        """
        ...

    def pages_left(self) -> int:
        """How many pages may still be opened today, of both sorts."""
        ...

    def results_left(self) -> int:
        """How many of them may be pages of results: half of the day at most.

        The other half is for the listings found there. To be asked before a search is begun:
        one that takes several pages may go beyond.
        """
        ...


def says_less(source: SourceInfo, page: Page) -> None:
    """For a page that lost the data of its own scripts, and is read without them.

    The essential is still there, but not whether the home is sold.
    """
    log.warning("%s: this page says less than usual: %s", source.key, page.url)


@dataclass(frozen=True, slots=True)
class Target:
    """What the active searches look for, as far as an address can tell."""

    scope: Scope
    towns: Towns
    local: bool = False  # for the site of an agency around there

    def wants(self, lead: ListingDraft) -> bool:
        """Whether its page is worth opening. A doubt counts as a yes.

        A listing that names no town is no doubt on the site of a network, which sells all
        over the country: it is left aside. On the site of a local agency, it is one.
        """
        known = lead.known
        towns = [town.insee for town in self.towns.of(known)]
        if self.local and not towns:
            return any(known.kind is None or known.kind in one.kinds for one in self.scope.zones)
        return self.scope.may_hold(known.kind, towns)


@dataclass(frozen=True, slots=True, kw_only=True)
class Survey:
    """The whole list of a site at one moment."""

    # Those the target wants, known by their address only. The most recent last, when
    # the site lets it be known: Scout opens it first.
    leads: tuple[ListingDraft, ...]
    listed: int | None  # listings for sale in the whole list. None when nobody knows
    unplaced: int = 0  # those whose town was not recognised, and that are left aside
    # Every listing of the whole list, by ``external_id``, wanted or not. For a site whose
    # addresses say no town: nothing else tells whether a listing already known was looked for.
    online: frozenset[str] | None = None


class Source(Protocol):
    """One site. Without memory: the same object serves for every pass."""

    info: SourceInfo

    async def discover(self, target: Target, fetch: Fetch) -> Survey:
        """Every listing now for sale on this site. Opens no page of a listing.

        All or nothing: a file that is missing, unreadable or cut raises a
        ``SourceError``, because a listing absent from a survey is taken for withdrawn.
        A lead holds all that the list says of it, its price included: a price that changes
        there is followed without opening the page.
        """
        ...

    def read_address(self, url: str) -> ListingDraft | None:
        """What the address of a listing for sale says of it. None for any other address.

        Its facts have ``Origin.ADDRESS``. Called on a hundred thousand addresses at
        each pass: quick, and silent.
        """
        ...

    def read_page(self, page: Page) -> ListingDraft:
        """The whole listing, read without AI, with the same ``external_id``.

        Its facts have ``Origin.FIELD``. What the page does not say is left out, and so
        is what may mean « not filled in »: a box left empty by the agent is not a
        « no ». ``SoldError`` when the page itself says that the property is sold or
        withdrawn, ``NoHomeError`` when it is no home for sale. ``PageGoneError`` when it is
        another page: that may be the fault of the site. ``SiteChangedError`` when what it
        relies on is not there any more.
        """
        ...
