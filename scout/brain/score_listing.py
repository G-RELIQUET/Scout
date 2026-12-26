"""The user's free wishes held against a listing, and one sentence that explains its score.

The score itself comes from ``scout.search.scoring``, without Claude: the same listing always
gets the same one.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from scout.brain.calls import Asks
from scout.brain.prompts import PATIENCE, instructions, numbered, shown
from scout.brain.schemas import Sheet, Weighing, read_weighings, weighing_format
from scout.core.criteria import CRITERIA
from scout.core.verdict import Finding, Judgment, shortcomings, wish_of

TASK = "score_listing"  # its name in ``brain_calls``


@dataclass(frozen=True, slots=True)
class Home:
    """A property as Claude is shown it, to be weighed."""

    sheet: Sheet
    judgments: tuple[Judgment, ...]  # its sentence speaks of what the home fails among them


async def weigh_listings(
    brain: Asks, homes: Sequence[Home], wishes: Sequence[str], *, model: str
) -> dict[int, Weighing]:
    """An opinion on each free wish and one sentence for each of these, by place in ``homes``.

    One question, whatever their number, for a single search: the caller goes by
    ``prompts.how_many``. One that Claude left out is missing from the answer. Raises what
    ``Brain.ask`` raises, and ``BrainReplyError`` for an answer outside the format.

    - Instructions: ``scout/prompts/score_listing.md``. Format: ``weighing_format``.
    - Each listing is ``prompts.shown``. Above it, the ``shortcomings`` of the home, and the
      wishes that its listing denies, as Claude found out in an earlier question. Not what the
      home has, which the page says just below the sentence, nor what is still to check: the
      sentence would speak of what the listing leaves out.
    - ``wishes`` are the user's own words, numbered from 1 above the listings: those without an
      opinion yet. There may be none: only the sentences are wanted then.
    - The sentence: French, for the user, 25 words or so. What makes this home worth a look,
      then what may put the user off. Neither its score nor its price, which change without it,
      nor its kind, town, areas and rooms, which the page writes just above, nor what the
      listing leaves out, which it writes just below.
    """
    if not homes:
        return {}
    texts, notes = [shown(home.sheet) for home in homes], [_lacks(home, wishes) for home in homes]
    answer = await brain.ask(
        TASK,
        f"{_asked(wishes)}\n\n{numbered(texts, notes)}",
        system=instructions(TASK),
        schema=weighing_format(wishes=bool(wishes)),
        model=model,
        seconds=PATIENCE,
    )
    told = ["\n".join(both) for both in zip(texts, notes, strict=True)]
    return read_weighings(answer, wishes, [home.sheet for home in homes], told)


def _asked(wishes: Sequence[str]) -> str:
    """One line for each: a wish written over several can't pass for the next one."""
    lines = [f"{number}. {_on_one_line(wish)}" for number, wish in enumerate(wishes, 1)]
    return "\n".join(["Souhaits :", *lines]) if lines else "Souhaits : aucun."


def _lacks(home: Home, asked: Collection[str]) -> str:
    """What Scout says above a listing. Never the words of the listing: not even a quote, which
    would let a site write where only Scout does.

    A reason stands alone, unless it starts with a figure: « 72 m² » of what? The name of its
    criterion made Claude say things twice: « mitoyenne, donc pas individuelle ».
    """
    lines = []
    for key, reason in shortcomings(home.judgments).items():
        name = CRITERIA[key].label
        lines.append(f"- {name} : {reason}" if reason[:1].isdigit() else f"- {reason or name}")
    denied = [wish_of(one.key) for one in home.judgments if one.finding is Finding.NOT_MET]
    lines += [
        f"- Souhait non exaucé : « {_on_one_line(wish)} »"
        for wish in denied
        if wish and wish not in asked
    ]
    return "\n".join(["Ce qui ne convient pas à cette personne :", *lines]) if lines else ""


def _on_one_line(wish: str) -> str:
    return " ".join(wish.split())
