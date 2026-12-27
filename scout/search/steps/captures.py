"""What the user sends, by the extension or by hand, made into listings.

Nothing is ever asked of the site that a page comes from: all that Scout knows of it is what the
user was looking at. Rules read it first. What they can't read waits for Claude: ``reading`` then
comes back to ``Reception.keep``.
"""

import hashlib
import logging
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from urllib.parse import urlsplit

from scout.brain.schemas import PageRead
from scout.core.agency import Standing
from scout.core.capture import Capture
from scout.core.errors import CaptureError, NoHomeError, SiteChangedError, SoldError, StoreError
from scout.core.french import bare
from scout.core.listing import (
    READ_FACTS,
    Channel,
    Fact,
    Facts,
    Kind,
    Listing,
    ListingDraft,
    Origin,
    Seller,
    Transaction,
    merge,
)
from scout.core.portals import BY_KEY, PASTED, is_under, portal_of, why_not
from scout.core.state import RunReport
from scout.search.group import says_the_same
from scout.search.local.anypage import Left, left_to_read, read_any
from scout.search.local.base import LONGEST, host_of, secure
from scout.search.local.base import Reader as AgencyReader
from scout.search.mail.base import NAMELESS
from scout.search.sources.base import Page, Source
from scout.search.sources.city_page import TownSource
from scout.search.sources.text import facts
from scout.search.steps.grouping import find_home
from scout.search.steps.judging import judge_property
from scout.search.steps.kit import Kit, aside
from scout.search.words import may_be_an_offer, price_on_request, says_sold, with_words
from scout.store.listings import Saved
from scout.store.matches import TRIES

log = logging.getLogger(__name__)

_SOLD = "Ce bien n'est plus à vendre : l'annonce le dit vendu, sous compromis ou retiré."
_NOT_FOR_SALE = "Cette annonce n'est pas celle d'un logement à vendre : Scout ne la garde pas."
_NO_PAGE_OF_A_HOME = (
    "Scout n'a pas trouvé d'annonce ici. Ouvrez la page d'un seul bien, et non une liste de"
    " résultats, puis recommencez."
)
_NO_TEXT_OF_A_HOME = (
    "Scout n'a pas trouvé d'annonce dans ce texte. Copiez toute l'annonce, avec son prix et sa"
    " description, puis recommencez."
)
_NO_PAGE_OF_AN_OFFER = (
    "Scout n'a pas reconnu ici un logement à vendre, avec son prix et sa surface : il n'a rien"
    " gardé de cette page. Si c'est bien une annonce, copiez son texte, et collez-le dans « Coller"
    " une annonce »."
)
_NO_TEXT_OF_AN_OFFER = (
    "Scout n'a pas trouvé dans ce texte le prix d'un logement : il ne l'a pas gardé. Copiez toute"
    " l'annonce, avec son prix et sa surface, puis recommencez."
)
_UNREADABLE = (
    "Cette page est trop longue, ou trop mal écrite, pour que Scout la lise. Copiez le texte de"
    " l'annonce, et collez-le dans « Coller une annonce »."
)
_TOO_LITTLE = (
    "Cette annonce en dit trop peu pour être triée : il y manque le prix, ou bien la surface et la"
    " ville."
)
_NOT_BY_AI = (
    "Scout n'a pas su lire cette page, et ce site ne veut pas qu'une IA lise ses textes : Claude"
    " ne peut pas prendre le relais."
)
_IN_VAIN = (
    "Claude n'a pas réussi à lire cette page. Copiez le texte de l'annonce, et collez-le dans"
    " « Coller une annonce »."
)
_IN_VAIN_AGAIN = (
    "Claude n'a pas réussi à lire ce texte. Vérifiez qu'il parle d'un seul bien, avec son prix,"
    " puis recommencez."
)
_BUG = (
    "Un défaut de Scout l'a empêché de lire cet envoi. Mettez Scout à jour ; si le problème dure,"
    " signalez-le."
)


@dataclass(frozen=True, slots=True)
class _Name:
    """What Scout calls a listing, whoever it comes from."""

    source: str
    external_id: str


_AREAS = ("living_area", "land_area")
_ALIKE = 0.03
"""Two areas of the same home are never further apart: « 112 m² », then « 111,6 m² »."""
_ROUNDED = 0.5
"""m². Closer than that, they are one figure: two flats of a building are often alike, not equal."""


