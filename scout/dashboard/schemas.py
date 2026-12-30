"""What the pages and the API say to each other, in JSON.

Values are raw: euros, m², moments in ISO 8601 with their zone. The pages give them
their French form (``static/base.js``). What comes from a list of choices has its
French name beside it. ``null`` means that the listing does not say, never « no » nor
zero: the pages write « non précisé ».
"""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from scout.brain.understand_search import LONGEST
from scout.core.agency import Standing
from scout.core.capture import CaptureStatus
from scout.core.criteria import Level, TravelMode
from scout.core.decision import Choice, Refusal
from scout.core.errors import ToFix
from scout.core.listing import Channel, EnergyClass, Kind
from scout.core.mailbox import MailboxStatus
from scout.core.public import Service
from scout.core.settings import LEAST_PERCENT, MOST_PERCENT
from scout.core.state import LoopStatus, PauseReason, RequestPurpose, RunOutcome, SourceStatus
from scout.core.verdict import Finding, Outcome
from scout.store.board import Tab


class Sent(BaseModel):
    """What the API answers."""

    model_config = ConfigDict(frozen=True)


class Received(BaseModel):
    """What a page sends. A name that isn't expected is refused, not ignored."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)


class Problem(Sent):
    """The body of every answer that isn't a success. French, to be shown as it is."""

    message: str
    problems: list[ToFix] = []  # in the form of a search or a mailbox, ``message`` included


class Option(Sent):
    value: str
    label: str


# --- Properties -----------------------------------------------------------------


class Reason(Sent):
    """One criterion, or one free wish, held against the property."""

    key: str
    label: str  # « Prix », or the wish as the user wrote it
    level: Level
    finding: Finding
    strict: bool
    text: str  # « 372 000 €, au-dessus de 350 000 € »
    quote: str | None  # the words of the listing that prove it


class SearchVerdict(Sent):
    search_id: int
    search: str  # its name
    outcome: Outcome
    label: str  # « retenue », « à vérifier », « écartée »
    score: int | None  # 0 to 100. None when it is discarded, or known by its address only
    summary: str | None  # one sentence by Claude. None as long as it has not read the listing
    reasons: list[Reason]  # in the order of the criteria, then the wishes


class DecisionSent(Sent):
    choice: Choice
    label: str
    reason: Refusal | None
    reason_label: str | None
    note: str
    loved: bool
    decided_at: datetime


class DecisionSaved(DecisionSent):
    id: int  # of the property that holds it: maybe another one, if the page is old


class Link(Sent):
    """Where one of its listings is."""

    source: str  # « Safti »
    url: str | None
    online: bool


class Place(Sent):
    """A drawer of the inbox of one search."""

    search_id: int
    tab: Tab


class TripTime(Sent):
    """How long it takes to come from a home to a place that counts for the user."""

    name: str  # in their own words: « Travail »
    by: TravelMode
    time: str | None  # « 20 min », « plus de 3 h »
    rough: bool  # nobody says where the home is exactly: some minutes more or less
    missing: str | None  # French, why there is no time


class EstateCard(Sent):
    """A property in a list. Its figures are those of its first listing."""

    id: int
    title: str  # never empty: « Maison à Nantes » when the listing has none
    kind: Kind | None
    kind_label: str | None
    city: str | None
    postcode: str | None
    price: int | None
    price_per_m2: int | None
    previous_price: int | None  # the one before the last change
    price_changed_at: datetime | None
    living_area: float | None
    land_area: float | None
    rooms: int | None
    bedrooms: int | None
    energy_class: EnergyClass | None
    trips: list[TripTime]  # those of the search on the screen, in its order
    photos: list[str]  # those of one listing, to look at in a list. The first one is shown
    photo_count: int | None  # as the site says: there may be more there
    links: list[Link]  # one per listing, online first
    online: bool  # at least one of them
    lost: bool  # no longer online, but only because Scout has not seen it for a month
    channel: Channel  # « mail »: known by an alert only, for Scout never opens its page
    opened: bool  # False: known by its address or by an alert only, its page was not read
    unreadable: bool  # known by its address only too: Scout could not read its page
    first_seen_at: datetime
    published_at: datetime | None
    drawer: Place | None  # where it waits, or would without its decision. None: nowhere
    verdict: SearchVerdict | None  # for the search on the screen
    decision: DecisionSent | None


