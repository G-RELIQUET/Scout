"""How well Claude reads the listings that a person has corrected, and what it costs.

    python -m tests.eval.reading                  # with the model and the effort of Scout
    python -m tests.eval.reading --effort medium  # or --model sonnet, or after a change of words
    python -m tests.eval.reading --times 3        # Claude never answers twice the same
    python -m tests.eval.reading --fields         # against the pages, without any correction

It asks what the loop asks, with your own plan and behind the same guard. Your database is left
alone. Each trial stays in ``runs/``, beside the listings: the next one made with other settings
tells what has changed since.
"""

import argparse
import asyncio
import json
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from hashlib import sha256
from operator import attrgetter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from scout.brain.calls import Asks, Brain
from scout.brain.guard import Guard, Ruling
from scout.brain.prompts import AT_ONCE, LONGEST, ROOM, how_many
from scout.brain.read_listing import read_listings
from scout.brain.runtime import Claude
from scout.brain.schemas import READ_FACTS, UNUSABLE, Reading, Sheet
from scout.core.clock import SystemClock
from scout.core.codec import from_plain, to_plain
from scout.core.errors import BrainError, BrainReplyError, ScoutError
from scout.core.french import measure, number, percent, when
from scout.core.listing import LABELS
from scout.core.paths import find_home
from scout.core.settings import load_settings
from scout.core.state import BrainCall
from scout.search.steps.reading import CONTROL
from scout.store import Store
from tests.eval.cases import FOLDER, Answer, Case, Mark, Tally, by_fact, compare, load
from tests.eval.sheet import PASSING, describe, why

GOAL = 0.95
"""The share of the facts given that has to be right, for milestone 4 to end."""

EFFORTS = ("low", "medium", "high", "xhigh", "max")
_USUAL_EFFORT = Brain.ask.__kwdefaults__["effort"]


# --- One trial ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Read:
    """One listing, read once."""

    case: str
    time: int  # the first one, the second one… with ``--times``
    reading: Reading | None  # None: left out of an answer, or no usable answer about it alone


@dataclass(frozen=True, slots=True, kw_only=True)
class Trial:
    """What is kept of a run: the facts that Claude gave, with their words, and what they cost.

    Not their marks. They are given again each time: a listing corrected since then would
    otherwise pass for a change of Claude.
    """

    ended_at: datetime
    model: str  # the exact one that answered: « haiku » is another one after an update
    effort: str
    instructions: str  # see ``_print_of``
    fields: bool  # held against the pages, and not against the texts
    times: int
    wanted: int  # listings to read, each counted as many times
    reads: tuple[Read, ...]
    useless: int  # questions without a usable answer
    calls: tuple[BrainCall, ...]
    stopped: str | None = None  # French: why it ended before the last listing

    @property
    def settings(self) -> tuple[str, str, str]:
        return self.model, self.effort, self.instructions

    @property
    def whole(self) -> bool:
        """Nothing is missing. On a part of the set, no goal is reached."""
        return self.stopped is None and all(one.reading is not None for one in self.reads)

    @property
    def by_listing(self) -> Mapping[str, Sequence[Read]]:
        """Without what was left out of an answer."""
        found = defaultdict(list)
        for one in self.reads:
            if one.reading is not None:
                found[one.case].append(one)
        return found


def chosen(cases: Iterable[Case], *, unchecked: bool, fields: bool) -> list[Case]:
    """Those to read. The sites come side by side in a question, as in real life.

    Always in the same order, and one more listing in the set doesn't move the others.
    """
    if fields:
        kept = [case for case in cases if not case.fields.keys().isdisjoint(READ_FACTS)]
    else:
        kept = [case for case in cases if case.checked or unchecked]
    return sorted(kept, key=lambda case: sha256(case.id.encode()).hexdigest())