class Reception:
    """Reads what the user sends, one at a time. Blocking: to be called ``aside``.

    Whatever happens, what was sent ends up read, refused with a reason, or left to Claude: a page
    that Scout can't read must not come back at every pass.
    """

    def __init__(
        self,
        kit: Kit,
        sources: Sequence[Source | TownSource] = (),
        readers: Sequence[AgencyReader] = (),
    ) -> None:
        self._kit = kit
        self._store = kit.store
        self._sources = sources
        self._readers = readers

    def read(self, capture: Capture) -> Saved | None:
        """By rules. What came of it. None when nothing did, or not yet.

        - Its name is the one that its site gives it, when its address is that of one listing
          alone. Else that of the listing which Scout already has of this very home, from the
          same address: see ``_in_its_place``. Else the address itself, or its own words for a
          text, and for a second home at the same address.
        - It tells of the day when it was sent. It may wait for days, for Scout to be started or
          for Claude: what an alert has said since is more recent.
        - Of one that Scout has already read on its site, only the price is taken: it may have
          dropped since, and for the rest the reader of this site misses less. When rules find
          no home in what was sent, nothing is taken: it may be gone.
        - Rules have the last word only when they find the essential: a price, a kind, a town, an
          area and a description. Else Claude is asked, a page that looks like no home for sale
          included: the user takes it for one. But never about one that has nothing of an offer:
          see ``may_be_an_offer``.
        """
        return self._settle(capture, self._by_rules)

    def keep(self, capture: Capture, found: PageRead | None) -> Saved | None:
        """What Claude read in it. None: no home, or several of them."""
        return self._settle(capture, lambda sent: self._by_claude(sent, found))

    def give_up(self, capture: Capture) -> None:
        """Claude gave no answer about it. After ``TRIES``, the user is told."""
        if self._store.captures.in_vain(capture.id) >= TRIES:
            pasted = capture.channel is Channel.PASTE
            problem = _IN_VAIN_AGAIN if pasted else _IN_VAIN
            self._store.captures.refuse(capture.id, problem, self._kit.clock.now())

    def _settle(self, capture: Capture, read: Callable[[Capture], Saved | None]) -> Saved | None:
        try:
            saved = read(capture)
        except StoreError:
            raise
        except CaptureError as refusal:
            problem = str(refusal)
        except Exception:
            log.exception("what the user sent can't be read: %s", capture.url)
            problem = _BUG
        else:
            if saved is not None:
                self._store.captures.became(capture.id, saved.listing.id, self._kit.clock.now())
            return saved
        self._store.captures.refuse(capture.id, problem, self._kit.clock.now())
        return None

    def _by_rules(self, capture: Capture) -> Saved | None:
        name = self._name(capture)
        names = {"source": name.source, "external_id": name.external_id}
        page = Page(capture.url or "", capture.content)
        draft, otherwise = None, _NOT_BY_AI
        if capture.channel is not Channel.PASTE:
            try:
                draft = read_any(page, **names, seller=self._seller(name.source))
            except SoldError:
                raise self._sold(capture, _shown_there(page, name)) from None
            except NoHomeError:
                otherwise = _NOT_FOR_SALE
            except SiteChangedError:
                pass
        if known := self._read_on_its_site(name):
            return self._again(capture, known, draft)
        for_us_alone = name.source in self._store.sources.reserved()
        if draft is not None and (for_us_alone or self._tells_all(draft)):
            return self._save(capture, draft)
        if for_us_alone:
            raise CaptureError(otherwise)
        self._leave_to_claude(capture, page)
        return None

    def _leave_to_claude(self, capture: Capture, page: Page) -> None:
        left, pasted = Left(capture.content), capture.channel is Channel.PASTE
        if not pasted:
            try:
                left = left_to_read(page)
            except SiteChangedError:
                raise CaptureError(_UNREADABLE) from None
        text = "\n\n".join(filter(None, (capture.title, left.text)))
        url = capture.url
        of_a_listing = url is not None and self._called_by_its_site(url) is not None
        if not may_be_an_offer(text, expected=pasted or of_a_listing):
            raise CaptureError(_NO_TEXT_OF_AN_OFFER if pasted else _NO_PAGE_OF_AN_OFFER)
        self._store.captures.leave_to_claude(capture.id, text, left.photos)

    def _by_claude(self, capture: Capture, found: PageRead | None) -> Saved:
        pasted = capture.channel is Channel.PASTE
        if found is None:
            raise CaptureError(_NO_TEXT_OF_A_HOME if pasted else _NO_PAGE_OF_A_HOME)
        known = merge(found.facts)
        if known.transaction is Transaction.RENT or known.kind is Kind.OTHER:
            raise CaptureError(_NOT_FOR_SALE)
        which = (known.living_area, known.land_area, known.city, known.postcode)
        price = known.price or known.sale_forms or price_on_request(capture.content)
        if not price or not any(which):
            raise CaptureError(_TOO_LITTLE)
        name = self._name(capture)
        fields = {fact.name: fact.value for fact in found.facts if fact.name not in READ_FACTS}
        if seller := self._seller(name.source):
            fields["seller"] = seller
        draft = ListingDraft(
            source=name.source,
            external_id=name.external_id,
            channel=capture.channel,
            title=found.title or capture.title,
            description=found.description or (capture.content if pasted else ""),
            photos=capture.photos,
            facts=facts(Origin.FIELD, **fields),
        )
        if there := self._read_on_its_site(name):  # meanwhile
            return self._again(capture, there, draft)
        in_text = tuple(fact for fact in found.facts if fact.name in READ_FACTS)
        return self._save(capture, draft, in_text)

    def _in_its_place(self, capture: Capture, draft: ListingDraft, known: Facts) -> ListingDraft:
        """Under the name of the listing that Scout has of this very home, else under its own.

        An address may be that of several homes: a list of results, whose texts are pasted one by
        one, or a site whose address never changes. Each would take the place of the one before,
        with all that the user thinks of it. Shown twice, a home loses nothing: in doubt, they are
        two. An address that its site gives to one listing alone leaves no doubt.
        """
        if capture.url is None:
            return draft
        if self._called_by_its_site(capture.url):
            return under_one_name(self._kit, draft, known)
        for there in self._store.listings.at(self._address(capture)):
            if self._is_the_same(there, capture.channel, draft, known):
                return replace(draft, source=there.source, external_id=there.external_id)
        name = _path(capture.url)
        if capture.channel is Channel.PASTE or self._store.listings.find(draft.source, name):
            name = _named_after(capture.content)
        return replace(draft, external_id=name)

    def _is_the_same(
        self, there: Listing, channel: Channel, draft: ListingDraft, known: Facts
    ) -> bool:
        """Whether this home, sent through this channel, is the one of a listing that has the same
        address. It may have a new price, or new words, not both and another size."""
        if there.channel is Channel.SITE:  # which gives each of them its own
            return True
        if _are_two_homes(self._kit, there.known, known):
            return False
        if says_the_same(there.description, draft.description):
            return True
        at_its_price = known.price is not None and known.price == there.known.price
        as_large = _are_as_large(there.known, known)
        rooms = {there.known.rooms, known.rooms} - {None}
        if channel is Channel.PASTE or len(rooms) > 1:
            return at_its_price and as_large
        return at_its_price or as_large

    def _save(
        self, capture: Capture, draft: ListingDraft, in_text: Sequence[Fact] | None = None
    ) -> Saved:
        """``in_text``: what Claude found in its words. It is not asked again."""
        kit, sent_at, now = self._kit, self._day_of(capture), self._kit.clock.now()
        known = merge((*draft.facts, *(in_text or ())))
        if says_sold(draft, draft.source):
            raise self._sold(capture, draft, known)
        draft = self._in_its_place(capture, draft, known)
        draft = replace(draft, channel=capture.channel, url=self._address(capture))
        draft = with_words(draft, draft.known.kind)
        there = self._store.listings.find(draft.source, draft.external_id)
        if there is not None and there.closed_at is not None and there.closed_at > sent_at:
            raise CaptureError(_SOLD)
        if there is not None and there.last_seen_at > sent_at:  # an alert has come since
            draft, sent_at = _at_this_price(draft, there.known.price), there.last_seen_at
        saved = self._store.listings.save(draft, sent_at, whole_page=True)
        listing, has_changed = saved.listing, saved.has_changed
        if in_text is not None and (read := self._store.listings.read(listing, in_text, now)):
            listing, has_changed = read, True
        if has_changed:  # maybe the home of another listing
            find_home(kit, listing)
        else:
            judge_property(kit, listing.property_id)
        return replace(saved, listing=listing)

    def _address(self, capture: Capture) -> str | None:
        portal = portal_of(host_of(capture.url)) if capture.url else None
        return portal.address(capture.url) if portal else capture.url

    def _day_of(self, capture: Capture) -> datetime:
        return min(capture.sent_at, self._kit.clock.now())

    def _again(self, capture: Capture, known: Listing, draft: ListingDraft | None) -> Saved:
        sent_at = self._day_of(capture)
        if draft is not None and sent_at >= known.last_seen_at:
            self._store.listings.for_sale_again(known.id, sent_at)
            known = keep_the_price(self._kit, known, draft.known.price, sent_at)
        return Saved(known, is_new=False)

    def _sold(
        self, capture: Capture, shown: ListingDraft | None, known: Facts | None = None
    ) -> CaptureError:
        """``shown``: what is left of the home. None: nothing but the news."""
        over = self._over(capture, shown, known or (shown and shown.known))
        sent_at = self._day_of(capture)
        if over is not None and sent_at >= _last_news(over):
            self._store.listings.close(over.id, sent_at)
        return CaptureError(_SOLD)

    def _over(
        self, capture: Capture, shown: ListingDraft | None, known: Facts | None
    ) -> Listing | None:
        """The listing that is no longer for sale. None: Scout has none, or can't tell which."""
        if capture.url is None or self._called_by_its_site(capture.url):
            name = self._name(capture)
            known_there = self._store.listings.find(name.source, name.external_id)
            if known_there is None and shown is not None:
                return its_double(self._kit, shown, known)
            return known_there
        there = self._store.listings.at(self._address(capture))
        if shown is not None:
            for one in there:
                if self._is_the_same(one, capture.channel, shown, known):
                    return one
            there = [one for one in there if not _are_two_homes(self._kit, one.known, known)]
        return there[0] if len(there) == 1 else None

    def _read_on_its_site(self, name: _Name) -> Listing | None:
        known = self._store.listings.find(name.source, name.external_id)
        by_scout = known is not None and known.channel is Channel.SITE and known.page_read
        return known if by_scout else None

    def _tells_all(self, draft: ListingDraft) -> bool:
        known = draft.known
        return bool(
            (known.price or known.sale_forms)
            and known.kind
            and (known.living_area or known.land_area)
            and self._kit.towns.of(known)
            and draft.description
        )

    def _name(self, capture: Capture) -> _Name:
        if capture.url is None:
            return _Name(PASTED, _named_after(capture.content))
        host = host_of(capture.url)
        if refusal := why_not(host, self._store.agencies.closed()):
            raise CaptureError(refusal)
        if there := self._store.listings.at(self._address(capture)):
            return _Name(there[0].source, there[0].external_id)
        by_its_path = _Name(self._site(host), _path(capture.url))
        return self._called_by_its_site(capture.url) or by_its_path

    def _site(self, host: str) -> str:
        """Its key, for a site that Scout knows: what it asks about its texts holds for its pages
        whose address says nothing too."""
        if portal := portal_of(host):
            return portal.key
        ours = (one.info for one in self._sources if is_under(host, host_of(one.info.home)))
        return next((info.key for info in ours), host)

    def _called_by_its_site(self, url: str) -> _Name | None:
        """The name that its site gives to the listing of this address. None: to no listing that
        Scout can tell."""
        host = host_of(url)
        if portal := portal_of(host):
            number = portal.number(url)
            return _Name(portal.key, number) if number else None
        for source in self._read_there(host):
            for address in (url, url.partition("?")[0]):
                if lead := source.read_address(secure(address)):
                    return _Name(lead.source, lead.external_id)
        return None

    def _seller(self, source: str) -> Seller | None:
        """Who sells on this site. None when it is not always the same, or when nobody knows."""
        if (portal := BY_KEY.get(source)) is not None:
            return portal.seller
        of_a_network = any(one.info.key == source for one in self._sources)
        known = of_a_network or self._store.agencies.get(source) is not None
        return Seller.PROFESSIONAL if known else None

    def _read_there(self, host: str) -> Iterator[Source | TownSource]:
        """The network or the agency that has this site, when Scout reads it."""
        for source in self._sources:
            if is_under(host, host_of(source.info.home)):
                yield source
        agency = self._store.agencies.get(host)
        if agency is not None and agency.look.standing is Standing.READ:
            for reader in self._readers:
                if reader.key == agency.look.reader:
                    yield reader.source(agency.state.info, agency.look.clues)