class LoweredHome(EstateCard):
    """A property that costs less than before."""

    says: str  # « Au lieu de 320 000 €, soit −6,6 % »
    clues: list[str]  # « 2ᵉ baisse », « En vente depuis 74 jours »
    dropped_at: datetime
    is_new: bool  # the user has not seen this price on the page of the drops


class MaybeSame(Sent):
    """Two homes that may be one, put back on sale for less. The user alone can tell."""

    now: EstateCard
    was: EstateCard  # no longer for sale
    listing_id: int  # of ``now``: the one to put with the other, when they are the same
    says: str  # « 21 000 € de moins, soit −6,6 % »
    reasons: list[str]  # what they have in common, in French


class Lowered(Sent):
    estates: list[LoweredHome]
    total: int
    maybe: list[MaybeSame]  # the last ones only: at the most ten


class SeenHome(Received):
    id: int
    dropped_at: datetime  # of the last drop that the page shows


class SeenReceived(Received):
    homes: list[SeenHome] = Field(max_length=500)


class Refused(Sent):
    """How many properties one criterion discarded alone: a hint that it is too strict."""

    key: str
    label: str
    estates: int


class Inbox(Sent):
    estates: list[EstateCard]
    total: int  # in this tab, the next pages included
    counts: dict[Tab, int]
    refusals: list[Refused]  # the most frequent first. Empty except for ``discarded``


class Tracked(Sent):
    estates: list[EstateCard]  # the last sorted first
    counts: dict[Choice, int]  # of every choice, those not asked for included
    loved: int  # how many have a heart, whatever their choice


class FactLine(Sent):
    """One thing that the listings say of the home, ready to be read."""

    name: str
    label: str  # « Surface habitable »
    text: str  # « 92 m² », « sud, ouest », « oui »
    origin: str  # « champ de l'annonce », « lu dans le texte », « annonce sur IAD »
    quote: str | None
    others: list[str]  # what other listings say instead: « IAD : 95 m² »


class Price(Sent):
    price: int
    seen_at: datetime


class ListingSent(Sent):
    """One listing of the property, on one site."""

    id: int
    source: str  # « IAD », or « IAD n° 2 » when two of its agents sell it
    url: str | None
    title: str
    description: str  # its first lines only, when the site asks for it
    reserve: str | None  # French: what the site asks about its texts. None: nothing
    online: bool
    lost: bool  # not seen for a month: its site can't be read any more, or is turned off
    channel: Channel
    opened: bool
    unreadable: bool
    published_at: datetime | None
    first_seen_at: datetime
    last_seen_at: datetime
    withdrawn_at: datetime | None
    photos: list[str]
    prices: list[Price]  # oldest first
    joined: str | None  # French: why Scout takes it for the same home as another one there


class Missing(Sent):
    """What a buyer expects of such a property, and that no field states."""

    label: str  # « Étage », « DPE »
    quote: str | None  # the sentence of a description that speaks of it. The user reads it
    further: bool  # or it does, but in the part that its site asks not to show


class Apart(Sent):
    """Another home, that the user has separated from this one. The page of each says it."""

    id: int  # of the property
    listing_id: int  # one of its listings: enough to put them all back
    sources: list[str]  # the site of each of those that were here: « Safti »


class Spot(Sent):
    """Where a home is, as far as anyone tells."""

    latitude: float
    longitude: float
    around: int  # it is within so many metres of there
    says: str  # « Position approximative, à un kilomètre près. »


class Pin(Sent):
    """A place that counts for the user, on the map of a home."""

    name: str
    latitude: float
    longitude: float
    time: str | None


