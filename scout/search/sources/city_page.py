"""For a site whose addresses say no town: its pages of results, one town after the other.

Such a site publishes the list of its listings, but an address there holds a number and
nothing more. What it sells in a town is on the results of a search for that town. A
source of this sort says which searches to make and how to read their results. Which one
is due, and what it showed the last time, belongs to ``scout.search.steps.by_town``.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from scout.core.geo import Town, Towns, distance
from scout.core.listing import Kind, ListingDraft
from scout.core.state import SourceInfo
from scout.search.sources.base import Fetch, Page, Target


@dataclass(frozen=True, slots=True)
class TownPage:
    """One search on the site, as « maisons à Nantes ». Its results may take several pages."""

    name: str  # « maison 44109 »: the same at every pass, and no other search has it
    # Of the first page of its results. More than one when the site may write the town in
    # another way: the next address is only asked for when there is nothing at the one before.
    addresses: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class Results:
    """One page of results."""

    # Every listing for sale that it shows, in its order, wanted or not. The town is the one
    # that is written with each: never the one that was asked for. Those that the site adds
    # because they are nearby, or paid for, are left out unless they are results too.
    leads: tuple[ListingDraft, ...]
    following: str | None  # the address of the next page of the same search. None: the last one
    total: int | None = None  # how many listings the site announces, on all its pages together


@runtime_checkable
class TownSource(Protocol):
    """A site to be read town by town. Without memory, like any ``Source``."""

    info: SourceInfo
    # The address of a search that always has results, in a large city. It is asked for when
    # a town has no page: either the site doesn't know this town, or its addresses have changed.
    landmark: str

    async def online(self, fetch: Fetch) -> frozenset[str]:
        """The ``external_id`` of every listing now for sale on the whole site.

        From the files that it publishes, never from its pages. All or nothing, like
        ``Source.discover``: a listing that is in no list any more is taken for withdrawn.
        """
        ...

    def town_pages(self, target: Target) -> Sequence[TownPage]:
        """The searches that, together, show all that the target wants. The largest towns first.

        See ``towns_to_ask``, and ``fewest`` for a site that also shows what is around a town.
        Each one costs a page a day at least: no two of them for the same listings, and none
        for a kind that nobody looks for.
        """
        ...

    def read_results(self, page: Page, towns: Towns) -> Results:
        """What one page of results shows.

        The facts of a lead have ``Origin.ADDRESS``, its price included: they save the page
        of a listing that no search wants. ``SiteChangedError`` when the page holds neither
        results nor what the site writes when there are none. ``PageGoneError`` when it answers
        with something else than a search for one town, such as the whole country.
        """
        ...

    def read_address(self, url: str) -> ListingDraft | None:
        """As in ``Source``."""
        ...

    def read_page(self, page: Page) -> ListingDraft:
        """As in ``Source``."""
        ...


def towns_to_ask(target: Target, kind: Kind) -> list[Town]:
    """Every town where an active search looks for this kind, the most populated first.

    Paris, Lyon and Marseille are asked for by district, and only for those that are wanted.
    A former town stays beside the one that it joined: a site may go on keeping them apart.
    A place that was never a town is left to the town that holds it.
    """
    codes = {code for zone in target.scope.zones if kind in zone.kinds for code in zone.towns}
    found = map(target.towns.get, codes)
    towns = [town for town in found if town is not None and not town.is_place]
    # A former town has no postcode of its own, a district does.
    cities = {town.part_of for town in towns if town.part_of and town.postcodes}
    asked = [town for town in towns if town.insee not in cities]
    return sorted(asked, key=lambda town: (-town.population, town.insee))


def fewest(towns: Sequence[Town], reach: float) -> list[Town]:
    """Some of these towns, so that each of the others is at most ``reach`` km from one of them.

    For a site whose results go that far around the town asked for. In the same order, and
    the same ones at every pass.
    """
    kept: list[Town] = []
    for town in towns:
        spot = town.latitude, town.longitude
        if all(distance(*spot, one.latitude, one.longitude) > reach for one in kept):
            kept.append(town)
    return kept