def under_one_name(kit: Kit, draft: ListingDraft, known: Facts) -> ListingDraft:
    """The draft, under the name that Scout already has for this home when it has one.

    The links of some alerts hide the number of their listings, and Scout names these after what
    they say. The page that the user then sends has a number, and would be another home. The name
    without a number stays: the page is found again by its address, the next alert is not.
    """
    if kit.store.listings.find(draft.source, draft.external_id) is not None:
        return draft
    double = its_double(kit, draft, known)
    if double is None:
        return draft
    if draft.external_id.startswith(NAMELESS):
        kit.store.listings.rename(double.id, draft.external_id)
        return draft
    return replace(draft, external_id=double.external_id)


def its_double(kit: Kit, draft: ListingDraft, known: Facts) -> Listing | None:
    """The only listing of this big site that is this very home, of those that an alert has named
    without a number, or that have one, whichever this one lacks.

    The same town, kind, price and areas: on one site, in one month, that is the same home. Not
    when two of them are so alike, nor when the page of the other was sent too: the flats of a
    new building all are.
    """
    if known.price is None:
        return None
    is_nameless = draft.external_id.startswith(NAMELESS)
    found = [
        one
        for one in kit.store.listings.at_the_price(draft.source, known.price)
        if one.external_id.startswith(NAMELESS) is not is_nameless
        and (is_nameless or one.opened_at is None)
        and set(kit.towns.of(one.known)) & set(kit.towns.of(known))
        and not _are_two_homes(kit, one.known, known)
        and _are_as_large(one.known, known)
        and len({one.known.rooms, known.rooms} - {None}) < 2
    ]
    return found[0] if len(found) == 1 else None


