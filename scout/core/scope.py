"""What the active searches ask of a site: the part that an address can answer."""

from collections.abc import Collection
from dataclasses import dataclass

from scout.core.listing import Kind


@dataclass(frozen=True, slots=True)
class Zone:
    """Where one search looks, and for what."""

    kinds: frozenset[Kind]
    towns: frozenset[str]  # INSEE codes

    def may_hold(self, kind: Kind | None, towns: Collection[str]) -> bool:
        return (kind is None or kind in self.kinds) and not self.towns.isdisjoint(towns)


@dataclass(frozen=True, slots=True)
class Scope:
    """One zone per search: houses wanted here and flats wanted there stay apart."""

    zones: tuple[Zone, ...] = ()

    def may_hold(self, kind: Kind | None, towns: Collection[str]) -> bool:
        """Whether a listing of this kind, in one of these towns, could suit a search.

        ``towns`` holds every town that the address may mean. A doubt counts as a
        yes: the page of the listing will settle it.
        """
        return any(zone.may_hold(kind, towns) for zone in self.zones)

    def covers(self, other: "Scope") -> bool:
        """Whether whoever looked for this has also looked everywhere ``other`` asks for."""
        return all(
            self.may_hold(kind, (town,))
            for zone in other.zones
            for kind in zone.kinds
            for town in zone.towns
        )
