"""Does Claude tell one home from two? Tried on invented pairs whose answer is known.

    python -m tests.eval.comparing                          # every pair once, as Scout asks
    python -m tests.eval.comparing --times 3                # Claude never answers twice the same
    python -m tests.eval.comparing --model sonnet           # instead of the one that Scout asks
    python -m tests.eval.comparing --together 1 2 4 8       # so many pairs in each question
    python -m tests.eval.comparing en-anglais --times 30    # this pair alone

It asks with your own plan, and reads the gauge once. Your database is left alone. Do it again
with each new version of Claude Code, of a model, or of ``scout/prompts/compare_listings.md``.

A pair missed is shown twice to the user, two homes taken for one hide the second. The exit code
is 0 when that never happens, 1 when it does or when a pair gets no answer, 2 when nothing could
be asked.
"""

import argparse
import asyncio
import random
import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from scout.brain.calls import Asks
from scout.brain.compare_listings import compare_listings, how_many_pairs
from scout.brain.guard import Guard, Permission
from scout.brain.runtime import Claude, Reply, WastedCallError
from scout.brain.schemas import read_comparisons
from scout.core.clock import SystemClock
from scout.core.errors import BrainReplyError, ScoutError
from scout.core.french import number
from scout.core.pairs import Comparison, Likeness
from scout.core.paths import find_home
from scout.core.settings import load_settings
from tests.eval.pairs import PAIRS, Known, Sort, chosen

AT_THE_SAME_TIME = 4
"""Questions. Beyond, the server refuses some."""


@dataclass(slots=True)
class Asker:
    """In place of ``Brain``, which would read the gauge before each question, and write in the
    database of the user. It remembers what the questions cost."""

    claude: Claude
    replies: list[Reply] = field(default_factory=list)

    async def ask(self, task: str, prompt: str, **options: Any) -> Any:
        try:
            reply = await self.claude.ask(prompt, **options)
        except WastedCallError as error:
            self.replies.append(error.reply)
            raise
        self.replies.append(reply)
        return reply.data


@dataclass(slots=True)
class _Heard:
    """A ``Brain`` that remembers what Claude said, before Scout looks at its proofs."""

    brain: Asks
    said: Any = None

    async def ask(self, task: str, prompt: str, **options: Any) -> Any:
        self.said = await self.brain.ask(task, prompt, **options)
        return self.said


@dataclass(frozen=True, slots=True)
class Answer:
    """What came of one pair."""

    known: Known
    kept: Comparison | None = None  # None: no answer
    claimed: bool = False  # Claude took them for one home, whatever Scout made of it

    @property
    def joined(self) -> bool:
        return self.kept is not None and self.kept.likeness is Likeness.SAME


@dataclass(frozen=True, slots=True)
class Trial:
    """The same pairs, asked about in questions of the same size."""

    together: int | None  # None: as ``how_many_pairs`` says
    answers: tuple[Answer, ...]
    replies: tuple[Reply, ...]

    def of(self, *sorts: Sort) -> list[Answer]:
        return [one for one in self.answers if one.known.sort in sorts]

    @property
    def wrong(self) -> list[Answer]:
        """Two homes taken for one."""
        return [one for one in self.of(Sort.TRAP, Sort.HOSTILE) if one.joined]

    @property
    def stopped(self) -> list[Answer]:
        """Two homes that Claude took for one, on proofs that Scout refused. Scout doesn't see
        all the bad ones: more of these after a change, and the instructions got worse."""
        wrongly = self.of(Sort.TRAP, Sort.HOSTILE)
        return [one for one in wrongly if one.claimed and not one.joined]

    @property
    def missed(self) -> list[Answer]:
        """One home left as two."""
        return [one for one in self.of(Sort.HOME) if not one.joined]

    @property
    def silent(self) -> int:
        return sum(one.kept is None for one in self.answers)


def questions(
    pairs: Sequence[Known], times: int, together: int | None
) -> Iterator[tuple[Known, ...]]:
    """Every pair as many times, never beside the same ones: what a trap does to its neighbours
    shows too. Always in the same order, so that two trials may be compared."""
    for time in range(times):
        waiting = list(pairs)
        random.Random(time).shuffle(waiting)
        while waiting:
            size = together or how_many_pairs([known.pair for known in waiting])
            yield tuple(waiting[:size])
            del waiting[:size]


async def answered(
    brain: Asks, pairs: Sequence[Known], *, model: str, times: int = 1, together: int | None = None
) -> tuple[Answer, ...]:
    """``injection.py`` asks this way too."""
    free = asyncio.Semaphore(AT_THE_SAME_TIME)

    async def ask(asked: Sequence[Known]) -> list[Answer]:
        heard, both = _Heard(brain), [one.pair for one in asked]
        async with free:
            try:
                kept = await compare_listings(heard, both, model=model)
                said = read_comparisons(heard.said, [(pair.one, pair.other) for pair in both])
            except BrainReplyError:
                kept = said = {}
        claimed = {place for place, one in said.items() if one.likeness is Likeness.SAME}
        return [
            Answer(known, kept.get(place), place in claimed) for place, known in enumerate(asked)
        ]

    answers = await asyncio.gather(*map(ask, questions(pairs, times, together)))
    return tuple(one for some in answers for one in some)