def ask_claude(
    cases: Sequence[Case], *, model: str | None, effort: str | None, times: int, fields: bool
) -> Trial:
    """The calls are noted in a database that lasts no longer than this: their tokens are there.

    A limit, an account signed out or Ctrl-C may end it early, and ``Trial.stopped`` says so.
    When nothing was read before that, the error comes out.
    """
    settings, clock = load_settings(find_home().settings_file).claude, SystemClock()
    model = model or settings.reading_model
    started_at, stopped = clock.now(), None
    with TemporaryDirectory(prefix="scout-", ignore_cleanup_errors=True) as folder:
        store = Store.open(Path(folder) / "scout.db")
        claude = Claude(Path(folder) / "empty")
        guard = _Patient(claude, replace(settings, reading_model=model), clock)
        brain = _Watched(Brain(claude, guard, store.brain_calls, clock), effort)
        reader = _Reader(brain, model, _without_its_page if fields else attrgetter("sheet"))
        try:
            asyncio.run(reader.read(cases, times))
        except (BrainError, KeyboardInterrupt) as error:
            if not reader.reads:
                raise
            stopped = why(error)
        calls = store.brain_calls.since(started_at)
    return Trial(
        ended_at=clock.now(),
        model=next((call.model for call in calls if call.succeeded), model),
        effort=brain.effort,
        instructions=brain.instructions,
        fields=fields,
        times=times,
        wanted=len(cases) * times,
        reads=tuple(reader.reads),
        useless=reader.useless,
        calls=tuple(calls),
        stopped=stopped,
    )


class _Patient(Guard):
    """Waits for a gauge that can't be read, as the loop does, rather than give up a trial that is
    half paid for. When other programs ask for it too, that lasts a minute or two, every few
    minutes (seen on 24 December 2026)."""

    async def check(self) -> Ruling:
        for _ in range(10):
            ruling = await super().check()
            if not PASSING.search(ruling.problem or ""):
                return ruling
            print("… consommation illisible, nouvel essai dans une minute", file=sys.stderr)
            await self._clock.sleep(60)
        return await super().check()


class _Watched:
    """``Brain``, at the effort of the command line when there is one. Notes how it was asked."""

    def __init__(self, brain: Asks, effort: str | None) -> None:
        self._brain = brain
        self._chosen = {"effort": effort} if effort else {}
        self.effort = self.instructions = ""

    async def ask(self, *question: Any, **options: Any) -> Any:
        options |= self._chosen
        self.effort = options.get("effort", _USUAL_EFFORT)
        self.instructions = _print_of(options["system"], options["schema"])
        return await self._brain.ask(*question, **options)


def _print_of(system: str, schema: Mapping[str, Any]) -> str:
    """Another one as soon as something that weighs on the answers has changed: a word of the
    instructions, the format, how many listings go together."""
    whole = json.dumps([system, schema, AT_ONCE, ROOM, LONGEST])
    return sha256(whole.encode()).hexdigest()[:8]


class _Reader:
    """Asks about the listings as ``ReadingPass`` does, except that each has a single try.

    What was read before something went wrong is still there.
    """

    def __init__(self, brain: Asks, model: str, show: Callable[[Case], Sheet]) -> None:
        self._brain = brain
        self._model = model
        self._show = show
        self.reads: list[Read] = []
        self.useless = 0

    async def read(self, cases: Sequence[Case], times: int) -> None:
        for time in range(1, times + 1):
            waiting = cases
            while batch := waiting[: how_many(map(self._show, waiting))]:
                waiting = waiting[len(batch) :]
                await self._about(batch, time)
                print(f"… {len(self.reads)} sur {len(cases) * times}", file=sys.stderr)

    async def _about(self, batch: Sequence[Case], time: int) -> None:
        readings: Mapping[int, Reading] = {}
        with suppress(BrainReplyError):
            readings = await self._ask([self._show(case) for case in batch])
        for place, case in enumerate(batch):
            if place not in readings and len(batch) > 1:  # maybe because of another one
                await self._about([case], time)
                continue
            if place not in readings and 0 not in await self._ask([CONTROL]):
                raise BrainReplyError(UNUSABLE)  # Claude itself is in trouble
            self.reads.append(Read(case.id, time, readings.get(place)))

    async def _ask(self, sheets: Sequence[Sheet]) -> Mapping[int, Reading]:
        try:
            return await read_listings(self._brain, sheets, model=self._model)
        except BrainReplyError:
            self.useless += 1
            raise


def _without_its_page(case: Case) -> Sheet:
    """No fact is said to be known. Nor is there a title: many sites write it themselves, with
    the very figures that Claude is to be compared with."""
    return Sheet("", case.description)


