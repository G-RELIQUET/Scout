"""A listing found in a page that no reader understands, or in a text pasted by the user."""

from scout.brain.calls import Asks
from scout.brain.prompts import instructions, numbered
from scout.brain.schemas import PageRead, page_format, read_page_answer
from scout.core.privacy import scrub

TASK = "read_page"  # its name in ``brain_calls``
LONGEST = 20_000  # characters. Beyond, a page speaks of other listings


async def read_page(brain: Asks, text: str, *, model: str) -> PageRead | None:
    """The listing that this text shows. None when it shows none, or several of them.

    ``text`` is what a reader would see: neither HTML nor scripts. One question, even when
    Claude finds nothing. Raises what ``Brain.ask`` raises, and ``BrainReplyError`` for an
    answer outside the format. An empty text: None, without any question.

    - Instructions: ``scout/prompts/read_page.md``. Format: ``page_format``.
    - Phone numbers and e-mail addresses are taken out first: Claude doesn't see them.
    - Beyond ``LONGEST``, the text is cut, for Claude and for what is kept of it.
    """
    text = scrub(text).strip()[:LONGEST]
    if not text:
        return None
    answer = await brain.ask(
        TASK,
        numbered([text]),  # between two lines that the page can't forge
        system=instructions(TASK),
        schema=page_format(),
        model=model,
    )
    return read_page_answer(answer, text)
