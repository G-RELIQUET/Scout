"""Steps 5 and 8: descriptions read by Claude, then homes held against the free wishes.

One question at a time, each about several listings. What Claude answers is saved and judged
at once, so that a pass may end after any of them: the next one starts again from the database.
"""

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from typing import Generic, TypeVar

from scout.brain.prompts import AT_ONCE, how_many
from scout.brain.schemas import UNUSABLE, Reading, Sheet, Weighing
from scout.brain.score_listing import Home
from scout.core.criteria import Search
from scout.core.errors import BrainReplyError, ScoutError
from scout.core.listing import Listing, Origin
from scout.core.state import RunReport
from scout.search.steps.judging import judge_property, speaks_for
from scout.search.steps.kit import Kit, aside

log = logging.getLogger(__name__)

AT_A_STRETCH = timedelta(minutes=30)
"""A pass then ends by itself, and another one begins: the journal shows how far it goes."""

CONTROL = Sheet("Maison", "Maison de 5 pièces avec jardin.")
"""An invented listing, that Claude can always read when it is at work."""

T = TypeVar("T")  # something that waits for Claude
S = TypeVar("S")  # how it is shown
A = TypeVar("A")  # what is said of it


@dataclass(frozen=True, slots=True)
class Reader:
    """The two questions of a pass. ``scout demo`` answers them without Claude."""

    read: Callable[[Sequence[Sheet]], Awaitable[Mapping[int, Reading]]]
    weigh: Callable[[Sequence[Home], Sequence[str]], Awaitable[Mapping[int, Weighing]]]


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
    listing: Listing
    home: Home
    wishes: tuple[str, ...]  # those of the search on which Claude has yet to give an opinion


class ReadingPass:
    """A task of the loop, which never runs twice at once."""

    def __init__(self, kit: Kit, reader: Reader) -> None:
        self._kit = kit
        self._store = kit.store
        self._reader = reader
        self._ending = False
        self._read = self._weighed = 0  # by the pass in progress

    def wanted(self) -> bool:
        return self._store.waits_for_claude()

    def wind_down(self) -> None:
        """End as soon as the answer that Claude is giving is saved."""
        self._ending = True

    async def run(self) -> RunReport:
        """Read and weigh in turn, the news first, until nothing waits any more.

        - A listing that was read is judged at once, with what its text says. It is then
          weighed for each search that still wants it: one that is discarded costs nothing.
        - A listing without a usable answer is asked about alone: another one may be the cause.
          Without one again, it counts a try, provided that Claude answers the same question
          about an invented listing. When it doesn't, no listing is to blame, and the pass
          fails. After ``TRIES`` in a row, a listing is left alone.
        - A home whose sentence was refused is asked about alone as well, once: Claude lends it
          at times what the others have.
        - A search that Claude can't answer about, for one of its wishes, doesn't keep the
          others waiting: the pass fails once it has done all the rest.
        - Raises what ``Brain.ask`` raises when nothing can be asked: the limit is reached,
          nobody is signed in. What was answered before is already saved.
        """
        self._ending, self._read, self._weighed = False, 0, 0
        until, busy = self._kit.clock.now() + AT_A_STRETCH, True
        failures: dict[int, Exception] = {}  # by search
        while busy and self._kit.clock.now() < until:
            busy = await self._read_some()
            for search in await aside(self._store.searches.all, active_only=True):
                if search.id in failures:
                    continue
                try:
                    busy = await self._weigh_some(search) or busy
                except Exception as error:
                    if _claude_is_out(error):
                        raise
                    log.warning("search %s can't be weighed: %s", search.id, error)
                    failures[search.id] = error
        if failures:
            raise next(iter(failures.values()))
        return RunReport(read=self._read, weighed=self._weighed)

    # Each of these asks one question, at most. False: nothing waited, or the pass is ending.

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
        if 0 not in await question.ask([question.control]):
            raise BrainReplyError(UNUSABLE)

    # Blocking work, for ``aside``.

    def _candidates(self, search: Search) -> list[_Candidate]:
        """The homes to weigh for this search, as Claude is shown them."""
        found = []
        for home in self._store.matches.unweighed(search.id, AT_ONCE):
            listing = speaks_for(self._kit, home)
            verdict = self._store.matches.of(home).get(search.id)
            if listing is not None and verdict is not None:
                known = self._store.opinions.of([listing.id]).get(listing.id, {})
                wishes = tuple(wish for wish in search.wishes if wish not in known)
                shown = Home(_sheet(listing), verdict.judgments)
                found.append(_Candidate(listing, shown, wishes))
        return found

    def _keep_reading(self, listing: Listing, reading: Reading) -> None:
        if reading.dropped:
            log.info("listing %s: %d facts without a proof", listing.id, reading.dropped)
        kept = self._store.listings.read(listing, reading.facts, self._kit.clock.now())
        if kept is not None:  # else its text has changed meanwhile: it is still to be read
            self._read += 1
            judge_property(self._kit, listing.property_id)

    def _keep_weighing(self, search: Search, one: _Candidate, weighing: Weighing) -> None:
        listing, now = one.listing, self._kit.clock.now()
        if not self._store.opinions.save(listing, weighing.opinions, now):
            return  # its text has changed meanwhile: it is to be read first
        judge_property(self._kit, listing.property_id)
        told, sentence = one.home.judgments, weighing.summary
        if self._store.matches.weighed(search.id, listing, told, sentence, now):
            self._weighed += 1
        else:  # what it was judged on has changed meanwhile. A try, for this never to last
            self._not_weighed(search, one)

    # A try in vain. The last one changes what the page says of the wishes.

    def _not_read(self, listing: Listing) -> None:
        self._store.listings.not_read([listing.id])
        judge_property(self._kit, listing.property_id)

    def _not_weighed(self, search: Search, one: _Candidate) -> None:
        self._store.matches.not_weighed(search.id, [one.listing.property_id])
        judge_property(self._kit, one.listing.property_id)


def _sheet(listing: Listing) -> Sheet:
    fields = frozenset(fact.name for fact in listing.facts if fact.origin is Origin.FIELD)
    return Sheet(listing.title, listing.description, fields)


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
