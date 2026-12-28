"""Two listings: the same home, or two of them.

A home is often sold by several agencies, and listed once by each. Shown twice, it is sorted
twice. Taken for another one, it disappears behind it: that is far worse, so a doubt keeps two
listings apart.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class Likeness(StrEnum):
    SAME = "same"
    UNSURE = "unsure"
    """Their texts have to be read."""
    UNLIKELY = "unlikely"
    """Nothing brings them together, and their texts would not tell either. It says nothing against
    whoever knows better."""
    DIFFERENT = "different"
    """Something sets them apart: whoever put them together was wrong."""


class Judge(StrEnum):
    """Who said so, the most trusted last: what the user says is never questioned."""

    RULES = "rules"
    CLAUDE = "claude"
    USER = "user"


@dataclass(frozen=True, slots=True)
class Comparison:
    """What comes of holding two listings side by side."""

    likeness: Likeness
    # Short French words for the page of the home, the strongest first: « même terrain de
    # 812 m² », « même année de construction (1998) ». With ``DIFFERENT``, what sets them apart.
    reasons: tuple[str, ...] = ()
    # By rules only: one point more is twice as likely. Claude is asked about the best ones first.
    odds: float = field(default=0.0, compare=False)
