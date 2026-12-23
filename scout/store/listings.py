"""Listings, their facts and their price history."""

from dataclasses import dataclass
from datetime import datetime

from scout.core.listing import Listing, ListingDraft
from scout.store.database import Database


@dataclass(frozen=True, slots=True)
class Saved:
    listing: Listing
    is_new: bool
    previous_price: int | None = None  # set only when this save changed the price


@dataclass(frozen=True, slots=True)
class PricePoint:
    price: int
    seen_at: datetime


class Listings:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save(self, draft: ListingDraft, now: datetime, *, starting_stock: bool = False) -> Saved:
        """Create the listing, or complete the one with the same source and external id.

        First time: it gets its own property, and ``starting_stock`` is recorded.

        After that:

        - ``last_seen_at`` moves on and ``withdrawn_at`` is cleared: it is online;
        - the channel, address, title, description and publication date change
          only when the draft carries one, so a bare address erases nothing;
        - for each origin present in the draft, its facts replace all the facts
          of that origin. Other origins are left alone;
        - a different description drops the facts read in the old one
          (``Origin.TEXT``) and clears ``read_at``, unless the draft brings its own;
        - a price different from the last one adds a row to the history.
        """
        raise NotImplementedError

    def get(self, listing_id: int) -> Listing | None:
        """With all its facts, every origin included."""
        raise NotImplementedError

    def find(self, source: str, external_id: str) -> Listing | None:
        raise NotImplementedError

    def prices(self, listing_id: int) -> list[PricePoint]:
        """Oldest first."""
        raise NotImplementedError
