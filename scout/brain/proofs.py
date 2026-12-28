"""What the words that Claude quotes really prove.

A listing is written by anyone, maybe for Claude's eyes, and Claude makes mistakes. A fact is
kept only when the listing holds the words quoted, and when they say this very thing: its
figure, its letter, its kind of sale. « Pas de jardin » proves no garden, « jardin » doesn't
prove that there is none, and « local professionnel » names no tenant. A « no » needs its
proof as much as a « yes »: it can discard a home for good.

The words looked for are in ``vocabulary``, and what is made of a figure in ``figures``.
"""

import re
from bisect import bisect_left
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import islice
from typing import Any
from unicodedata import combining, normalize

from scout.brain.figures import (
    LIMITS,
    Span,
    below_the_top,
    by_the_year,
    figures_of,
    floors,
    is_area,
    is_letter,
    is_price,
    is_year,
    so_many,
)
from scout.brain.vocabulary import (
    A_BEDROOM,
    ABOUT_SALES,
    BELIEVED,
    CHOICES,
    COUNTED,
    DONE,
    LISTS,
    NONE_AFTER,
    NOT_YET,
    REFUSED,
    SALES,
    STILL_TO_COME,
    STUDIO,
    THINGS,
    TO_DO,
    WORKS,
    YES_AFTER,
)
from scout.core.listing import Condition, Fact, Origin
from scout.core.privacy import UNSEEN

_SAME = str.maketrans(
    {
        **dict.fromkeys("’‘ʼ´`", "'"),
        **dict.fromkeys("–—‐‑−", "-"),
        **dict.fromkeys('«»“”„"*_', ""),  # Claude leaves them out, or adds its own
        **dict.fromkeys("@\ufe6b\uff20", "(at)"),  # what ``Claude.ask`` shows in their place
        **dict.fromkeys("œŒ", "oe"),  # « coeur » and « cœur »
        **dict.fromkeys("æÆ", "ae"),
    }
)
_APART = re.compile(r"\[?(?:…|\.{3,})\]?")
_LONGEST_QUOTE = 300
_LONGEST_SIGN = 4
"""Characters in the place of a single one: « ½ » is « 1/2 »."""
_CLOSE = 60
"""Characters between a lone figure or letter and the words it goes with: « DPE … D ». And
around a word, those that may change what it says."""


