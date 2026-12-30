"""Properties to sort, one property, those the user follows, and those that cost less."""

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from itertools import islice
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from scout.core.criteria import CRITERIA, Search
from scout.core.decision import KEPT_CHOICES, Choice
from scout.core.french import bare
from scout.core.geo import Towns
from scout.core.home import as_one
from scout.core.home import lowered as fallen
from scout.core.listing import LABELS, Facts, Kind, Listing, strongest
from scout.core.mentions import mention
from scout.core.portals import BY_KEY, PASTED
from scout.core.price_story import Cause, Drop
from scout.core.scope import Scope, zone_of
from scout.core.state import Texts
from scout.core.verdict import Judgment, Outcome, rank_of, trip_of, wish_of
from scout.dashboard.api import prices, wording
from scout.dashboard.api.around import around, trips_of, way_to
from scout.dashboard.api.decisions import describe
from scout.dashboard.api.tools import (
    Chosen,
    Id,
    Offset,
    Tools,
    Unable,
    Using,
    after_the_decisions,
)
from scout.dashboard.schemas import (
    Apart,
    EstateCard,
    EstatePage,
    Inbox,
    Link,
    ListingSent,
    Lowered,
    LoweredHome,
    MaybeSame,
    Missing,
    Place,
    Price,
    Reason,
    Refused,
    SearchVerdict,
    SeenReceived,
    Tracked,
    TripTime,
)
from scout.store.board import Estate, Tab
from scout.store.drops import MaybeBack
from scout.store.homes import Joined
from scout.store.listings import OUT_OF_SIGHT

