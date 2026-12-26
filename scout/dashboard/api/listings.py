"""Properties to sort, one property, and those the user follows."""

from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from scout.core.criteria import CRITERIA, Search
from scout.core.decision import Choice
from scout.core.geo import Towns
from scout.core.listing import LABELS, Facts, Kind, Listing
from scout.core.mentions import mention
from scout.core.verdict import Outcome, wish_of
from scout.dashboard.api import wording
from scout.dashboard.api.decisions import describe
from scout.dashboard.api.tools import Chosen, Id, Offset, Tools, Unable, Using
from scout.dashboard.schemas import (
    EstateCard,
    EstatePage,
    Inbox,
    Link,
    ListingSent,
    Missing,
    Place,
    Price,
    Reason,
    Refused,
    SearchVerdict,
    Tracked,
)
from scout.store.board import Estate, Tab


async def _after_the_decisions(tools: Using) -> None:
    """Who decides and leaves at once is ahead of the database: their choice waits for the loop
    to stop writing. The next page waits too, or it would not know of it.
    """
    async with tools.turn:
        pass


router = APIRouter(dependencies=[Depends(_after_the_decisions)])
PAGE = 30
_FOLLOWED = (Choice.TO_CONTACT, Choice.VISIT_PLANNED, Choice.VISITED, Choice.GIVEN_UP)
_OUTCOMES = {
    Outcome.KEPT: "retenue",
    Outcome.TO_CHECK: "à vérifier",
    Outcome.DISCARDED: "écartée",
}
_HOME = ("price", "living_area", "rooms", "bedrooms", "energy_class", "year_built")
_EXPECTED = {
    Kind.HOUSE: {*_HOME, "land_area"},
    Kind.APARTMENT: {*_HOME, "floor", "lift"},
    Kind.LAND: {"price", "land_area"},
    Kind.BUILDING: {"price", "living_area", "energy_class", "year_built"},
}
_EXPECTED_OF_ALL = {"kind", "price"}


@router.get("/searches/{search_id}/inbox")
def inbox(
    tools: Using,
    search_id: Id,
    tab: Tab = Tab.NEW,
    because: str | None = None,
    offset: Offset = 0,
) -> Inbox:
    """``PAGE`` properties at a time. ``because``: only those that this criterion discards.

    404 when there is no such search.
    """
    search = tools.store.searches.get(search_id)
    if search is None:
        raise Unable(404, "Cette recherche n'existe plus. Choisissez-en une autre.")
    drawer = tools.store.board.inbox(search_id, tab, because=because, limit=PAGE, offset=offset)
    sites, here = _sites(tools), Place(search_id=search_id, tab=tab)
    return Inbox(
        estates=[
            _card(
                tools,
                _tidy(estate, tools.towns),
                sites,
                _verdict(search, estate),
                here,
            )
            for estate in drawer.estates
        ],
        total=drawer.total,
        counts=drawer.counts,
        refusals=[
            Refused(key=key, label=CRITERIA[key].label, estates=estates)
            for key, estates in drawer.refusals.items()
        ],
    )


@router.get("/estates/{estate_id}")
def estate(tools: Using, estate_id: Id, search_id: Chosen = None) -> EstatePage:
    """All that Scout knows of a property. ``search_id`` chooses the verdict of its card,
    else the first search that it concerns. Those that the user stopped are left out: what
    they concluded is no longer kept up to date.

    Everything stated is shown, with where it comes from. ``missing`` names what a buyer
    expects for this kind of property and that no field states: price, areas, rooms,
    bedrooms, energy class, year, floor and lift for a flat, land for a house. When a
    description speaks of it, its sentence is there: Claude has not read it yet.
    """
    found = tools.store.board.estate(estate_id)
    if found is None:
        raise Unable(404, "Ce bien n'existe plus. Revenez à la liste pour en choisir un autre.")
    found = _tidy(found, tools.towns)
    sites, searches = _sites(tools), tools.store.searches.all(active_only=True)
    verdicts = {
        search.id: _verdict(search, found) for search in searches if search.id in found.verdicts
    }
    first = verdicts.get(search_id) or next(iter(verdicts.values()), None)
    return EstatePage(
        card=_card(tools, found, sites, first, _drawer(found, searches)),
        listings=[_listing(tools, listing, sites) for listing in found.listings],
        missing=_missing(found),
        verdicts=list(verdicts.values()),
    )


@router.get("/tracked")
def tracked(
    tools: Using,
    choice: Annotated[list[Choice], Query()] = _FOLLOWED,
    offset: Offset = 0,
) -> Tracked:
    """``PAGE`` properties at a time, among those that the user sorted this way.

    ``discarded`` only when asked for: to undo.
    """
    board, sites = tools.store.board, _sites(tools)
    active = tools.store.searches.all(active_only=True)
    return Tracked(
        estates=[
            _card(tools, _tidy(estate, tools.towns), sites, None, _drawer(estate, active))
            for estate in board.decided(choice, limit=PAGE, offset=offset)
        ],
        counts=board.choices(),
    )