# --- The trials before --------------------------------------------------------------------


def keep(trial: Trial, folder: Path) -> Path:
    file = folder / "runs" / f"{trial.ended_at:%Y-%m-%d-%H%M%S-%f}.json"
    file.parent.mkdir(exist_ok=True)
    text = json.dumps(to_plain(trial), ensure_ascii=False, indent=1)
    file.write_text(text, encoding="utf-8")
    return file


def previous(trial: Trial, folder: Path) -> Trial | None:
    """The last one with other settings that measured the same thing, on some of these listings."""
    for file in sorted((folder / "runs").glob("*.json"), reverse=True):
        try:
            other = from_plain(Trial, json.loads(file.read_text(encoding="utf-8")))
        except ValueError:
            print(f"Essai d'une autre version, laissé de côté : {file.name}", file=sys.stderr)
            continue
        shared = trial.by_listing.keys() & other.by_listing.keys()
        if shared and other.fields == trial.fields and other.settings != trial.settings:
            return other
    return None


# --- The marks ----------------------------------------------------------------------------

_FALSE = (Mark.WRONG, Mark.INVENTED)
_WORST_FIRST = (*_FALSE, Mark.MISSED, None, Mark.RIGHT)
"""None: the text says nothing of a fact, and neither does Claude."""


def marks(trial: Trial, cases: Mapping[str, Case], time: int | None = None) -> list[Answer]:
    """What each answer about these listings is worth. ``time``: only those of that reading."""
    return [
        answer
        for name, reads in trial.by_listing.items()
        for one in reads
        if name in cases and time in (None, one.time)
        for answer in _mark(cases[name], one.reading, fields=trial.fields)
    ]


def _mark(case: Case, reading: Reading, *, fields: bool) -> list[Answer]:
    """Against what its text says. With ``fields``, against its page, and only for the facts
    that both the page and Claude give."""
    if not fields:
        return compare(case, reading)
    page = replace(case, says=case.fields, fields={}, open=frozenset())
    return [answer for answer in compare(page, reading) if answer.mark in (Mark.RIGHT, Mark.WRONG)]


def usual(trial: Trial, cases: Mapping[str, Case]) -> dict[str, dict[str, Answer]]:
    """By listing then by fact, the answer that came most often. On a tie, the worst one.

    A fact is not there when Claude mostly left it out, and rightly so.
    """
    found: dict[str, dict[str, Answer]] = {}
    for name, reads in trial.by_listing.items():
        if name not in cases:
            continue
        times = [
            {answer.fact: answer for answer in _mark(cases[name], one.reading, fields=trial.fields)}
            for one in reads
        ]
        found[name] = {}
        for fact in dict.fromkeys(fact for given in times for fact in given):
            by_mark = defaultdict(list)
            for given in times:
                answer = given.get(fact)
                by_mark[answer and answer.mark].append(answer)
            (answer, *_) = max((by_mark[mark] for mark in _WORST_FIRST), key=len)
            if answer is not None:
                found[name][fact] = answer
    return found


def guaranteed(answers: Sequence[Answer], reads: Mapping[str, Sequence[Read]]) -> float | None:
    """``Tally.at_least``, where each listing counts once however many times it was read.

    Reading the same ones again says more of Claude, and nothing more of the other listings.
    """
    times = sum(map(len, reads.values())) / len(reads)
    counts = Tally.of(answers).counts
    return Tally({mark: count / times for mark, count in counts.items()}).at_least


# --- What is shown ------------------------------------------------------------------------


def report(
    trial: Trial, cases: Mapping[str, Case], before: Trial | None = None, aside: int = 0
) -> Iterator[str]:
    """For someone who is no statistician. Of a listing: its name, and the words of a mistake.

    ``aside``: how many were not read, because nobody has checked them.
    """
    answers = marks(trial, cases)
    yield from _what_was_read(trial, aside)
    yield ""
    yield from _agreement(answers) if trial.fields else _quality(trial, cases, answers)
    dropped = sum(one.reading.dropped for reads in trial.by_listing.values() for one in reads)
    yield f"Faits refusés par Scout, faute de preuve dans l'annonce : {dropped}."
    yield f"Annonces oubliées par Claude : {sum(one.reading is None for one in trial.reads)}."
    yield ""
    yield from _mistakes(answers, fields=trial.fields)
    yield from _left_out(answers)
    yield ""
    yield from _cost(trial)
    if before is not None:
        yield ""
        yield from _since(before, trial, cases)


