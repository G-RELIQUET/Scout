"""Steps 5, 6 and 8: descriptions read by Claude, listings that only their texts can tell
apart, then homes held against the free wishes. And what no rule could read: a page that the
user has sent, a listing of an alert.

One question at a time, each about several listings. What Claude answers is saved and judged
at once, so that a pass may end after any of them: the next one starts again from the database.
"""

import logging
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from typing import Generic, TypeVar

from scout.brain.compare_listings import Pair, how_many_pairs, worth_asking
from scout.brain.prompts import AT_ONCE, how_many
from scout.brain.proofs import quoted
from scout.brain.schemas import UNUSABLE, PageRead, Reading, Sheet, Weighing
from scout.brain.score_listing import Home
from scout.core.capture import Capture
from scout.core.criteria import Search
from scout.core.errors import BrainReplyError, ScoutError
from scout.core.home import as_one
from scout.core.listing import Listing, Origin, strongest
from scout.core.mailbox import CardToRead
from scout.core.pairs import Comparison, Likeness
from scout.core.state import RunReport
from scout.core.verdict import Finding, Opinion
from scout.search.reasons import in_a_line
from scout.search.steps.captures import Reception
from scout.search.steps.grouping import find_home, settle
from scout.search.steps.judging import for_sale, judge_property
from scout.search.steps.kit import Kit, aside
from scout.search.steps.mailbox import keep_answer

log = logging.getLogger(__name__)

AT_A_STRETCH = timedelta(minutes=30)
"""A pass then ends by itself, and another one begins: the journal shows how far it goes."""

CONTROL = Sheet("Maison", "Maison de 5 pièces avec jardin.")
"""An invented listing, that Claude can always read when it is at work."""
CONTROL_PAIR = Pair(CONTROL, CONTROL, ("Maison, 5 pièces", "Maison, 5 pièces"))
CONTROL_CARD = "Maison 5 pièces 112 m²\nNantes (44000)\n300 000 €"
CONTROL_PAGE = f"{CONTROL_CARD}\n\nMaison de 5 pièces avec jardin, au calme."

T = TypeVar("T")  # something that waits for Claude
S = TypeVar("S")  # how it is shown
A = TypeVar("A")  # what is said of it


@dataclass(frozen=True, slots=True)
class Reader:
    """The questions of a pass. ``scout demo`` answers them without Claude."""

    read: Callable[[Sequence[Sheet]], Awaitable[Mapping[int, Reading]]]
    compare: Callable[[Sequence[Pair]], Awaitable[Mapping[int, Comparison]]]
    weigh: Callable[[Sequence[Home], Sequence[str]], Awaitable[Mapping[int, Weighing]]]
    page: Callable[[str], Awaitable[PageRead | None]]
    cards: Callable[[Sequence[str]], Awaitable[Mapping[int, PageRead | None]]]


@dataclass(frozen=True, slots=True, kw_only=True)
class _Question(Generic[T, S, A]):
    """A kind of question, and what to do with its answers."""

    show: Callable[[T], S]
    ask: Callable[[Sequence[S]], Awaitable[Mapping[int, A]]]  # answers by place
    control: S
    keep: Callable[[T, A], None]
    give_up: Callable[[T], None]  # Claude was asked about this one in vain
    whole: Callable[[A], bool] = lambda answer: True  # else, worth asking about this one alone


@dataclass(frozen=True, slots=True)
class _Candidate:
    listings: tuple[Listing, ...]  # all those of the home
    shown: tuple[Listing, ...]  # to Claude, as one
    home: Home
    wishes: tuple[str, ...]  # those of the search on which Claude has yet to give an opinion