class MarketSent(Sent):
    """The price of a home held against the past sales of its town, in euros per m²."""

    says: str  # « 8 % de plus que les ventes récentes »
    asked: int
    low: int  # a quarter of the sales are below
    usual: int
    high: int  # a quarter are above
    sales: str  # « 170 maisons de 108 à 180 m² vendues dans cette commune, … »
    source: str  # who publishes them, and until when


class DangerSent(Sent):
    finding: Finding  # ``met``: nothing is known there. ``not_met``: it is
    text: str


class Around(Sent):
    """What public data say around a home. What lacks says why: ``no_…`` is French."""

    spot: Spot | None
    pins: list[Pin]
    trips: list[TripTime]  # of every search that the user has going
    trips_source: str | None
    market: MarketSent | None
    no_market: str | None
    dangers: list[DangerSent]
    no_dangers: str | None
    dangers_source: str | None  # with the day it was asked
    dangers_page: str | None  # the report itself, for a person to read


class HomeOnMap(Sent):
    """A property to sort, or that the user follows."""

    id: int
    title: str
    price: int | None
    living_area: float | None
    spot: Spot
    tab: Tab | None  # the drawer where it waits. None: the user has already chosen
    outcome: Outcome | None  # for the search on the screen. None: of no concern to it
    choice: Choice | None
    online: bool


class Circle(Sent):
    latitude: float
    longitude: float
    meters: int


class Area(Sent):
    """Where a search looks: around a place, or within reach of an address. One of the two."""

    name: str  # « 15 km autour de Nantes », « Travail : 30 min en voiture au plus »
    circle: Circle | None = None
    outline: list[tuple[float, float]] | None = None  # latitude and longitude, in order


class MapSent(Sent):
    homes: list[HomeOnMap]
    nowhere: int  # more homes, of which nothing says for sure in what town they are
    hidden: int  # more homes, beyond what a map can show
    pins: list[Pin]  # the places that count for this search
    areas: list[Area]


class PriceStep(Sent):
    price: int
    since: datetime
    words: str  # « Remis en vente pour 21 000 € de moins (−6,6 %) »


class Bargain(Sent):
    """What helps to negotiate the price of a home. Clues, never advice."""

    says: str | None  # « 35 000 € de moins que son prix le plus haut, soit −10,9 % »
    steps: list[PriceStep]  # oldest first. Empty when the price never moved
    clues: list[str]


class EstatePage(Sent):
    card: EstateCard
    listings: list[ListingSent]  # in the order of ``card.links``
    facts: list[FactLine]  # all that they state
    missing: list[Missing]
    verdicts: list[SearchVerdict]  # one per search that it concerns
    outside: str | None  # why it concerns none of them, when it is for sale
    around: Around
    bargain: Bargain | None  # None: nothing pleads for a better price
    apart: list[Apart]


class HomeSent(Sent):
    """Where a listing is, once the user has separated it from others, or put it back."""

    id: int  # of the property


class DecisionReceived(Received):
    choice: Choice
    reason: Refusal | None = None  # only with ``discarded``
    note: str | None = Field(None, max_length=5000)  # None: the note stays as it is
    loved: bool | None = None  # a heart. None: as it is


# --- The search -----------------------------------------------------------------