def _what_was_read(trial: Trial, aside: int) -> Iterator[str]:
    way = f"par {trial.model} (effort {trial.effort}, consigne {trial.instructions})"
    if trial.stopped:
        yield f"Résultat partiel : {len(trial.reads)} lectures sur {trial.wanted}, {way}."
        yield trial.stopped
    else:
        times = f" {trial.times} fois" if trial.times > 1 else ""
        yield f"{_many(len(trial.by_listing), 'annonce lue')}{times} {way}."
    if aside:
        yield (
            f"Annonces laissées de côté, faute de vérification : {aside}."
            " Pour les vérifier : python -m tests.eval.sheet"
        )


def _quality(trial: Trial, cases: Mapping[str, Case], answers: Sequence[Answer]) -> Iterator[str]:
    tally = Tally.of(answers)
    right = tally.counts.get(Mark.RIGHT, 0)
    unchecked = sum(not cases[name].checked for name in trial.by_listing)
    if unchecked:
        yield (
            f"Attention, annonces que personne n'a vérifiées : {unchecked}. Leurs bonnes réponses"
            " viennent d'un autre modèle, qui se trompe aussi."
        )
    if tally.right is None:
        yield "Claude n'a donné aucun fait."
    else:
        if unchecked:
            verdict = "à juger sur des annonces vérifiées"
        elif not trial.whole:
            verdict = "à juger sur le jeu entier"
        else:
            verdict = "atteint" if tally.right >= GOAL else "non atteint"
        yield (
            f"Faits justes : {number(right)} sur les {number(tally.given)} donnés, soit"
            f" {_share(tally.right)}. Objectif de {_share(GOAL)} : {verdict}."
        )
        if trial.times > 1:
            shares = (Tally.of(marks(trial, cases, n + 1)).right for n in range(trial.times))
            told = ", ".join(_share(share) for share in shares if share is not None)
            yield f"D'une lecture à l'autre : {told}."
        sure = _share(guaranteed(answers, trial.by_listing))
        yield (
            f"Sur d'autres annonces, on peut compter sur {sure} au moins : ce jeu n'en prouve pas"
            " plus."
        )
    if tally.found is not None:
        said = right + sum(tally.counts.get(mark, 0) for mark in (Mark.WRONG, Mark.MISSED))
        yield (
            f"Faits trouvés : {number(right)} sur les {number(said)} que disent les textes, soit"
            f" {_share(tally.found)}."
        )


def _agreement(answers: Sequence[Answer]) -> Iterator[str]:
    tally = Tally.of(answers)
    if tally.right is None:
        yield "Claude n'a donné aucun des faits que donnent les pages."
        return
    yield (
        f"Claude et la page disent la même chose {number(tally.counts.get(Mark.RIGHT, 0))} fois"
        f" sur {number(tally.given)}, soit {_share(tally.right)}."
    )
    yield (
        "Ce n'est qu'un accord : un site se trompe aussi. Les titres n'ont pas été montrés à"
        " Claude, car beaucoup de sites les écrivent eux-mêmes, avec ces chiffres."
    )


def _mistakes(answers: Sequence[Answer], *, fields: bool) -> Iterator[str]:
    """Each of them, under its fact. The fact that is wrong most often comes first."""
    if all(answer.mark not in _FALSE for answer in answers):
        yield "Aucun désaccord." if fields else "Aucune erreur."
        return
    yield f"{'Désaccords' if fields else 'Erreurs'}, le fait le plus souvent concerné d'abord :"
    for fact, tally in by_fact(answers).items():
        alike = defaultdict(list)
        for answer in answers:
            if answer.fact == fact and answer.mark in _FALSE:
                alike[answer.case, answer.given].append(answer)
        if not alike:
            return
        yield f"  {_label(fact)} : {sum(map(len, alike.values()))} sur {number(tally.given)}"
        for (name, given), (answer, *others) in alike.items():
            times = f" ({len(others) + 1} fois)" if others else ""
            yield (
                f"    {name} : {_wanted(answer, fields=fields)}, Claude dit {_said(fact, given)}"
                f"{times}. « {answer.quote} »"
            )