class ReadingPass:
    """A task of the loop, which never runs twice at once."""

    def __init__(self, kit: Kit, reader: Reader, reception: Reception) -> None:
        self._kit = kit
        self._store = kit.store
        self._reader = reader
        self._reception = reception
        self._ending = False
        self._read = self._joined = self._weighed = 0  # by the pass in progress

    def wanted(self) -> bool:
        return self._store.waits_for_claude()

    def wind_down(self) -> None:
        """End as soon as the answer that Claude is giving is saved."""
        self._ending = True

    async def run(self) -> RunReport:
        """Read, compare and weigh in turn, the news first, until nothing waits any more.

        - A page that the user has just sent goes ahead of any other question: they are waiting
          for it in front of their screen.
        - A listing that was read is judged at once, with what its text says. Its home is then
          weighed for each search that still wants it: one that is discarded costs nothing.
        - Two listings that rules can't tell apart are compared, when somebody may look at them
          and when their texts share something that could tell.
        - A listing without a usable answer is asked about alone: another one may be the cause.
          Without one again, it counts a try, provided that Claude answers the same question
          about an invented listing. When it doesn't, no listing is to blame, and the pass
          fails. After ``TRIES`` in a row, a listing is left alone.
        - A home whose sentence was refused is asked about alone as well, once: Claude lends it
          at times what the others have.
        - A search that Claude can't answer about, for one of its wishes, doesn't keep the
          others waiting, nor does a page, an alert or a pair of listings: the pass fails once it
          has done all the rest.
        - Raises what ``Brain.ask`` raises when nothing can be asked: the limit is reached,
          nobody is signed in. What was answered before is already saved.
        """
        self._ending, self._read, self._joined, self._weighed = False, 0, 0, 0
        until, busy = self._kit.clock.now() + AT_A_STRETCH, True
        failures: dict[str, Exception] = {}  # by what was asked about
        while busy and self._kit.clock.now() < until:
            busy = await self._read_the_sent(failures)
            busy = await self._read_some() or busy
            searches = await aside(self._store.searches.all, active_only=True)
            rest = {"alerts": self._read_cards, "pairs": self._compare_some}
            rest |= {f"search {one.id}": partial(self._weigh_some, one) for one in searches}
            for name, ask in rest.items():
                busy = await self._read_the_sent(failures) or busy
                busy = await _tried(name, ask, failures) or busy
        if failures:
            raise next(iter(failures.values()))
        return RunReport(read=self._read, joined=self._joined, weighed=self._weighed)

    async def _read_the_sent(self, failures: dict[str, Exception]) -> bool:
        """All those that wait, one after the other."""
        busy = False
        while await _tried("sent pages", self._read_page, failures):
            busy = True
        return busy

    # Each of these asks one question, at most. False: nothing waited, or the pass is ending.

    async def _read_page(self) -> bool:
        question = _Question(
            show=lambda sent: sent.content,
            ask=self._ask_page,
            control=CONTROL_PAGE,
            keep=self._keep_page,
            give_up=self._reception.give_up,
        )
        return await self._about(
            await aside(self._store.captures.waiting, 1, for_claude=True), question
        )

    async def _ask_page(self, texts: Sequence[str]) -> Mapping[int, PageRead | None]:
        """One text for each question: a whole page says a lot."""
        return {0: await self._reader.page(texts[0])}

    async def _read_cards(self) -> bool:
        question = _Question(
            show=lambda waiting: waiting.card.text,
            ask=self._reader.cards,
            control=CONTROL_CARD,
            keep=self._keep_card,
            give_up=lambda waiting: self._store.mailbox.in_vain(waiting.id),
        )
        waiting = await aside(self._store.mailbox.waiting, AT_ONCE)
        size = how_many(Sheet("", one.card.text) for one in waiting)
        return await self._about(waiting[:size], question)

    async def _read_some(self) -> bool:
        question = _Question(
            show=_sheet,
            ask=self._reader.read,
            control=CONTROL,
            keep=self._keep_reading,
            give_up=self._not_read,
        )
        waiting = await aside(self._store.listings.unread, AT_ONCE)
        return await self._about(waiting[: how_many(map(_sheet, waiting))], question)

    async def _compare_some(self) -> bool:
        question = _Question(
            show=self._pair,
            ask=self._reader.compare,
            control=CONTROL_PAIR,
            keep=self._keep_comparison,
            give_up=self._not_compared,
        )
        waiting = await aside(self._doubts)
        return await self._about(
            waiting[: how_many_pairs(list(map(self._pair, waiting)))], question
        )

    async def _weigh_some(self, search: Search) -> bool:
        waiting = await aside(self._candidates, search)
        wishes = waiting[0].wishes if waiting else ()  # one question, so the same for all
        together = [one for one in waiting if one.wishes == wishes]
        question = _Question(
            show=lambda one: one.home,
            ask=lambda homes: self._reader.weigh(homes, wishes),
            control=Home(CONTROL, ()),
            keep=partial(self._keep_weighing, search),
            give_up=partial(self._not_weighed, search),
            whole=lambda weighing: weighing.summary is not None,
        )
        size = how_many(one.home.sheet for one in together)
        return await self._about(together[:size], question)

    async def _about(self, batch: Sequence[T], question: _Question[T, S, A]) -> bool:
        if self._ending or not batch:
            return False
        answers: Mapping[int, A] = {}
        try:
            answers = await question.ask([question.show(one) for one in batch])
        except Exception as error:
            if _claude_is_out(error):
                raise
            log.warning(
                "no usable answer about %d listings: %r",
                len(batch),
                error,
                exc_info=not isinstance(error, ScoutError),
            )
        for one in await aside(_save, batch, answers, question):
            if len(batch) > 1:  # maybe because of another one
                await self._about([one], question)
            elif not self._ending:
                await self._make_sure_of_claude(question)
                await aside(question.give_up, one)
        return True

    async def _make_sure_of_claude(self, question: _Question[T, S, A]) -> None:
        """Raise when it has nothing to say of an ordinary listing either."""
        if (await question.ask([question.control])).get(0) is None:
            raise BrainReplyError(UNUSABLE)

    # Blocking work, for ``aside``.

    def _doubts(self) -> list[tuple[Listing, Listing]]:
        """Those that Claude could settle. The others stay two homes, without a question."""
        while waiting := self._store.homes.doubts(AT_ONCE):
            useful = []
            for both in waiting:
                if worth_asking(self._pair(both)):
                    useful.append(both)
                else:
                    self._keep_comparison(both, Comparison(Likeness.UNSURE))
            if useful:
                return useful
        return []

    def _candidates(self, search: Search) -> list[_Candidate]:
        """The homes to weigh for this search, as Claude is shown them: with all the texts that
        it was given to read, one after the other."""
        found, reserved = [], self._store.sources.reserved()
        for home in self._store.matches.unweighed(search.id, AT_ONCE):
            estate = self._store.board.estate(home)
            shown = tuple(
                one
                for one in for_sale(estate.listings)
                if one.read_at is not None and one.source not in reserved
            )
            verdict = estate.verdicts.get(search.id)
            if shown and verdict is not None:
                said = self._store.opinions.of([one.id for one in shown]).values()
                # One that a text doesn't settle may be settled by a text that came since.
                wishes = tuple(
                    wish
                    for wish in search.wishes
                    if sum(wish in known for known in said) < len(shown)
                    and all(_is_open(known.get(wish)) for known in said)
                )
                sheet = Home(_sheet(as_one(shown)), verdict.judgments)
                found.append(_Candidate(estate.listings, shown, sheet, wishes))
        return found

    def _pair(self, both: tuple[Listing, Listing]) -> Pair:
        one, other = both
        fields = tuple(in_a_line(listing.known, self._kit.towns) for listing in both)
        return Pair(_sheet(one), _sheet(other), fields)

    def _keep_page(self, sent: Capture, found: PageRead | None) -> None:
        self._read += self._reception.keep(sent, found) is not None

    def _keep_card(self, waiting: CardToRead, found: PageRead | None) -> None:
        if (kept := keep_answer(self._kit, waiting, found)) is not None:
            self._read += 1
            self._joined += kept.joined

    def _keep_reading(self, listing: Listing, reading: Reading) -> None:
        if reading.dropped:
            log.info("listing %s: %d facts without a proof", listing.id, reading.dropped)
        kept = self._store.listings.read(listing, reading.facts, self._kit.clock.now())
        if kept is not None:  # else its text has changed meanwhile: it is still to be read
            self._read += 1
            self._joined += find_home(self._kit, kept)

    def _keep_comparison(self, both: tuple[Listing, Listing], found: Comparison) -> None:
        self._joined += settle(self._kit, *both, found)

    def _keep_weighing(self, search: Search, one: _Candidate, weighing: Weighing) -> None:
        now = self._kit.clock.now()
        for listing, opinions in _by_listing(one.shown, weighing.opinions):
            if not self._store.opinions.save(listing, opinions, now):
                return  # its text has changed meanwhile: it is to be read first
        judge_property(self._kit, one.listings[0].property_id)
        told, sentence = one.home.judgments, weighing.summary
        if self._store.matches.weighed(search.id, one.listings, told, sentence, now):
            self._weighed += 1
        else:  # what it was judged on has changed meanwhile. A try, for this never to last
            self._not_weighed(search, one)

    # A try in vain. The last one changes what the page says of the wishes.

    def _not_read(self, listing: Listing) -> None:
        self._store.listings.not_read([listing.id])
        judge_property(self._kit, listing.property_id)

    def _not_compared(self, both: tuple[Listing, Listing]) -> None:
        self._store.homes.not_compared(*(listing.id for listing in both))

    def _not_weighed(self, search: Search, one: _Candidate) -> None:
        home = one.listings[0].property_id
        self._store.matches.not_weighed(search.id, [home])
        judge_property(self._kit, home)


