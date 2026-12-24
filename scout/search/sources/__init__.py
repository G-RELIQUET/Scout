"""One listing source per file.

A source says where its listings are and how to read their fields. Request
pacing, robots.txt and the database are handled for it by the loop. Contract
and admission rules: docs/sources.md.
"""

from scout.search.sources.base import Source
from scout.search.sources.citya import Citya
from scout.search.sources.foncia import Foncia
from scout.search.sources.iad import Iad
from scout.search.sources.orpi import Orpi
from scout.search.sources.safti import Safti

SOURCES: tuple[Source, ...] = (Iad(), Safti(), Orpi(), Foncia(), Citya())
"""Every site that this version of Scout reads. A new one is a file, and a name here."""