def _left_out(answers: Sequence[Answer]) -> Iterator[str]:
    missed = [answer for answer in answers if answer.mark is Mark.MISSED]
    if missed:
        yield ""
        yield "Oublis, que Scout montrerait « non précisé » :"
    for fact, count in Counter(answer.fact for answer in missed).most_common():
        where = dict.fromkeys(answer.case for answer in missed if answer.fact == fact)
        yield f"  {_label(fact)} : {count}, dans {', '.join(where)}"


def _cost(trial: Trial) -> Iterator[str]:
    yield (
        f"Par annonce : {_each(trial, 'input_tokens')} tokens envoyés,"
        f" {_each(trial, 'output_tokens')} reçus, {_each(trial, 'duration_ms', 1000)} s."
        f" En tout : {_many(len(trial.calls), 'question')}."
    )
    if trial.useless:
        yield (
            f"Réponses inutilisables : {trial.useless}. Les annonces d'une telle question sont"
            " redemandées une par une, comme le fait Scout."
        )
    if silent := sum(call.input_tokens is None for call in trial.calls):
        yield f"Questions dont les tokens sont inconnus, et manquent ici : {silent}."
    if trial.fields:
        yield "Scout en demande moins : il ne fait pas chercher ce que la page donne déjà."


def _each(trial: Trial, what: str, unit: int = 1) -> str:
    """For one listing, whatever it took: the questions asked in vain count too."""
    total = sum(getattr(call, what) or 0 for call in trial.calls) / unit
    share = total / max(sum(map(len, trial.by_listing.values())), 1)
    return number(round(share) if share >= 100 else round(share, 1))


def _since(before: Trial, trial: Trial, cases: Mapping[str, Case]) -> Iterator[str]:
    both = {name: cases[name] for name in trial.by_listing if name in before.by_listing}
    names = ("le modèle", "l'effort", "la consigne")
    settings = zip(names, before.settings, trial.settings, strict=True)
    other = ", ".join(f"{name} {then}" for name, then, now in settings if then != now)
    yield (
        f"Depuis l'essai fait {when(before.ended_at, trial.ended_at)} avec {other},"
        f" sur {_many(len(both), 'annonce commune')} :"
    )
    for name, one in (("Avant", before), ("Maintenant", trial)):
        yield (
            f"  {name} : {_in_short(one, both)},"
            f" {_each(one, 'output_tokens')} tokens reçus par annonce."
        )
    moved = _moves(usual(before, both), usual(trial, both))
    words = _AGREEMENTS if trial.fields else _STANDINGS
    for heading, pairs in zip(words, moved, strict=False):
        yield f"  {heading} : {len(pairs)}"
        for was, now in pairs:
            one = now or was
            yield (
                f"    {one.case}, {_label(one.fact)} : {_wanted(one, fields=trial.fields)},"
                f" avant {_said(one.fact, was and was.given)},"
                f" maintenant {_said(one.fact, now and now.given)}"
            )
    if any(moved) and min(before.times, trial.times) < 3:
        yield (
            "  Claude ne répond pas deux fois pareil : quelques faits bougent sans raison."
            " Avec --times 3 pour les deux essais, la comparaison est plus sûre."
        )


def _in_short(trial: Trial, cases: Mapping[str, Case]) -> str:
    tally = Tally.of(marks(trial, cases))
    if tally.right is None:
        return "aucun fait donné"
    if trial.fields:
        return f"d'accord avec les pages à {_share(tally.right)}"
    return f"{_share(tally.right)} de faits justes, {_share(tally.found)} trouvés"


_STANDINGS = ("Faits devenus justes", "Faits devenus faux", "Faits désormais oubliés")
_AGREEMENTS = ("Désaccords disparus", "Nouveaux désaccords")  # nothing is left out there
_Pair = tuple[Answer | None, Answer | None]