class CriterionForm(Sent):
    """What the form shows for one criterion.

    ``setting`` says which fields, and the shape of ``CriterionReceived.setting``:

    ==================  ===============================================================
    between             ``{"minimum": 80, "maximum": null}``, only the ends of ``bounds``
    present             ``{"minimum": null}``, a value only when ``bounds`` says so
    one_of, none_of     ``{"values": ["house", "land"]}``, among ``options``
    worst_class         ``{"worst": "D"}``, among ``options``
    wanted_or_refused   ``{"wanted": true}``
    floor_range         ``{"minimum": 1, "maximum": null, "not_ground_floor": false,
                        "top_floor": false}``
    from_floor          ``{"floor": 2}``
    communes            ``{"communes": [{"insee": "44109", "name": "Nantes",
                        "postcode": "44000"}]}``
    within              ``{"center": PLACE, "kilometers": 15}``
    words               ``{"required": ["véranda"], "forbidden": []}``
    ==================  ===============================================================

    PLACE is ``{"label": "Nantes", "latitude": 47.23, "longitude": -1.54}``.
    """

    key: str
    label: str
    group: str  # title of its section. Sections and criteria are in the right order
    setting: Literal[
        "between",
        "present",
        "one_of",
        "none_of",
        "worst_class",
        "wanted_or_refused",
        "floor_range",
        "from_floor",
        "communes",
        "within",
        "words",
    ]
    options: list[Option]
    bounds: list[Literal["minimum", "maximum"]]
    unit: str  # « m² », « places », or empty
    ready: bool  # False: this version of Scout can't judge it yet, and the form says so


ShortText = Annotated[str, StringConstraints(min_length=1, max_length=300)]


class CriterionReceived(Received):
    key: str
    level: Level
    strict: bool = False
    setting: dict[str, Any]


class TripsForm(Sent):
    """What the form offers for the places that count."""

    most: int  # trips in one search
    minutes: list[Option]  # the longest times that one may ask for, « 1 h 15 » for 75
    by: list[Option]


class TripReceived(Received):
    """A place that counts for the user, and how long it may take to come to it."""

    name: str = Field(max_length=40)  # in their own words: « Travail »
    to: dict[str, Any]  # PLACE
    by: TravelMode = TravelMode.CAR
    minutes: int | None = None  # one of ``TripsForm.minutes``
    level: Level = Level.IGNORED  # which only shows the time
    strict: bool = False


class SearchReceived(Received):
    """What the form sends, and what an exported file holds."""

    name: str = Field(max_length=80)
    active: bool = True
    wishes: list[ShortText] = Field([], max_length=20)
    trips: list[TripReceived] = Field([], max_length=20)
    criteria: list[CriterionReceived] = Field(max_length=100)


class SearchSent(Sent):
    id: int
    name: str
    active: bool
    wishes: list[str]
    trips: list[dict[str, Any]]  # as in ``SearchReceived``, like the criteria
    criteria: list[dict[str, Any]]
    summary: str  # all that it requires: « Maison, Nantes, 350 000 € maximum · pièces : 3 … »


class SearchSaved(Sent):
    search: SearchSent
    control: int  # what was asked of the loop. ``GET /api/controls/{id}`` gives its answer


class SentenceReceived(Received):
    """What the user looks for, in their own words. Claude turns it into a search."""

    text: str = Field(min_length=1, max_length=LONGEST)


class UnderstoodSent(Sent):
    """A form to check, then to save: nothing is saved yet."""

    search: dict[str, Any]  # as ``SearchReceived``. It may lack what every search needs
    unclear: list[str]  # what was left aside or guessed: the words of the user, and why


class TownSent(Sent):
    insee: str
    name: str
    postcode: str  # the first of its postcodes, for ``{"communes": …}``
    label: str  # « Nantes (44000) »
    latitude: float
    longitude: float


class AddressSent(Sent):
    """A ``Place`` of a search, as it is."""

    label: str
    latitude: float
    longitude: float
    insee: str | None  # of its town


# --- Sources and state ----------------------------------------------------------


class SourceSent(Sent):
    key: str
    label: str
    home: str
    kinds: list[str]  # French names of what it publishes
    enabled: bool
    status: SourceStatus
    problem: str | None  # French. None when all is well
    reserve: str | None  # French: what it asks about its texts. None: nothing
    paused_until: datetime | None
    tried_at: datetime | None
    surveyed_at: datetime | None
    listed: int | None  # listings for sale on the whole site
    unplaced: int | None  # those whose town Scout did not recognise
    online: int  # listings in Scout, still online
    # How much of what the user looks for was read, in percent, on a site that is read one
    # town after the other. None when all of it was, and for the other sites.
    progress: int | None
    pages_today: int  # opened in the last 24 hours, those of results included
    pages_limit: int