def keep_the_price(
    kit: Kit,
    known: Listing,
    price: int | None,
    moment: datetime,
    photos: tuple[str, ...] = (),
) -> Listing:
    """All that is taken of a page or of an alert when Scout has its listing already: it is still
    for sale, and at this price. None: the price is not said there. ``photos``: for a listing that
    has none."""
    seen = ListingDraft(
        source=known.source,
        external_id=known.external_id,
        channel=known.channel,
        photos=known.photos or photos,
        facts=facts(Origin.FIELD if known.page_read else Origin.ADDRESS, price=price),
    )
    saved = kit.store.listings.save(seen, moment)
    if saved.has_changed:  # at this price, maybe the home of another listing
        find_home(kit, saved.listing)
    else:
        judge_property(kit, saved.listing.property_id)
    return saved.listing


class CapturePass:
    """Reads by rules what the user has just sent. It asks Claude nothing: see ``ReadingPass``."""

    def __init__(self, kit: Kit, reception: Reception) -> None:
        self._captures = kit.store.captures
        self._reception = reception

    def wanted(self) -> bool:
        return bool(self._captures.waiting(1, for_claude=False))

    async def run(self) -> RunReport:
        """One at a time: a page may hold two million letters. Counts the listings that came of
        them, not what is refused, nor what is left to Claude."""
        came = []
        while waiting := await aside(self._captures.waiting, 1, for_claude=False):
            if saved := await aside(self._reception.read, waiting[0]):
                came.append(saved.is_new)
        return RunReport(found=len(came), new=sum(came))