def _moves(
    old: Mapping[str, Mapping[str, Answer]], new: Mapping[str, Mapping[str, Answer]]
) -> Sequence[Sequence[_Pair]]:
    """What each fact was and is, for those that have changed, in the order of ``_STANDINGS``."""
    moved: Sequence[list[_Pair]] = ([], [], [])
    for name in new:
        for fact in dict.fromkeys((*old[name], *new[name])):
            was, now = old[name].get(fact), new[name].get(fact)
            if _standing(was) != _standing(now):
                moved[_standing(now)].append((was, now))
    return moved


def _standing(answer: Answer | None) -> int:
    if answer is None or answer.mark is Mark.RIGHT:
        return 0
    return 1 if answer.mark in _FALSE else 2


def _wanted(answer: Answer, *, fields: bool) -> str:
    if answer.expected is None:
        return "le texte n'en dit rien"
    return f"{'la page dit' if fields else 'attendu'} {_said(answer.fact, answer.expected)}"


def _said(fact: str, value: Any) -> str:
    if value is None:
        return "rien"
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, frozenset):
        *others, last = sorted(LABELS[one] for one in value) or ["aucun"]
        return f"{', '.join(others)} et {last}" if others else last
    if isinstance(value, StrEnum):
        return LABELS[value]
    if fact == "year_built":
        return str(value)
    return measure(value, describe(fact)["unit"]).strip()


def _label(fact: str) -> str:
    return describe(fact)["label"]


def _share(share: float | None) -> str:
    """Never rounded up: 94,96 % is not 95 %, and 100 % is all of them."""
    return "aucun" if share is None else percent(math.floor(share * 1000 + 1e-9) / 10)


def _many(count: int, words: str) -> str:
    """« 1 annonce lue », « 16 annonces lues »."""
    if count > 1:
        words = " ".join(f"{word}s" for word in words.split())
    return f"{number(count)} {words}"


# --- The command --------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tests.eval.reading",
        description="Mesurer comment Claude lit les annonces, et ce que cela consomme.",
    )
    parser.add_argument("--model", help="sinon, celui des réglages de Scout")
    parser.add_argument("--effort", choices=EFFORTS, help="sinon, celui que Scout emploie")
    parser.add_argument(
        "--times", type=_at_least_one, default=1, metavar="N", help="lire N fois chaque annonce"
    )
    kinds = parser.add_mutually_exclusive_group()
    kinds.add_argument(
        "--unchecked", action="store_true", help="compter aussi les annonces non vérifiées"
    )
    kinds.add_argument(
        "--fields", action="store_true", help="comparer aux champs des pages, sans correction"
    )
    return parser


def _at_least_one(text: str) -> int:
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError("un nombre entier, à partir de 1")
    return int(text)


def main(arguments: Sequence[str], folder: Path = FOLDER) -> None:
    asked = _parser().parse_args(arguments)
    everything = load(folder)
    cases = chosen(everything, unchecked=asked.unchecked, fields=asked.fields)
    if not cases:
        raise SystemExit(_nothing_to_read(len(everything), fields=asked.fields))
    try:
        trial = ask_claude(
            cases, model=asked.model, effort=asked.effort, times=asked.times, fields=asked.fields
        )
    except (ScoutError, KeyboardInterrupt) as error:
        raise SystemExit(why(error)) from error
    file = keep(trial, folder)  # first of all: it has been paid for
    aside = 0 if asked.fields else len(everything) - len(cases)
    named = {case.id: case for case in cases}
    with suppress(AttributeError):  # a letter that this console lacks must not hide the rest
        sys.stdout.reconfigure(errors="replace")
    print("\n".join(report(trial, named, previous(trial, folder), aside)))
    print(f"\nEssai gardé : {file}")
    if trial.stopped:
        raise SystemExit(1)


def _nothing_to_read(held: int, *, fields: bool) -> str:
    if not held:
        return "Aucune annonce à lire. Pour en préparer 50 : python -m tests.eval.sheet make 50"
    if fields:
        return "Aucune page de ce jeu ne donne un fait que Claude cherche aussi."
    return (
        f"Personne n'a encore vérifié ces annonces ({held}). Pour le faire :"
        " python -m tests.eval.sheet. Pour les compter telles quelles : --unchecked"
    )


if __name__ == "__main__":
    main(sys.argv[1:])
