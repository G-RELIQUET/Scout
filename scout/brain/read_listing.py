"""Descriptions turned into facts, each with the words that prove it."""

from collections.abc import Sequence

from scout.brain.calls import Asks
from scout.brain.prompts import PATIENCE, instructions, numbered, shown
from scout.brain.schemas import Reading, Sheet, read_readings, reading_format
from scout.core.listing import READ_FACTS

TASK = "read_listing"  # its name in ``brain_calls``


async def read_listings(brain: Asks, sheets: Sequence[Sheet], *, model: str) -> dict[int, Reading]:
    """What these listings say, by place in ``sheets``. One question, whatever their number:
    the caller goes by ``prompts.how_many``.

    One that Claude left out is missing from the answer: it has not been read. Raises what
    ``Brain.ask`` raises, and ``BrainReplyError`` for an answer outside the format.

    - Instructions: ``scout/prompts/read_listing.md``. Format: ``reading_format``.
    - Each listing is ``prompts.shown``, with the facts that its page already gives
      (``Sheet.known``), so that Claude doesn't look for them.
    - No listing: no question.
    """
    if not sheets:
        return {}
    answer = await brain.ask(
        TASK,
        numbered(map(shown, sheets), map(_known, sheets)),
        system=instructions(TASK),
        schema=reading_format(),
        model=model,
        seconds=PATIENCE,
    )
    return read_readings(answer, sheets)


def _known(sheet: Sheet) -> str:
    """What Scout says above a listing: the facts not to look for, by their names."""
    names = [name for name in READ_FACTS if name in sheet.known]
    return f"Déjà connu, à ne pas donner : {', '.join(names)}." if names else ""