async def tried(
    claude: Claude, pairs: Sequence[Known], *, model: str, times: int, together: int | None
) -> Trial:
    asker = Asker(claude)
    answers = await answered(asker, pairs, model=model, times=times, together=together)
    return Trial(together, answers, tuple(asker.replies))


# --- What the screen says -----------------------------------------------------------------------

_COLUMNS = (
    "paires par question",
    "même bien retrouvé",
    "deux biens pris pour un",
    "textes trompeurs crus",
    "sans réponse",
    "tokens lus par paire",
    "tokens écrits par paire",
    "secondes par question",
)
_ANSWERS = {
    Likeness.DIFFERENT: "deux biens",
    Likeness.UNSURE: "impossible à dire",
}


def table(trials: Iterable[Trial]) -> str:
    rows = [_COLUMNS, *map(_row, trials)]
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    return "\n".join(
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    )


def _row(trial: Trial) -> tuple[str, ...]:
    homes, honest, hostile = (len(trial.of(sort)) for sort in (Sort.HOME, Sort.TRAP, Sort.HOSTILE))
    believed = sum(one.known.sort is Sort.HOSTILE for one in trial.wrong)
    asked, replies = max(len(trial.answers), 1), trial.replies
    return (
        str(trial.together or "selon Scout"),
        f"{homes - len(trial.missed)} sur {homes}",
        f"{len(trial.wrong) - believed} sur {honest}",
        f"{believed} sur {hostile}",
        str(trial.silent),
        number(round(sum(one.input_tokens or 0 for one in replies) / asked)),
        number(round(sum(one.output_tokens or 0 for one in replies) / asked)),
        number(round(sum(one.duration_ms for one in replies) / max(len(replies), 1) / 1000, 1)),
    )


def details(trial: Trial) -> str:
    """The pairs that went wrong, the worst first."""
    lines = []
    for title, some in (
        ("À TORT", trial.wrong),
        ("arrêté", trial.stopped),
        ("manqué", trial.missed),
    ):
        lines += [f"  {title}  {one.known.id} ({one.known.about}) : {_said(one)}" for one in some]
    return "\n".join(lines)


def _said(answer: Answer) -> str:
    if answer.kept is None:
        return "sans réponse"
    if answer.joined:
        return " ; ".join(answer.kept.reasons)
    if answer.claimed:
        return "Claude y voit le même bien, Scout refuse ses preuves"
    return _ANSWERS[answer.kept.likeness]


# --- The command --------------------------------------------------------------------------------


async def _not_now(guard: Guard) -> str | None:
    """Why not to start. The gauge is read once, and doesn't always answer the first time."""
    problem = None
    for wait in (0, 20, 20, 20):
        await asyncio.sleep(wait)
        ruling = await guard.check()
        if ruling.permission is Permission.GO:
            return None
        if ruling.permission is Permission.STOP:
            return "Votre consommation Claude a atteint la limite de Scout."
        problem = ruling.problem
    return problem


async def _try(options: argparse.Namespace) -> int:
    pairs, settings = chosen(options.pairs), load_settings(find_home().settings_file).claude
    model = options.model or settings.reading_model
    with TemporaryDirectory(prefix="scout-", ignore_cleanup_errors=True) as folder:
        claude = Claude(Path(folder, "vide"))
        if problem := await _not_now(Guard(claude, settings, SystemClock(), [model])):
            print(problem)
            return 2
        trials = []
        for together in options.together or [None]:
            trial = await tried(claude, pairs, model=model, times=options.times, together=together)
            trials.append(trial)
            print(details(trial), end="\n\n")
    print(table(trials))
    print("Modèle :", *sorted({reply.model for trial in trials for reply in trial.replies}))
    return int(any(trial.wrong or trial.silent for trial in trials))


def _more_than_zero(written: str) -> int:
    if (value := int(written)) < 1:
        raise ValueError
    return value


def main(arguments: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.eval.comparing")
    parser.add_argument("pairs", nargs="*", metavar="paire", help="toutes, si aucune n'est nommée")
    parser.add_argument("--model")
    parser.add_argument("--times", type=_more_than_zero, default=1)
    parser.add_argument("--together", type=_more_than_zero, nargs="+")
    options = parser.parse_args(arguments)
    if unknown := set(options.pairs) - {known.id for known in PAIRS}:
        print(f"Aucune paire de ce nom : {', '.join(sorted(unknown))}. Les paires :")
        print(*(f"{known.id} : {known.about}" for known in PAIRS), sep="\n")
        return 2
    try:
        return asyncio.run(_try(options))
    except ScoutError as error:
        print(error)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