class _Sites(dict[str, str]):
    """« Safti » for « safti ». A site that Scout no longer reads only keeps its key."""

    def __missing__(self, key: str) -> str:
        return key.capitalize()


def _sites(tools: Tools) -> _Sites:
    """To be read once per request, whatever the number of listings."""
    return _Sites({state.info.key: state.info.label for state in tools.store.sources.all()})


def _tidy(estate: Estate, towns: Towns) -> Estate:
    """The same, its towns written properly: an address only says « l-hay-les-roses »."""

    def rename(listing: Listing) -> Listing:
        names = {town.name for town in towns.of(listing.known)}
        if len(names) != 1:
            return listing
        (name,) = names
        facts = (replace(f, value=name) if f.name == "city" else f for f in listing.facts)
        return replace(listing, facts=tuple(facts))

    return replace(estate, listings=tuple(map(rename, estate.listings)))


def _drawer(estate: Estate, searches: Iterable[Search]) -> Place | None:
    """The best of its drawers, when several searches look at it."""
    places = [
        Place(search_id=search.id, tab=tab) for search in searches if (tab := estate.tab(search.id))
    ]
    return min(places, key=lambda place: list(Tab).index(place.tab), default=None)


def _card(
    tools: Tools,
    estate: Estate,
    sites: Mapping[str, str],
    verdict: SearchVerdict | None,
    drawer: Place | None,
) -> EstateCard:
    first = estate.listings[0]
    known = first.known
    online = [listing for listing in estate.listings if listing.withdrawn_at is None]
    # Without a price today, there is nothing to compare the former ones with.
    changed = known.price is not None and len(first.prices) > 1
    return EstateCard(
        id=estate.id,
        title=wording.title(first),
        kind=known.kind,
        kind_label=LABELS.get(known.kind),
        city=known.city,
        postcode=known.postcode,
        price=known.price,
        price_per_m2=_price_per_m2(known),
        previous_price=first.prices[-2].price if changed else None,
        price_changed_at=first.prices[-1].seen_at if changed else None,
        living_area=known.living_area,
        land_area=known.land_area,
        rooms=known.rooms,
        bedrooms=known.bedrooms,
        energy_class=known.energy_class,
        photo=next(map(tools.photo, first.photos), None),
        photo_count=len(first.photos) or None if known.photo_count is None else known.photo_count,
        links=[
            Link(source=sites[each.source], url=each.url, online=each.withdrawn_at is None)
            for each in estate.listings
        ],
        online=bool(online),
        opened=first.opened_at is not None,
        unreadable=_unreadable(first),
        first_seen_at=first.first_seen_at,
        published_at=first.published_at,
        drawer=drawer,
        verdict=verdict,
        decision=describe(estate.decision) if estate.decision else None,
    )


def _price_per_m2(known: Facts) -> int | None:
    area = known.living_area or (known.land_area if known.kind is Kind.LAND else None)
    return round(known.price / area) if known.price and area else None


def _listing(tools: Tools, listing: Listing, sites: Mapping[str, str]) -> ListingSent:
    return ListingSent(
        id=listing.id,
        source=sites[listing.source],
        url=listing.url,
        title=wording.title(listing),
        description=listing.description,
        online=listing.withdrawn_at is None,
        opened=listing.opened_at is not None,
        unreadable=_unreadable(listing),
        published_at=listing.published_at,
        first_seen_at=listing.first_seen_at,
        last_seen_at=listing.last_seen_at,
        withdrawn_at=listing.withdrawn_at,
        photos=list(map(tools.photo, listing.photos)),
        facts=wording.facts(listing),
        prices=[Price(price=point.price, seen_at=point.seen_at) for point in listing.prices],
    )


def _unreadable(listing: Listing) -> bool:
    return listing.opened_at is not None and not listing.page_read


def _missing(estate: Estate) -> list[Missing]:
    stated = {fact.name for listing in estate.listings for fact in listing.facts}
    expected = _EXPECTED.get(estate.listings[0].known.kind, _EXPECTED_OF_ALL)
    unread = [
        f"{listing.title}\n{listing.description}"
        for listing in estate.listings
        if listing.read_at is None
    ]
    return [
        Missing(
            label=label, quote=next(filter(None, (mention(text, name) for text in unread)), None)
        )
        for name, (label, _) in wording.FACTS.items()
        if name in expected - stated
    ]


def _verdict(search: Search, estate: Estate) -> SearchVerdict:
    verdict = estate.verdicts[search.id]
    order = {key: rank for rank, key in enumerate(CRITERIA)}
    return SearchVerdict(
        search_id=search.id,
        search=search.name,
        outcome=verdict.outcome,
        label=_OUTCOMES[verdict.outcome],
        score=None if verdict.score is None else round(verdict.score),
        summary=verdict.summary,
        reasons=[
            Reason(
                key=judgment.key,
                label=wish_of(judgment.key) or CRITERIA[judgment.key].label,
                level=judgment.level,
                finding=judgment.finding,
                strict=judgment.strict,
                text=judgment.reason,
                quote=judgment.quote,
            )
            for judgment in sorted(
                verdict.judgments, key=lambda each: order.get(each.key, len(order))
            )
        ],
    )
