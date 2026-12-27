"""The listings of an alert that no rule could read."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from scout.brain.calls import Asks
from scout.brain.prompts import LONGEST, PATIENCE, instructions, numbered
from scout.brain.proofs import quoted
from scout.brain.schemas import PageRead, cards_format, read_cards_answer

TASK = "read_alert"  # its name in ``brain_calls``

_NOT_FOR_SALE = (("transaction", "rent"), ("kind", "other"))


async def read_cards(
    brain: Asks, texts: Sequence[str], *, model: str
) -> dict[int, PageRead | None]:
    """What these cards say, by place in ``texts``. One question, whatever their number: the
    caller gives ``prompts.AT_ONCE`` of them at most.

    A card shows one home, in a few lines: no description. None for one that shows none: an
    advertisement, the search of the user. One that shows several comes back without any fact.
    One that Claude left out is missing from the answer: it has not been read. Raises what
    ``Brain.ask`` raises, and ``BrainReplyError`` for an answer outside the format. No card: no
    question.

    - Instructions: ``scout/prompts/read_alert.md``. Format: ``cards_format``.
    - Phone numbers and e-mail addresses are already out of them. Claude sees neither their
      links nor their photos.
    - Beyond ``LONGEST``, a card is cut, as ``prompts.how_many`` counts it: it is a whole alert.
    - A rental, a garage or an office that Scout has no proof of: no fact either.
    - « Sous compromis » is for the rules to see, before: Claude takes that home for one on sale.
    """
    if not texts:
        return {}
    cards = [text[:LONGEST] for text in texts]
    answer = await brain.ask(
        TASK,
        numbered(cards),
        system=instructions(TASK),
        schema=cards_format(),
        model=model,
        seconds=PATIENCE,
    )
    read = read_cards_answer(answer, cards)
    for item in answer["listings"]:  # its shape has just been checked
        page = read.get(item["number"] - 1)
        if page is not None and _is_in_doubt(item["facts"], page, cards[item["number"] - 1]):
            read[item["number"] - 1] = replace(page, facts=())
    return read


def _is_in_doubt(said: Mapping[str, Any], read: PageRead, card: str) -> bool:
    """Claude takes it for a rental, a garage or an office, by words of the card that prove
    nothing to Scout: « libre le 1er mars ». The other facts alone would make a home for sale."""
    proven = {fact.name for fact in read.facts}
    return any(
        name in said
        and name not in proven
        and said[name]["value"] == value
        and quoted(said[name]["quote"], card) is not None
        for name, value in _NOT_FOR_SALE
    )
