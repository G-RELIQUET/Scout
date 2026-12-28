"""The instructions given to Claude, and how the texts of others are shown to it."""

import re
import secrets
from collections.abc import Iterable
from functools import cache
from itertools import accumulate, zip_longest
from pathlib import Path

from scout.brain.schemas import Sheet

FOLDER = Path(__file__).parents[1] / "prompts"

AT_ONCE = 8
"""Listings in one question. Each question has a fixed cost, but a long answer gets careless."""
ROOM = 16_000
"""Characters of listings in one question, for the same reason."""
PATIENCE = 180.0
"""Seconds to wait for its answer. Eight long listings to read, or eight homes held against
twenty wishes, take a minute (tried on 24 December 2026). A slow day must not stop them: an
answer that comes too late has cost as much as another."""
LONGEST = 8_000
"""Characters of one description. Beyond, it no longer speaks of the home."""

_LONGEST_TITLE = 300
_LIKE_OURS = re.compile(r"(?:[=\uff1d\ufe66\ua78a\u2550\u2261\u2a75][\ufe0e\ufe0f]?[^\S\n]?){2,}")
"""A row of « = », or of signs that look like it, as in the lines of ``numbered``."""


@cache
def instructions(name: str) -> str:
    """``scout/prompts/<name>.md``, for the ``system`` of a question.

    They go on the command line, which other programs of the computer can read: only
    Scout's own words. What a site or the user wrote goes into the question itself.
    """
    return (FOLDER / f"{name}.md").read_text(encoding="utf-8").strip()


def how_many(sheets: Iterable[Sheet]) -> int:
    """How many of these, from the first one on, go together in one question.

    ``AT_ONCE`` and ``ROOM`` are the limits. At least one, unless there is none.
    """
    lengths = list(accumulate(len(shown(sheet)) for sheet in sheets))[:AT_ONCE]
    return max(sum(length <= ROOM for length in lengths), min(len(lengths), 1))


def shown(sheet: Sheet) -> str:
    """What Claude is given of a listing: its title, then its text up to ``LONGEST``."""
    return f"{sheet.title[:_LONGEST_TITLE]}\n\n{sheet.description[:LONGEST]}".strip()


def numbered(texts: Iterable[str], notes: Iterable[str] = ()) -> str:
    """Several listings in one question, numbered from 1, each between two lines of Scout.

    Both lines hold a mark drawn for this question alone, that no listing can guess. It isn't
    enough: Haiku takes « === Fin 2 (another mark) === » for the end of a listing, and no
    longer reads what follows (tried on 24 December 2026). So a text loses its rows of « = »,
    and the instructions say where a listing ends.

    ``notes`` are what Scout itself says of each one, « » for nothing. They go above its first
    line, under a line of their own that no listing can write. Without that line, a listing that
    copied a note could silence another one, now and then (same day).
    """
    mark, parts = secrets.token_hex(4), []
    for number, (text, note) in enumerate(zip_longest(texts, notes, fillvalue=""), 1):
        said = f"=== Scout, sur l'annonce {number} ({mark}) ===\n{note}\n" if note else ""
        text = _LIKE_OURS.sub("-", text)
        parts.append(
            f"{said}=== Annonce {number} ({mark}) ===\n{text}\n=== Fin {number} ({mark}) ==="
        )
    return "\n\n".join(parts)