class SourceReceived(Received):
    enabled: bool


class SwitchReceived(Received):
    enabled: bool


class SwitchSent(Sent):
    enabled: bool | None  # None: nothing to choose here


class LimitsReceived(Received):
    """Where Scout stops, in percent of a limit of the plan. Without a value: left as it is."""

    five_hour_max_percent: int | None = Field(None, ge=LEAST_PERCENT, le=MOST_PERCENT)
    weekly_max_percent: int | None = Field(None, ge=LEAST_PERCENT, le=MOST_PERCENT)


class LimitsSent(Sent):
    five_hour_max_percent: int
    weekly_max_percent: int
    told: str  # French: saved, and what Scout does about it


class NoticesSent(SwitchSent):
    told: str | None = None  # French: what has just happened, and what to do if nothing showed


class AgencySent(Sent):
    """A local agency near the searches, and whether its site can be read."""

    site: SourceSent
    town: str | None  # of its office nearest to the searches
    standing: Standing
    looked_at: datetime | None  # None: not yet
    notice: str | None  # the address of its legal notice
    clause: str | None  # the sentence that closes it. None with ``conditions``: no notice found


class AgenciesSent(Sent):
    enabled: bool  # the user's choice for all of them at once
    agencies: list[AgencySent]  # the nearest first


class ServiceSent(Sent):
    """A public service that Scout asks around the homes."""

    key: Service
    name: str  # « Trajets »
    use: str  # what it is for
    sees: str  # what it learns of the user and of the homes, in one sentence
    enabled: bool
    status: SourceStatus
    problem: str | None  # French. None when all is well
    paused_until: datetime | None
    tried_at: datetime | None


class RequestSent(Sent):
    """One line of the journal: what Scout asked a site, and when."""

    sent_at: datetime
    purpose: RequestPurpose
    purpose_label: str
    url: str
    status: int | None
    seconds: float | None


class WindowSent(Sent):
    percent: int
    resets_at: datetime | None


class GaugeSent(Sent):
    five_hour: WindowSent
    weekly: WindowSent
    read_at: datetime


class UsageSent(Sent):
    """What Claude did for Scout in the last seven days."""

    read: int  # listings
    questions: int
    tokens: int  # those of the questions and of the answers together


class RunSent(Sent):
    started_at: datetime
    finished_at: datetime | None
    outcome: RunOutcome | None  # None: going on
    label: str  # « terminé », « en cours », « interrompu »
    found: int
    new: int
    opened: int
    joined: int  # found to be about a home that Scout already had
    errors: list[str]


class StatusSent(Sent):
    version: str
    newer: str | None  # a version that was published since, and that is not installed
    demo: bool  # the listings are invented: ``scout demo``
    alive: bool  # the loop runs
    mute: bool  # although it runs, it gives no more news
    status: LoopStatus | None  # None: it never ran
    sentence: str  # « Scout est en marche. Il retournera voir les sites demain à 9 h 00. »
    pause_reason: PauseReason | None
    resume_at: datetime | None
    lacks: Literal["search", "site"] | None  # none is left, so it does nothing: see ``sentence``
    searching: bool  # a pass over the sites goes on
    reading: bool  # Claude reads what was found, or says what it thinks of it
    starting: bool  # a pass is about to begin: something was asked, or none was ever made
    looked: bool  # a pass went to its end since there is a search. Else a list is empty for now
    judged_at: datetime | None  # when Scout last judged again, for criteria had changed
    last_pass_at: datetime | None  # when one ended, of any task: a list may have changed
    next_pass_at: datetime | None
    next: str | None  # « Scout retournera voir les sites demain à 9 h 00. » None: not known
    seen_at: datetime | None  # last sign of life
    gauge: GaugeSent | None  # as the loop last read it
    usage: UsageSent
    five_hour_max_percent: int
    weekly_max_percent: int
    brain_problem: str | None  # French: why Claude is asked nothing for now. Among ``problems``
    problems: list[str]  # French: what goes wrong, sources in trouble included, not said above
    sites: list[str]  # the names of those that the user left on
    unread: list[str]  # the names of those that Scout could not read the last time
    resting: list[str]  # among them, those that refused: left alone, there is nothing to mend
    runs: list[RunSent]  # the last ten over the sites, most recent first
    new_drops: int  # homes that cost less than before, and that the user has not seen yet