async def _tried(
    name: str, ask: Callable[[], Awaitable[bool]], failures: dict[str, Exception]
) -> bool:
    """Ask, unless this has already failed in this pass. A failure is kept for the end."""
    if name in failures:
        return False
    try:
        return await ask()
    except Exception as error:
        if _claude_is_out(error):
            raise
        log.warning("%s: %s", name, error)
        failures[name] = error
        return False


def _sheet(listing: Listing) -> Sheet:
    """The kind of sale is never said to be known: a field that says « loué » leaves the others
    out, and they add up."""
    known = strongest(listing.facts).values()
    fields = {fact.name for fact in known if fact.origin is Origin.FIELD} - {"sale_forms"}
    return Sheet(listing.title, listing.description, frozenset(fields))


def _is_open(opinion: Opinion | None) -> bool:
    return opinion is None or opinion.finding is Finding.UNKNOWN


def _by_listing(
    listings: Sequence[Listing], opinions: Iterable[Opinion]
) -> Iterator[tuple[Listing, list[Opinion]]]:
    """Each opinion goes with the listing whose words prove it, since it leaves with it. One
    that no text proves alone is about all of them."""
    of: dict[int, list[Opinion]] = {listing.id: [] for listing in listings}
    for opinion in opinions:
        said_by = [one for one in listings if opinion.quote and _says(one, opinion.quote)]
        for one in said_by[:1] or listings:
            of[one.id].append(opinion)
    return ((listing, of[listing.id]) for listing in listings)


def _says(listing: Listing, quote: str) -> bool:
    return quoted(quote, _sheet(listing).text) is not None


def _save(batch: Sequence[T], answers: Mapping[int, A], question: _Question[T, S, A]) -> list[T]:
    """Returns those without a whole answer, or with one that Scout fails to keep."""
    without = []
    for place, one in enumerate(batch):
        if place not in answers or (len(batch) > 1 and not question.whole(answers[place])):
            without.append(one)
            continue
        try:
            question.keep(one, answers[place])
        except ScoutError:  # the disk is full: no listing is to blame
            raise
        except Exception:  # an odd listing must not keep the others waiting
            log.exception("an answer can't be kept")
            without.append(one)
    return without


def _claude_is_out(error: Exception) -> bool:
    """Whether nothing can be asked for now: signed out, limit reached.

    Otherwise, it is about what the question holds: an answer that can't be used, or a defect of
    Scout that a single listing brings out. The others must not wait because of it.
    """
    return isinstance(error, ScoutError) and not isinstance(error, BrainReplyError)