router = APIRouter(dependencies=[Depends(after_the_decisions)])
PAGE = 30
_DOUBTS = 10
_FOLLOWED = (*KEPT_CHOICES, Choice.GIVEN_UP)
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
    times = way_to(tools, search.trips)
    return Inbox(
        estates=[
            _card(
                tools,
                _tidy(estate, tools.towns),
                sites,
                _verdict(search, estate, sites),
                here,
                times,
            )
            for estate in drawer.estates
        ],
        total=drawer.total,
        counts=drawer.counts,
        refusals=[
            Refused(key=key, label=_label(key), estates=estates)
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

    ``outside``: a listing that the user sent, or that came by an alert, may be of no concern to
    their searches. It is then in none of the drawers, and this page says why.

    What a site asks not to show of its text is nowhere on the page, not even in a quote.
    """
    found = tools.store.board.estate(estate_id)
    if found is None:
        raise Unable(404, "Ce bien n'existe plus. Revenez à la liste pour en choisir un autre.")
    found = _tidy(found, tools.towns)
    sites, searches = _sites(tools), tools.store.searches.all(active_only=True)
    verdicts = {
        search.id: _verdict(search, found, sites)
        for search in searches
        if search.id in found.verdicts
    }
    first = verdicts.get(search_id) or next(iter(verdicts.values()), None)
    names, times = sites.names(found.listings), way_to(tools, trips_of(searches))
    beside = around(tools, found.whole.known, searches)
    return EstatePage(
        card=_card(tools, found, sites, first, _drawer(found, searches), times),
        listings=[
            _listing(tools, listing, sites, names[listing.id], found.joined.get(listing.id))
            for listing in found.listings
        ],
        facts=wording.facts(found.listings, names, sites.quotable(found.listings)),
        missing=_missing(found, sites),
        verdicts=list(verdicts.values()),
        outside=None if verdicts else _outside(tools, found, searches),
        around=beside,
        bargain=prices.bargain(found, beside.market, tools.clock.now()),
        apart=[
            Apart(
                id=other.home,
                listing_id=min(other.sources),
                sources=list(map(sites.label, other.sources.values())),
            )
            for other in tools.store.homes.taken_apart(found.id)
        ],
    )


@router.get("/tracked")
def tracked(
    tools: Using,
    choice: Annotated[list[Choice], Query()] = _FOLLOWED,
    loved: bool = False,
    offset: Offset = 0,
) -> Tracked:
    """``PAGE`` properties at a time, among those that the user sorted this way. ``loved``: only
    those with a heart.

    ``discarded`` only when asked for: to undo.
    """
    board, sites = tools.store.board, _sites(tools)
    active = tools.store.searches.all(active_only=True)
    times = way_to(tools, trips_of(active))
    return Tracked(
        estates=[
            _card(tools, _tidy(estate, tools.towns), sites, None, _drawer(estate, active), times)
            for estate in board.decided(choice, loved=loved, limit=PAGE, offset=offset)
        ],
        counts=board.choices(),
        loved=board.hearts(),
    )


@router.get("/drops")
def lowered(tools: Using, offset: Offset = 0) -> Lowered:
    """``PAGE`` properties at a time whose price went down, the last noticed ahead: those to
    sort, those that the user keeps, and those they had found too dear.

    ``maybe``: homes just put on sale that may be one that is gone, for less.
    """
    noted, total = tools.store.drops.lowered(PAGE, offset)
    sites, now = _sites(tools), tools.clock.now()
    active = tools.store.searches.all(active_only=True)
    times = way_to(tools, trips_of(active))

    def card(estate: Estate) -> EstateCard:
        return _card(tools, estate, sites, None, _drawer(estate, active), times)

    found = [(one, tools.store.board.estate(one.home)) for one in noted]
    homes = [(one, _tidy(estate, tools.towns)) for one, estate in found if estate is not None]
    estates = []
    for one, estate in homes:
        says, clues = prices.lowered(estate, one.drop, now)
        # What the seller gave up, even when the price has moved a little since.
        known = dict(card(estate))
        known |= {"previous_price": one.drop.before, "price_changed_at": one.drop.at}
        estates.append(
            LoweredHome(**known, says=says, clues=clues, dropped_at=one.drop.at, is_new=one.is_new)
        )
    maybe = [
        MaybeSame(
            now=card(back),
            was=card(was),
            listing_id=pair.listing_id,
            says=prices.less(drop.before, back.whole.known.price or drop.price),
            reasons=list(pair.reasons),
        )
        for pair, back, was, drop in islice(_maybe_back(tools), _DOUBTS)
    ]
    return Lowered(estates=estates, total=total, maybe=maybe)


@router.post("/drops/seen", status_code=204)
def drops_seen(tools: Using, seen: SeenReceived) -> None:
    """These are on the screen of the user: they are no longer news."""
    tools.store.drops.seen({one.id: one.dropped_at for one in seen.homes}, tools.clock.now())


def _maybe_back(tools: Tools) -> Iterator[tuple[MaybeBack, Estate, Estate, Drop]]:
    """Those that came once another one was gone, and that would cost less than it did if they
    were the same home. Each once, with the one it looks like most."""
    asked: set[int] = set()
    for pair in tools.store.drops.maybe_back():
        if pair.home in asked:
            continue
        back, was = map(tools.store.board.estate, (pair.home, pair.was))
        if back is None or was is None:
            continue
        ours = {one.id for one in back.listings}
        held = fallen([*was.listings, *back.listings])
        last = held[-1] if held else None
        came_after = last is not None and last.cause is Cause.RELISTED
        if came_after and last.listing_id in ours and last.was_id not in ours:
            asked.add(pair.home)
            yield pair, _tidy(back, tools.towns), _tidy(was, tools.towns), last


class _Sites:
    """What the pages need of the sites. One that Scout no longer reads only keeps its key."""

    def __init__(self, known: Mapping[str, tuple[str, Texts]]) -> None:
        self._known = known

    def label(self, key: str) -> str:
        """« Safti » for « safti », the name of an agency for the address of its site. A site
        that Scout doesn't read is called as the user knows it, by its address if need be."""
        if key in self._known:
            return self._known[key][0]
        if key == PASTED:
            return "Texte collé"
        portal = BY_KEY.get(key)
        return portal.label if portal else key if "." in key else key.capitalize()

    def names(self, listings: Sequence[Listing]) -> dict[int, str]:
        """Of the site of each listing. Two agents of a network may sell the same home:
        « IAD n° 1 », « IAD n° 2 ».
        """
        labels, names = [self.label(one.source) for one in listings], {}
        for rank, (one, label) in enumerate(zip(listings, labels, strict=True), start=1):
            alone = labels.count(label) == 1
            names[one.id] = label if alone else f"{label} n°\u00a0{labels[:rank].count(label)}"
        return names

    def texts(self, key: str) -> Texts:
        return self._known[key][1] if key in self._known else Texts.FREE

    def shown(self, listing: Listing) -> str:
        """What the page may show of its text."""
        is_free = self.texts(listing.source) is not Texts.EXTRACT
        return listing.description if is_free else wording.extract(listing.description)

    def quotable(self, listings: Sequence[Listing]) -> Callable[[str], bool]:
        """Whether these words, that one of the listings of a home says, may be shown."""
        if all(self.texts(one.source) is not Texts.EXTRACT for one in listings):
            return lambda quote: True
        texts = [bare(f"{one.title}\n{self.shown(one)}") for one in listings]
        return lambda quote: any(bare(quote) in text for text in texts)


def _sites(tools: Tools) -> _Sites:
    """To be read once per request, whatever the number of listings."""
    return _Sites(tools.store.sources.known())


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


def _outside(tools: Tools, estate: Estate, searches: Sequence[Search]) -> str | None:
    """None too when its verdict is yet to come: the zone may have changed a moment ago."""
    online = [listing for listing in estate.listings if listing.withdrawn_at is None]
    if not online:
        return None
    known, towns = as_one(online).known, tools.towns
    reaches = tools.store.public.reaches(trips_of(searches))
    zones = [zone_of(search, towns, reaches) for search in searches]
    if any(Scope((zone,)).concerns(known, towns) for zone in zones):
        return None
    return wording.outside([known.kind is None or known.kind in zone.kinds for zone in zones])


def _drawer(estate: Estate, searches: Iterable[Search]) -> Place | None:
    """The best of its drawers, when several searches look at it."""
    places = [
        Place(search_id=search.id, tab=tab) for search in searches if (tab := estate.tab(search.id))
    ]
    return min(places, key=lambda place: list(Tab).index(place.tab), default=None)


def _card(
    tools: Tools,
    estate: Estate,
    sites: _Sites,
    verdict: SearchVerdict | None,
    drawer: Place | None,
    times: Callable[[Facts], list[TripTime]],
) -> EstateCard:
    first, whole = estate.listings[0], estate.whole
    known = whole.known
    online = [listing for listing in estate.listings if listing.withdrawn_at is None]
    # Without a price today, there is nothing to compare the former ones with.
    costs = whole.prices
    changed = known.price is not None and len(costs) > 1
    pictured = next((one for one in estate.listings if one.photos == whole.photos != ()), None)
    if changed and costs[-2].price < known.price:
        # Nobody asks for more when the cheapest listing has just gone.
        own = next(one.prices for one in estate.listings if one.id == whole.id)
        changed = len(own) > 1 and own[-2].price < own[-1].price
    return EstateCard(
        id=estate.id,
        title=wording.title(first),
        kind=known.kind,
        kind_label=LABELS.get(known.kind),
        city=known.city,
        postcode=known.postcode,
        price=known.price,
        price_per_m2=_price_per_m2(known),
        previous_price=costs[-2].price if changed else None,
        price_changed_at=costs[-1].seen_at if changed else None,
        living_area=known.living_area,
        land_area=known.land_area,
        rooms=known.rooms,
        bedrooms=known.bedrooms,
        energy_class=known.energy_class,
        trips=times(known),
        photos=_photos(tools, pictured, sites) if pictured else [],
        photo_count=len(whole.photos) or None if known.photo_count is None else known.photo_count,
        links=[
            Link(source=sites.label(each.source), url=each.url, online=each.withdrawn_at is None)
            for each in estate.listings
        ],
        online=bool(online),
        lost=_is_lost(first),
        channel=first.channel,
        opened=first.opened_at is not None,
        unreadable=_unreadable(first),
        first_seen_at=whole.first_seen_at,
        published_at=whole.published_at,
        drawer=drawer,
        verdict=verdict,
        decision=describe(estate.decision) if estate.decision else None,
    )


def _is_lost(listing: Listing) -> bool:
    """Whether it went out of sight, rather than out of the list of its site, or sold."""
    gone_at = listing.withdrawn_at
    if gone_at is None or listing.closed_at is not None:
        return False
    return gone_at - listing.last_seen_at >= OUT_OF_SIGHT


def _price_per_m2(known: Facts) -> int | None:
    area = known.living_area or (known.land_area if known.kind is Kind.LAND else None)
    return round(known.price / area) if known.price and area else None


def _listing(
    tools: Tools, listing: Listing, sites: _Sites, name: str, joined: Joined | None
) -> ListingSent:
    texts = sites.texts(listing.source)
    return ListingSent(
        id=listing.id,
        source=name,
        url=listing.url,
        title=wording.title(listing),
        description=sites.shown(listing),
        reserve=wording.UNDER_THE_TEXT.get(texts),
        online=listing.withdrawn_at is None,
        lost=_is_lost(listing),
        channel=listing.channel,
        opened=listing.opened_at is not None,
        unreadable=_unreadable(listing),
        published_at=listing.published_at,
        first_seen_at=listing.first_seen_at,
        last_seen_at=listing.last_seen_at,
        withdrawn_at=listing.withdrawn_at,
        photos=_photos(tools, listing, sites),
        prices=[Price(price=point.price, seen_at=point.seen_at) for point in listing.prices],
        joined=wording.together(joined),
    )


def _photos(tools: Tools, listing: Listing, sites: _Sites) -> list[str]:
    """Those that may be shown out of their site: a single one, when it only allows an extract."""
    is_extract = sites.texts(listing.source) is Texts.EXTRACT
    return list(map(tools.photo, listing.photos[:1] if is_extract else listing.photos))


def _unreadable(listing: Listing) -> bool:
    return listing.opened_at is not None and not listing.page_read


def _missing(estate: Estate, sites: _Sites) -> list[Missing]:
    stated = {name for listing in estate.listings for name in strongest(listing.facts)}
    expected = _EXPECTED.get(estate.whole.known.kind, _EXPECTED_OF_ALL)
    unread = [listing for listing in estate.listings if listing.read_at is None]
    shown = [f"{one.title}\n{sites.shown(one)}" for one in unread]
    whole = [one.description for one in unread]

    def first(texts: Iterable[str], name: str) -> str | None:
        return next(filter(None, (mention(text, name) for text in texts)), None)

    missing = []
    for name, (label, _) in wording.FACTS.items():
        if name in expected - stated:
            quote = first(shown, name)
            further = quote is None and first(whole, name) is not None
            missing.append(Missing(label=label, quote=quote, further=further))
    return missing


def _verdict(search: Search, estate: Estate, sites: _Sites) -> SearchVerdict:
    verdict, may_quote = estate.verdicts[search.id], sites.quotable(estate.listings)
    return SearchVerdict(
        search_id=search.id,
        search=search.name,
        outcome=verdict.outcome,
        label=_OUTCOMES[verdict.outcome],
        score=None if verdict.score is None else round(verdict.score),
        summary=verdict.summary,
        reasons=[
            _reason(judgment, may_quote)
            for judgment in sorted(verdict.judgments, key=lambda each: rank_of(each.key))
        ],
    )


def _label(key: str) -> str:
    """A wish and a trip have the words of the user."""
    return wish_of(key) or trip_of(key) or CRITERIA[key].label


def _reason(judgment: Judgment, may_quote: Callable[[str], bool]) -> Reason:
    quote = judgment.quote if judgment.quote and may_quote(judgment.quote) else None
    return Reason(
        key=judgment.key,
        label=_label(judgment.key),
        level=judgment.level,
        finding=judgment.finding,
        strict=judgment.strict,
        text=judgment.reason if quote else wording.unquoted(judgment.reason),
        quote=quote,
    )
