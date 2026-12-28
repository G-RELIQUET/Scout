"""What the user decides about a property. Scout never changes it by itself."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Choice(StrEnum):
    DISCARDED = "discarded"  # from the inbox, with a reason
    TO_CONTACT = "to_contact"  # what « Garder » gives
    TO_VISIT = "to_visit"
    VISIT_PLANNED = "visit_planned"
    VISITED = "visited"
    OFFER_MADE = "offer_made"
    GIVEN_UP = "given_up"  # kept at first, and no longer


KEPT_CHOICES = (
    Choice.TO_CONTACT,
    Choice.TO_VISIT,
    Choice.VISIT_PLANNED,
    Choice.VISITED,
    Choice.OFFER_MADE,
)
"""Still of interest: Scout goes on reading these listings once a day."""


class Refusal(StrEnum):
    """Why a property was discarded, in one click."""

    PRICE = "price"
    PLACE = "place"
    SIZE = "size"
    CONDITION = "condition"
    LOOKS = "looks"
    KNOWN = "known"
    OTHER = "other"


CHOICE_LABELS: dict[Choice, str] = {
    Choice.DISCARDED: "écarté",
    Choice.TO_CONTACT: "à contacter",
    Choice.TO_VISIT: "à visiter",
    Choice.VISIT_PLANNED: "visite prévue",
    Choice.VISITED: "visité",
    Choice.OFFER_MADE: "offre faite",
    Choice.GIVEN_UP: "sans suite",
}

REFUSAL_LABELS: dict[Refusal, str] = {
    Refusal.PRICE: "trop cher",
    Refusal.PLACE: "mal situé",
    Refusal.SIZE: "surface ou pièces",
    Refusal.CONDITION: "trop de travaux",
    Refusal.LOOKS: "ne me plaît pas",
    Refusal.KNOWN: "déjà vu",
    Refusal.OTHER: "autre raison",
}


@dataclass(frozen=True, slots=True, kw_only=True)
class Decision:
    choice: Choice
    decided_at: datetime
    reason: Refusal | None = None  # only for ``DISCARDED``
    note: str = ""
    loved: bool = False  # a heart, whatever the step. Never on ``DISCARDED``

    @property
    def is_for_its_price(self) -> bool:
        """Discarded, but worth another look for less."""
        return self.choice is Choice.DISCARDED and self.reason is Refusal.PRICE
