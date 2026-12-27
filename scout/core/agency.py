"""A local agency: what the directory says of it, and what Scout made of its site.

There are thousands of them, and no one could write a source for each. Scout looks at the
sites of those near the searches, and keeps here what it needs to read them, or why it doesn't.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from scout.core.state import SourceState


class Standing(StrEnum):
    """What may be done with the site of an agency."""

    NEW = "new"  # nobody has looked yet
    READ = "read"  # its listings are read, like those of any source
    UNREADABLE = "unreadable"  # no home for sale there, or none that Scout can read
    REFUSED = "refused"  # it keeps robots out
    CONDITIONS = "conditions"  # its legal notice forbids it, or can't be found
    SILENT = "silent"  # no answer, or an address that leads elsewhere


@dataclass(frozen=True, slots=True, kw_only=True)
class Agency:
    """One line of the directory that comes with Scout."""

    site: str  # "agence-exemple.fr", without « www. »: also the key of its source
    name: str  # "Agence Exemple"
    home: str  # "https://www.agence-exemple.fr/"
    offices: tuple[tuple[float, float], ...]  # latitude, longitude
    town: str | None = None  # "Rezé", that of its office nearest to the searches


@dataclass(frozen=True, slots=True, kw_only=True)
class Clues:
    """What a reader learned of a site the day it was looked at, to read it from then on."""

    maps: tuple[str, ...] = ()  # the site maps that hold its listings
    lists: tuple[str, ...] = ()  # without any, the first page of each of its lists for sale
    shapes: tuple[str, ...] = ()  # how the addresses of its listings look, in the reader's words


@dataclass(frozen=True, slots=True, kw_only=True)
class Look:
    """What came of looking at a site."""

    standing: Standing
    reader: str | None = None  # with ``READ``: the key of the reader, and what it learned
    clues: Clues = Clues()
    notice: str | None = None  # the address of its legal notice
    clause: str | None = None  # with ``CONDITIONS``: the sentence that closes it. None: no notice


@dataclass(frozen=True, slots=True, kw_only=True)
class AgencyState:
    """An agency near the searches: its site, like that of any source, and what came of it."""

    state: SourceState
    town: str | None = None
    look: Look = Look(standing=Standing.NEW)
    looked_at: datetime | None = None