@dataclass(frozen=True, slots=True)
class Written:
    """A text, in which the words that Claude quotes are looked for.

    ``plain`` is the same one without what Claude may write its own way: capitals, accents,
    line breaks, apostrophes. ``glued`` has no space either.
    """

    text: str
    plain: str
    places: tuple[int, ...]  # of each character of ``plain``, in ``text``
    glued: str
    spots: tuple[int, ...]  # of each character of ``glued``, in ``plain``

    @classmethod
    def of(cls, text: str) -> "Written":
        characters: list[str] = []
        places: list[int] = []
        for place, written in enumerate(text):
            if UNSEEN.match(written):
                continue
            # Taken apart, « é » is an e and its accent, and « ² » a 2. One sign makes 18 letters.
            simple = " " if written.isspace() else normalize("NFKD", written.translate(_SAME))
            for character in simple[:_LONGEST_SIGN].casefold():
                if combining(character):
                    continue
                if character != " " or (characters and characters[-1] != " "):
                    characters.append(character)
                    places.append(place)
        spots = tuple(spot for spot, character in enumerate(characters) if character != " ")
        glued = "".join(characters[spot] for spot in spots)
        return cls(text, "".join(characters), tuple(places), glued, spots)

    # --- Quotes ---

    def quoted(self, quote: str) -> str | None:
        """The words of this text that ``quote`` repeats, as they are written there. None when
        it holds no such words.

        Capitals, accents, spaces and the typography of apostrophes, dashes and quotation marks
        don't count: Claude corrects « voutée » and « 95m² ». A proof in several places is given
        with « … » in between: each has to be there.
        """
        return self._shown(quote)[1] or None

    def between(self, first: str, last: str) -> str:
        """From the first words to the last ones. The whole text when they aren't both there."""
        start, end = (next(self._spans(_bare(words)), None) for words in (first, last))
        if start is None or end is None or start[0] >= end[1]:
            return self.text.strip()
        return self._slice(start[0], end[1]).strip()

    def facts(self, name: str, value: Any, quote: str) -> tuple[Fact, ...]:
        """What these words prove of what Claude read there. Nothing when they prove nothing.

        A kind of sale that they don't settle is not dropped without a word: it becomes a doubt,
        ``sale_unsure``.
        """
        found, words = self._shown(quote)
        if not words:
            return ()
        try:
            fact = Fact(name, value, Origin.TEXT, words)
        except ValueError:
            return ()
        if name == "city":  # as the text writes it, not as Claude does
            town = next(self._spans(_bare(fact.value)), None)
            return (replace(fact, value=self._written_there([town])),) if town else ()
        if name == "single_level":
            return self._on_a_level(fact, found)
        if name == "sale_forms":
            return self._sales(fact, found)
        if fact.value and name in LISTS:
            return self._listed(fact, found)
        return (fact,) if self._proven(fact, found) else ()

    # --- Where the words are ---

    def _spans(self, words: str) -> Iterator[Span]:
        """Each place that holds these plain words. Never inside a longer word."""
        glued = words.replace(" ", "")
        start = self.glued.find(glued) if glued else -1
        while start >= 0:
            first, last = self.spots[start], self.spots[start + len(glued) - 1]
            cut_before = glued[0].isalnum() and self.plain[max(first - 1, 0) : first].isalnum()
            cut_after = glued[-1].isalnum() and self.plain[last + 1 : last + 2].isalnum()
            if not cut_before and not cut_after:
                yield first, last + 1
            start = self.glued.find(glued, start + 1)

    def _found(self, quote: str) -> list[Span]:
        """Where each piece of a quote is. Nothing when one of them is missing."""
        pieces = [words for words in map(_bare, _APART.split(quote)) if words]
        found = []
        for place, words in enumerate(pieces):
            if _says_little(words):
                span = self._close_to(words, pieces[:place], pieces[place + 1 :])
            else:
                span = next(self._spans(words), None)
            if span is None:
                return []
            found.append(span)
        return found

    def _close_to(self, lone: str, before: Sequence[str], after: Sequence[str]) -> Span | None:
        """A lone figure or letter is everywhere: it only counts beside the words it goes with."""
        alone = re.compile(rf"(?<!\w){re.escape(lone)}(?![\w'])")
        last = next((words for words in reversed(before) if not _says_little(words)), "")
        for _, end in islice(self._spans(last), 50):
            if found := alone.search(self.plain, end, end + _CLOSE):
                return found.span()
        following = next((words for words in after if not _says_little(words)), "")
        for start, _ in islice(self._spans(following), 50):
            if around := [*alone.finditer(self.plain, max(start - _CLOSE, 0), start)]:
                return around[-1].span()
        return None

    def _shown(self, quote: str) -> tuple[list[Span], str]:
        """Where these words are, and how they are written there. Nothing when they are not.

        An endless quote is cut, and what the user isn't shown proves nothing.
        """
        shown, room, cut = [], _LONGEST_QUOTE, ""
        for first, last in self._found(quote):
            if last - first > room:
                last, cut = max(self.plain.rfind(" ", first, first + room), first), " …"
                last = last if last > first else first + room  # not a single space in there
            if last > first:
                shown.append((first, last))
            room -= last - first
        return shown, self._written_there(shown) + cut

    def _written_there(self, found: Sequence[Span]) -> str:
        pieces = (UNSEEN.sub("", self._slice(first, last)) for first, last in found)
        words = " … ".join(" ".join(piece.split()) for piece in pieces)
        return words[: 2 * _LONGEST_QUOTE]  # a letter may carry a hundred accents

    def _slice(self, first: int, last: int) -> str:
        return self.text[self.places[first] : self.places[last - 1] + 1]

    # --- What they say ---

    def _proven(self, fact: Fact, found: Sequence[Span]) -> bool:
        name, value = fact.name, fact.value
        low, high = LIMITS.get(name, (None, None))
        if low is not None and not low <= value <= high:
            return False
        if name in CHOICES:
            return self._told(name, value, found)
        if (name in THINGS and not value) or value == frozenset():
            return self._none_of(name, found)
        pieces = [self.plain[first:last] for first, last in found]
        plain = " … ".join(pieces)
        match name:
            case "rooms" | "bedrooms" | "bathrooms" | "parking_spaces":
                return True in self._hear(COUNTED[name], found) and so_many(name, pieces, value)
            case "living_area" | "land_area" | "garden_area":
                return any(is_area(name, self.plain, span, value) for span in found)
            case "year_built":
                return any(is_year(self.plain, span, value) for span in found)
            case "price":
                return any(is_price(self.plain, span, value) for span in found)
            case "energy_class" | "ghg_class":
                after = self.places[found[-1][1] - 1] + 1
                return is_letter(name, fact.quote or "", self.text[after : after + 12], value)
            case "condition":
                return self._in_this_state(value, found)
            case "floor":
                return value in floors(plain)
            case "condo_fees":
                return by_the_year(plain, value)
            case "postcode":
                digits = plain.replace(" ", "")  # « 44 000 »
                return re.fullmatch("[0-9]{5}", value) is not None and value in digits
        return True

    def _hear(self, words: re.Pattern[str], found: Sequence[Span]) -> list[bool | None]:
        """Each time that a quote names this, whether it says that it is there."""
        return [
            self._there(named)
            for first, last in found
            for named in words.finditer(self.plain, max(first - _CLOSE, 0), last + _CLOSE)
            if named.start() < last and named.end() > first
        ]

    def _there(self, named: re.Match[str]) -> bool | None:
        """« Jardin » proves nothing in « pas de jardin ». None for a plan, or what is nearby."""
        before = self.plain[max(named.start() - _CLOSE, 0) : named.start()]
        after = self.plain, named.end()
        if YES_AFTER.match(*after):  # « ascenseur : non, cave : oui »
            return True
        if REFUSED.search(before) or NONE_AFTER.match(*after):
            return False
        return None if NOT_YET.search(before) or STILL_TO_COME.match(*after) else True

    def _told(self, name: str, value: Any, found: Sequence[Span]) -> bool:
        """These words name this choice, or refuse the contrary: « sans étage »."""
        heard = {choice: self._hear(words, found) for choice, words in CHOICES[name].items()}
        contrary = heard.get(not value, []) if isinstance(value, bool) else []
        if True in heard.get(value, []) or (False in contrary and True not in contrary):
            return True
        if any(heard.values()):  # something else is named
            return False
        if name == "top_floor" and not value:
            return any(below_the_top(self.plain[first:last]) for first, last in found)
        return value in BELIEVED.get(name, ())

    def _none_of(self, name: str, found: Sequence[Span]) -> bool:
        """« Sans ascenseur », « ni cave ni grenier », « garage : 0 ». Nobody writes that a home
        faces nowhere: Claude only means that it found nothing."""
        if name not in THINGS:
            return False
        heard = self._hear(THINGS[name], found)
        plain = " … ".join(self.plain[first:last] for first, last in found)
        return (
            (False in heard and True not in heard)
            or (name == "condo_fees" and 0.0 in figures_of(plain))
            or (name == "bedrooms" and STUDIO.search(plain) is not None)
        )

    def _in_this_state(self, state: Condition, found: Sequence[Span]) -> bool:
        """« Travaux » may be over, or refused, and « rénover » still to be done."""
        works, to_do = (  # works that are only planned are still to be done
            not {True, None}.isdisjoint(self._hear(words, found)) for words in (WORKS, TO_DO)
        )
        done = True in self._hear(DONE, found)
        if state in (Condition.MAJOR_WORKS, Condition.TO_REFRESH):
            return works and (to_do or not done)
        return done or not to_do

    def _on_a_level(self, fact: Fact, found: Sequence[Span]) -> tuple[Fact, ...]:
        """« Au rez-de-chaussée, un séjour et une chambre »: the level is named first, and goes
        with the proof. When Claude has every bedroom upstairs, it may have missed one."""
        choices = CHOICES[fact.name]
        levels = sorted(
            (*named.span(), choice)
            for choice, words in choices.items()
            for named in words.finditer(self.plain)
            if self._there(named)
        )

        def last_before(place: int) -> tuple[int, int, bool | None]:
            before = bisect_left(levels, (place,))
            return levels[before - 1] if before else (0, 0, None)

        rooms = (room.start() for room in A_BEDROOM.finditer(self.plain) if self._there(room))
        if not fact.value and any(last_before(room)[2] for room in rooms):
            return ()
        if any(self._hear(words, found) for words in choices.values()):
            return (fact,) if self._told(fact.name, fact.value, found) else ()
        first, last, level = last_before(found[0][0])
        if level is not fact.value:
            return ()
        return (replace(fact, quote=f"{self._written_there([(first, last)])} … {fact.quote}"),)

    def _listed(self, fact: Fact, found: Sequence[Span]) -> tuple[Fact, ...]:
        """The values that the text names. These words name one of them at least, and those of
        the others are added to the proof."""
        words = LISTS[fact.name]
        named = {value for value in fact.value if True in self._hear(words[value], found)}
        if not named:
            return ()
        proof = fact.quote or ""
        for value in sorted(fact.value - named):
            places = (one for one in words[value].finditer(self.plain) if self._there(one))
            if place := next(places, None):
                named.add(value)
                proof += f" … {self._written_there([place.span()])}"
        return (replace(fact, value=frozenset(named), quote=proof),)

    def _sales(self, fact: Fact, found: Sequence[Span]) -> tuple[Fact, ...]:
        """Whoever refuses this kind of sale no longer sees the home, and whoever is not told of
        it goes there for nothing: it is either sure, unsure, or denied by the listing."""
        sure, unsure = set(), set()
        for form in fact.value:
            if True in self._hear(SALES[form], found):
                sure.add(form)
            elif set(self._hear(ABOUT_SALES[form], found)) != {False}:
                unsure.add(form)
        kinds = {"sale_forms": sure, "sale_unsure": unsure}
        return tuple(
            replace(fact, name=name, value=frozenset(forms))
            for name, forms in kinds.items()
            if forms
        )


def quoted(quote: str, text: str) -> str | None:
    """See ``Written.quoted``."""
    return Written.of(text).quoted(quote)


def _bare(words: str) -> str:
    return Written.of(words).plain.strip(" .,;:!?'-")


def _says_little(words: str) -> bool:
    return sum(map(str.isalnum, words)) < 2