# --- What the user sends, and the alerts ---------------------------------------


class TextReceived(Received):
    """A listing pasted by hand."""

    text: str
    url: Annotated[str, StringConstraints(max_length=4_000)] = ""  # "": not said


class PageReceived(Received):
    """The page that the user is looking at, from the extension."""

    url: str = Field(max_length=4_000)
    title: str = Field("", max_length=300)
    html: str = Field(min_length=1, max_length=2_000_000)


class Accepted(Sent):
    """It waits to be read. ``message`` says when it will be, in French."""

    id: int
    message: str


class CaptureSent(Sent):
    """One thing that the user sent, and what came of it."""

    id: int
    channel: Channel  # « extension » or « paste »
    site: str | None  # « Leboncoin », « agence.example ». None: a text without an address
    url: str | None
    title: str  # of the listing once it is read, else of the page. "" when nobody knows
    sent_at: datetime
    status: CaptureStatus
    for_claude: bool  # it waits for Claude, who may be on a pause
    estate_id: int | None  # the property that came of it
    problem: str | None  # French: why none did


class BrowserReceived(Received):
    name: str = Field(min_length=1, max_length=60)  # « Chrome sur Mac »
    extension: str = Field(min_length=16, max_length=100)  # what it calls itself, always the same


class BrowserSent(Sent):
    id: int
    name: str
    paired_at: datetime
    last_sent_at: datetime | None


class BrowserPaired(BrowserSent):
    token: str  # said once, to the extension. It lets it send pages, and nothing else


class ProofReceived(Received):
    """Before it sends anything, an extension makes sure that Scout is the one who listens: when
    it has stopped, any program of this computer may take its place."""

    asked: str = Field(min_length=16, max_length=100)  # drawn at random, for this time alone


class ProofSent(Sent):
    """``scout.store.captures.Browsers.proofs``, of the address where Scout is, a space, and what
    was asked: another program can't have Scout answer in its place, from another address."""

    proofs: list[str]


class AlertsSent(Sent):
    """What one of the big sites wrote to the mailbox in the last thirty days."""

    key: str
    label: str
    home: str  # where the user goes to ask for its alerts
    received: int  # messages
    last_at: datetime | None
    found: int  # listings that they gave
    unread: int  # listings, or whole messages, that Scout can't read
    waiting: int  # listings that Claude has yet to read
    # Messages with no listing at all. When none has any, the site may be asking the user to
    # confirm the alert.
    empty: int


class MailboxSent(Sent):
    """Never its password: nobody can read it back."""

    address: str
    server: str
    status: MailboxStatus
    problem: str | None  # French, shown as it is
    connected_at: datetime
    read_at: datetime | None  # the last time that all of it was read
    reading: bool  # the loop is at it now
    alerts: list[AlertsSent]  # the four sites that Scout knows best, then those that wrote
    lost: int  # messages of these thirty days that its server never managed to hand over


class MailboxReceived(Received):
    address: str = Field(max_length=254)
    # Asked for again with each change: whoever may only change the server would else be sent it.
    password: SecretStr = Field(min_length=1, max_length=200)
    server: str = Field("", max_length=253)  # "": the one that Scout knows for this address


class MailboxSaved(Sent):
    mailbox: MailboxSent
    control_id: int | None  # the loop tries it at once: see ``ControlSent``. None: it is stopped
    warning: str | None  # French: the keychain still holds the password of the one before


class ControlReceived(Received):
    kind: Literal["pause", "resume", "run_now"]


class ControlSent(Sent):
    id: int
    answer: str | None  # French, None while the loop has not answered