def _shown_there(page: Page, name: _Name) -> ListingDraft | None:
    """The home of a page that says it sold. None: the page shows nothing more of it."""
    try:
        return read_any(page, source=name.source, external_id=name.external_id, sold_too=True)
    except (NoHomeError, SiteChangedError):
        return None


def _last_news(listing: Listing) -> datetime:
    """When Scout last had a proof that this home was for sale. The list of its site is none: many
    leave there what they have sold."""
    if listing.channel is Channel.SITE:
        return listing.opened_at or listing.first_seen_at
    return listing.last_seen_at


def _at_this_price(draft: ListingDraft, price: int | None) -> ListingDraft:
    """None: nobody has said another one."""
    if price is None:
        return draft
    others = (fact for fact in draft.facts if fact.name != "price")
    return replace(draft, facts=(*others, *facts(Origin.FIELD, price=price)))


def _are_two_homes(kit: Kit, one: Facts, other: Facts) -> bool:
    there, here = (set(kit.towns.of(facts)) for facts in (one, other))
    if there and here and not there & here:
        return True
    if one.kind and other.kind and one.kind is not other.kind:
        return True
    return any(abs(a - b) > _ALIKE * max(a, b) for a, b in _areas(one, other))


def _areas(one: Facts, other: Facts) -> list[tuple[float, float]]:
    """Those that both give."""
    pairs = ((getattr(one, name), getattr(other, name)) for name in _AREAS)
    return [(a, b) for a, b in pairs if a and b]


def _are_as_large(one: Facts, other: Facts) -> bool:
    areas = _areas(one, other)
    return bool(areas) and all(abs(a - b) <= _ROUNDED for a, b in areas)


def _path(url: str) -> str:
    """What follows the name of the site: that is what tells its pages apart."""
    _, _, path, query, place = urlsplit(url)
    ends = (f"{sign}{end}" for sign, end in (("?", query), ("#", place)) if end)
    whole = "".join((path.rstrip("/") or "/", *ends))
    return whole if len(whole) <= LONGEST else _hashed(whole)


def _named_after(words: str) -> str:
    """The same for the same words, however they are laid out."""
    return _hashed(" ".join(bare(words).split()))


def _hashed(words: str) -> str:
    return hashlib.sha256(words.encode(errors="replace")).hexdigest()[:24]
